"""Moderation done from the website's Staff panel.

The same things the /mod, /channel and /cases commands do, but started by a staff member on the website instead of
inside Discord. The website only queues a small job; the bot does the work here, after checking again on its own that
the person is staff and that the server is one the owner switched on for the Staff panel.

The moderator's name is never sent to the person who was moderated (same rule as the commands). The case log and the
Discord audit log do record who did it.
"""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord

from cogs import features as F

STAFF_JOB_TYPES = {"staff_mod", "staff_channel", "staff_cases", "staff_case_remove"}
MOD_ACTIONS = {"warn", "mute", "unmute", "kick", "ban", "unban"}
CHANNEL_ACTIONS = {"lock", "unlock", "slowmode"}
LOCAL_STAFF_GUILDS: list = []          # only used when there is no database (testing)


def allowed_guild_ids() -> set:
    """The servers the owner switched on for the Staff panel (Owner Panel > Members > Staff panel)."""
    if F.db_settings is not None:
        try:
            doc = F.db_settings.find_one({"_id": "staff_panel"}) or {}
            return {str(g) for g in (doc.get("guilds") or [])}
        except Exception as e:
            print(f"[Staff Panel Settings Error] {e!r}")
            return set()
    return {str(g) for g in LOCAL_STAFF_GUILDS}


def _uid(params: dict, key: str) -> int:
    raw = str(params.get(key, "")).strip()
    if not (raw.isdigit() and 15 <= len(raw) <= 21):
        raise ValueError("That is not a valid Discord ID. It is a number with 17 to 20 digits.")
    return int(raw)


async def _name_of(bot, uid: int) -> str:
    user = bot.get_user(uid)
    if user is None:
        try:
            user = await bot.fetch_user(uid)
        except Exception:
            return f"User {uid}"
    return user.global_name or user.name


async def _protected(bot, guild: discord.Guild, member: Optional[discord.Member], uid: int, by: int) -> Optional[str]:
    """Why this person cannot be moderated from the website, or None. Stricter than the commands: the moderator here is not
    a member of the server, so there is no role of theirs to compare with."""
    if uid == by:
        return "You cannot use this on yourself."
    if uid == bot.user.id:
        return "I cannot use this on myself."
    if uid == guild.owner_id:
        return "You cannot use this on the server owner."
    if str(uid) in F.OWNER_IDS or await asyncio.to_thread(F.is_staff, str(uid)):
        return "That person is staff of the website and cannot be moderated here."
    if member is not None:
        if member.guild_permissions.administrator:
            return "That member is a server administrator. Moderate them in Discord instead."
        if guild.me.top_role <= member.top_role:
            return "My highest role is not above that member's highest role. Move my role higher."
    return None


async def _member(guild: discord.Guild, uid: int) -> Optional[discord.Member]:
    member = guild.get_member(uid)
    if member is None:
        try:
            member = await guild.fetch_member(uid)
        except Exception:
            member = None
    return member


async def _mod(bot, guild: discord.Guild, p: dict, by: int) -> str:
    act = str(p.get("action", ""))
    if act not in MOD_ACTIONS:
        raise ValueError("Pick what to do.")
    uid = _uid(p, "user_id")
    reason = str(p.get("reason") or "").strip()[:500]
    note = str(p.get("message") or "").strip()[:500] or None
    who = await _name_of(bot, by)
    audit = f"via the website, by {who} ({by})"
    member = await _member(guild, uid)

    if act == "unban":
        try:
            await guild.fetch_ban(discord.Object(id=uid))
        except discord.NotFound:
            raise ValueError("That user is not banned.")
        except discord.Forbidden:
            raise ValueError("I need the `Ban Members` permission to read the ban list.")
        try:
            await guild.unban(discord.Object(id=uid), reason=f"Unbanned {audit}")
        except discord.Forbidden:
            raise ValueError("I could not unban that user.")
        case = await asyncio.to_thread(F.add_case, guild.id, uid, "unban", "Ban removed", by)
        return f"Unbanned {await _name_of(bot, uid)} ({uid}). Case #{case['case_id']}."

    problem = await _protected(bot, guild, member, uid, by)
    if problem:
        raise ValueError(problem)
    name = (member.display_name if member else None) or await _name_of(bot, uid)

    if act == "ban":
        days = p.get("delete_days", 0)
        days = int(days) if str(days).isdigit() else 0
        days = max(0, min(7, days))
        why = reason or "No reason provided"
        case = await asyncio.to_thread(F.add_case, guild.id, uid, "ban", why, by, None, note)
        dm = await F.dm_moderation_notice(member, guild, "ban", why, case["case_id"], moderator_message=note) if member else None
        try:
            await guild.ban(discord.Object(id=uid), reason=f"{why} | {audit}", delete_message_seconds=days * 86400)
        except discord.Forbidden:
            await asyncio.to_thread(F.delete_cases, guild.id, uid, "ban", case["case_id"])
            raise ValueError("I need the `Ban Members` permission, and my role must be above theirs.")
        return f"Banned {name} ({uid}). Case #{case['case_id']}." + ("" if dm is None else (" They were told by DM." if dm else " Their DMs are closed, so they were not told."))

    if member is None:
        raise ValueError("That person is not in the server. Only Ban and Unban work on people who are not.")

    if act == "warn":
        if not reason:
            raise ValueError("A warning needs a reason.")
        case = await asyncio.to_thread(F.add_case, guild.id, uid, "warn", reason, by, None, note)
        dm = await F.dm_moderation_notice(member, guild, "warn", reason, case["case_id"], moderator_message=note)
        return f"Warned {name} ({uid}). Case #{case['case_id']}." + (" They were told by DM." if dm else " Their DMs are closed, so they were not told.")

    if act == "mute":
        delta = F.parse_duration_strict(str(p.get("duration") or ""))
        if delta is None or delta > timedelta(days=28):
            raise ValueError("Use a time from 1s to 28d, for example 10m, 2h or 1d.")
        why = reason or "No reason provided"
        try:
            await member.timeout(delta, reason=f"{why} | {audit}")
        except discord.Forbidden:
            raise ValueError("I need the `Moderate Members` permission, and my role must be above theirs.")
        label = F.format_timedelta(delta)
        case = await asyncio.to_thread(F.add_case, guild.id, uid, "mute", why, by, label, note)
        dm = await F.dm_moderation_notice(member, guild, "mute", why, case["case_id"], duration=label, moderator_message=note)
        return f"Muted {name} ({uid}) for {label}. Case #{case['case_id']}." + (" They were told by DM." if dm else " Their DMs are closed, so they were not told.")

    if act == "unmute":
        if not member.is_timed_out():
            raise ValueError("That member is not muted.")
        try:
            await member.timeout(None, reason=f"Unmuted {audit}")
        except discord.Forbidden:
            raise ValueError("I need the `Moderate Members` permission.")
        case = await asyncio.to_thread(F.add_case, guild.id, uid, "unmute", "Mute removed", by, None, note)
        dm = await F.dm_moderation_notice(member, guild, "unmute", "Your mute was removed.", case["case_id"], moderator_message=note)
        return f"Unmuted {name} ({uid}). Case #{case['case_id']}." + (" They were told by DM." if dm else "")

    # kick
    why = reason or "No reason provided"
    case = await asyncio.to_thread(F.add_case, guild.id, uid, "kick", why, by, None, note)
    dm = await F.dm_moderation_notice(member, guild, "kick", why, case["case_id"], moderator_message=note)   # before the kick, while the bot can still reach them
    try:
        await member.kick(reason=f"{why} | {audit}")
    except discord.Forbidden:
        await asyncio.to_thread(F.delete_cases, guild.id, uid, "kick", case["case_id"])
        raise ValueError("I need the `Kick Members` permission, and my role must be above theirs.")
    return f"Kicked {name} ({uid}). Case #{case['case_id']}." + (" They were told by DM." if dm else " Their DMs are closed, so they were not told.")


async def _channel(bot, guild: discord.Guild, p: dict, by: int) -> str:
    act = str(p.get("action", ""))
    if act not in CHANNEL_ACTIONS:
        raise ValueError("Pick what to do.")
    channel = guild.get_channel(_uid(p, "channel_id"))
    if not isinstance(channel, discord.TextChannel):
        raise ValueError("Pick a text channel of that server.")
    who = await _name_of(bot, by)
    audit = f"via the website, by {who} ({by})"
    try:
        if act in ("lock", "unlock"):
            overwrite = channel.overwrites_for(guild.default_role)
            if act == "lock":
                if overwrite.send_messages is False:
                    raise ValueError(f"#{channel.name} is already locked.")
                overwrite.send_messages = False
                overwrite.send_messages_in_threads = False
            else:
                if overwrite.send_messages is not False:
                    raise ValueError(f"#{channel.name} is not locked.")
                overwrite.send_messages = None
                overwrite.send_messages_in_threads = None
            await channel.set_permissions(guild.default_role, overwrite=overwrite, reason=f"{act.title()}ed {audit}")
            try:
                await channel.send(embed=discord.Embed(
                    title="Channel locked" if act == "lock" else "Channel unlocked",
                    description="This channel has been locked by the moderators." if act == "lock" else "This channel is open again.",
                    color=F.COLOR_RED if act == "lock" else 0x4AC08A))
            except Exception:
                pass
            return f"{'Locked' if act == 'lock' else 'Unlocked'} #{channel.name}."
        raw = str(p.get("duration") or "").strip().lower()
        if raw in ("off", "0", "none"):
            seconds = 0
        else:
            delta = F.parse_duration_strict(raw)
            if delta is None or delta > timedelta(hours=6) or delta.total_seconds() < 1:
                raise ValueError("Use a time from 1s to 6h, for example 5s, 2m or 1h, or off.")
            seconds = int(delta.total_seconds())
        await channel.edit(slowmode_delay=seconds, reason=f"Slowmode {audit}")
        return f"Slowmode in #{channel.name} is now " + ("off." if seconds == 0 else f"{F.format_timedelta(timedelta(seconds=seconds))}.")
    except discord.Forbidden:
        raise ValueError("I need `Manage Channels` (or `Manage Roles`) in that channel.")


async def _cases(bot, guild: discord.Guild, p: dict) -> str:
    uid = _uid(p, "user_id")
    rows = await asyncio.to_thread(F.get_cases, guild.id, uid)
    out = []
    for c in rows[:30]:
        out.append({"case_id": c["case_id"], "action": c["action"], "label": F.MOD_ACTION_LABELS.get(c["action"], str(c["action"]).title()),
                    "reason": str(c.get("reason") or "")[:200], "duration": c.get("duration"), "moderator_id": c.get("moderator_id"),
                    "at": c.get("created_at")})
    return json.dumps({"user_id": str(uid), "name": await _name_of(bot, uid), "total": len(rows), "cases": out})


async def _case_remove(bot, guild: discord.Guild, p: dict) -> str:
    try:
        cid = int(str(p.get("case_id", "")).strip())
    except ValueError:
        raise ValueError("That is not a case number.")
    case = await asyncio.to_thread(F.get_case, guild.id, cid)
    if not case:
        raise ValueError(f"This server has no case #{cid}.")
    if not await asyncio.to_thread(F.delete_case, guild.id, cid):
        raise ValueError("The case could not be removed. Try again.")
    text = f"Removed case #{cid} ({F.MOD_ACTION_LABELS.get(case['action'], case['action'])}) from the log."
    notes = []
    try:
        target = int(case["user_id"])
        if case["action"] == "mute":
            member = guild.get_member(target)
            if member and member.is_timed_out():
                notes.append("They are still muted. Use Unmute to end it.")
        elif case["action"] == "ban":
            try:
                await guild.fetch_ban(discord.Object(id=target))
                notes.append("They are still banned. Use Unban to lift it.")
            except discord.NotFound:
                pass
    except Exception as e:
        print(f"[Staff Case Note Error] {e!r}")
    return text + (" " + " ".join(notes) if notes else " This does not undo the punishment itself.")


async def run_staff_job(bot, job: dict) -> str:
    """Runs one job from the Staff panel. Raises ValueError with a message the staff member can read."""
    t = str(job.get("type", ""))
    p = job.get("params") or {}
    by_raw = str(job.get("by", ""))
    # checked again here on purpose: the website already checked, but the bot does not trust the queue
    if not by_raw.isdigit() or not (by_raw in F.OWNER_IDS or await asyncio.to_thread(F.is_staff, by_raw)):
        raise ValueError("Only staff can use the Staff panel.")
    gid = str(p.get("guild_id", "")).strip()
    if gid not in await asyncio.to_thread(allowed_guild_ids):
        raise ValueError("That server is not switched on for the Staff panel. Ask the owner to add it.")
    guild = bot.get_guild(int(gid)) if gid.isdigit() else None
    if guild is None:
        raise ValueError("The bot is not in that server.")
    by = int(by_raw)
    if t == "staff_mod":
        return await _mod(bot, guild, p, by)
    if t == "staff_channel":
        return await _channel(bot, guild, p, by)
    if t == "staff_cases":
        return await _cases(bot, guild, p)
    if t == "staff_case_remove":
        return await _case_remove(bot, guild, p)
    raise ValueError("Unknown action.")

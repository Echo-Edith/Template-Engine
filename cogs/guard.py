"""Server auto mod: media-only channels and smart slowmode (any number of channels per server).
Everything the listeners need is kept in memory, so a message never causes a database read.
The settings live in the server config (get_guild_config): cfg["mediaonly"] and cfg["smartslow"] are lists of rules (see guard_rules.py)."""
import asyncio
import time
from collections import deque
from typing import Dict, List, Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

import guard_rules as G
from cogs import features as F

MEDIA: Dict[int, dict] = {}              # channel id -> media-only rule (only the ones that are switched on)
SLOW: Dict[int, tuple] = {}              # channel id -> (guild id, smart slowmode rule)
SLOW_STATE: Dict[int, G.SlowState] = {}
RATE: Dict[int, deque] = {}              # channel id -> times of recent messages (monotonic seconds)
INDEXED: Dict[int, set] = {}             # guild id -> channel ids that this module indexed for it
NOTICE_AT: Dict[tuple, float] = {}       # (channel id, user id) -> when the last notice was sent
WARNED: Dict[tuple, float] = {}          # (kind, channel id) -> when a problem was last printed
NOTICE_GAP = 15.0
WARN_GAP = 600.0


def _warn(kind: str, channel_id: int, text: str):
    now = time.monotonic()
    if now - WARNED.get((kind, channel_id), -WARN_GAP) >= WARN_GAP:
        WARNED[(kind, channel_id)] = now
        print(f"[{kind} Error] {text}")


def reindex_guild(guild_id: int):
    """Rebuilds the in-memory lookup for one server from its saved settings."""
    gid = int(guild_id)
    for cid in INDEXED.pop(gid, set()):
        MEDIA.pop(cid, None)
        SLOW.pop(cid, None)
        SLOW_STATE.pop(cid, None)
        RATE.pop(cid, None)
    cfg = F.get_guild_config(gid)
    seen = set()
    for rule in G.clean_media_rules(cfg.get("mediaonly")):
        if rule["enabled"]:
            MEDIA[rule["channel_id"]] = rule
            seen.add(rule["channel_id"])
    for rule in G.clean_slow_rules(cfg.get("smartslow")):
        if rule["enabled"]:
            SLOW[rule["channel_id"]] = (gid, rule)
            seen.add(rule["channel_id"])
    if seen:
        INDEXED[gid] = seen


def load_all_rules():
    """One query at start: only the servers that have at least one rule."""
    if F.db_settings is None:
        return 0
    n = 0
    try:
        docs = list(F.db_settings.find({"_id": {"$regex": "^guild:"}, "$or": [{"mediaonly.0": {"$exists": True}}, {"smartslow.0": {"$exists": True}}]}))
    except Exception as e:
        print(f"[Auto Mod Load Error] {e}")
        return 0
    for doc in docs:
        try:
            gid = int(str(doc["_id"]).split(":", 1)[1])
        except (ValueError, IndexError):
            continue
        if gid not in F.GUILD_CONFIG:
            F.GUILD_CONFIG[gid] = {k: v for k, v in doc.items() if k != "_id"}
        reindex_guild(gid)
        n += 1
    return n


async def _save(guild_id: int) -> bool:
    ok = await asyncio.to_thread(F.save_guild_config, guild_id)
    reindex_guild(guild_id)
    return ok


# ----- settings shared by the slash commands and the website dashboard -----
def _text_channel(guild: discord.Guild, raw) -> discord.TextChannel:
    cid = G._int_id(raw)
    ch = guild.get_channel(cid) if cid else None
    if not isinstance(ch, discord.TextChannel):
        raise ValueError("One of the channels does not exist in this server anymore. Scan again.")
    return ch


def check_media_channel(guild: discord.Guild, ch: discord.TextChannel):
    pm = ch.permissions_for(guild.me)
    if not (pm.view_channel and pm.manage_messages):
        raise ValueError(f"I need View Channel and Manage Messages in #{ch.name} to remove messages there.")


def check_slow_channel(guild: discord.Guild, ch: discord.TextChannel):
    pm = ch.permissions_for(guild.me)
    if not (pm.view_channel and pm.manage_channels):
        raise ValueError(f"I need View Channel and Manage Channels in #{ch.name} to change its slowmode.")


async def set_media_rules(guild: discord.Guild, rules_in) -> List[str]:
    """Replaces all media-only rules of a server. Raises ValueError with a plain message when something is wrong."""
    rules = G.clean_media_rules(rules_in)
    if isinstance(rules_in, list) and rules_in and not rules:
        raise ValueError("The media-only settings are not valid. Scan again and retry.")
    rules = [r for r in rules if isinstance(guild.get_channel(r["channel_id"]), discord.TextChannel)]     # channels that were deleted drop out
    for rule in rules:
        if rule["enabled"]:
            check_media_channel(guild, _text_channel(guild, rule["channel_id"]))
        rule["exempt_roles"] = [r for r in rule["exempt_roles"] if guild.get_role(r) is not None and r != guild.id]
    cfg = F.get_guild_config(guild.id)
    before = len(G.clean_media_rules(cfg.get("mediaonly")))
    cfg["mediaonly"] = rules
    if not await _save(guild.id):
        raise ValueError("Saving to the database failed. Please try again.")
    if not rules:
        return ["media-only channels are off" if before else "no media-only channels"]
    return [f"media-only is on in {len([r for r in rules if r['enabled']])} channel(s)"]


async def set_slow_rules(guild: discord.Guild, rules_in, why: str) -> List[str]:
    """Replaces all smart slowmode rules. Channels that lose their rule get their old slowmode back."""
    rules = G.clean_slow_rules(rules_in)
    if isinstance(rules_in, list) and rules_in and not rules:
        raise ValueError("The slowmode settings are not valid. Scan again and retry.")
    rules = [r for r in rules if isinstance(guild.get_channel(r["channel_id"]), discord.TextChannel)]
    cfg = F.get_guild_config(guild.id)
    old = {r["channel_id"]: r for r in G.clean_slow_rules(cfg.get("smartslow"))}
    for rule in rules:
        ch = _text_channel(guild, rule["channel_id"])
        if rule["enabled"]:
            check_slow_channel(guild, ch)
        # remember how the channel was set before we touched it (kept from the first time)
        rule["orig"] = old[rule["channel_id"]]["orig"] if rule["channel_id"] in old else G.snap_step(ch.slowmode_delay)
    cfg["smartslow"] = rules
    if not await _save(guild.id):
        raise ValueError("Saving to the database failed. Please try again.")
    done = []
    keep = {r["channel_id"] for r in rules if r["enabled"]}
    for cid, rule in old.items():
        if cid in keep:
            continue
        ch = guild.get_channel(cid)
        if isinstance(ch, discord.TextChannel) and ch.slowmode_delay != rule["orig"] and ch.permissions_for(guild.me).manage_channels:
            try:
                await ch.edit(slowmode_delay=rule["orig"], reason=why)
                done.append(f"restored the slowmode of #{ch.name}")
            except discord.HTTPException as e:
                _warn("Smart Slowmode", cid, f"could not restore #{ch.name}: {e}")
    if rules:
        done.insert(0, f"smart slowmode is on in {len(keep)} channel(s)")
    elif old:
        done.insert(0, "smart slowmode is off")
    return done


def dash_view(guild: discord.Guild) -> dict:
    cfg = F.get_guild_config(guild.id)
    me = guild.me
    media = [dict(r, channel_id=str(r["channel_id"]), exempt_roles=[str(x) for x in r["exempt_roles"]]) for r in G.clean_media_rules(cfg.get("mediaonly"))]
    slow = []
    for r in G.clean_slow_rules(cfg.get("smartslow")):
        ch = guild.get_channel(r["channel_id"])
        slow.append(dict(r, channel_id=str(r["channel_id"]), current=getattr(ch, "slowmode_delay", 0)))
    return {"mediaonly": media, "slowmode": slow, "kinds": [{"id": k, "name": G.MEDIA_KIND_NAMES[k]} for k in G.MEDIA_KINDS],
            "steps": list(G.SLOW_STEPS), "bot": {"manage_messages": bool(me.guild_permissions.manage_messages), "manage_channels": bool(me.guild_permissions.manage_channels)}}


async def dash_apply(guild: discord.Guild, data: dict, why: str) -> List[str]:
    done: List[str] = []
    if "mediaonly" in data:
        done += await set_media_rules(guild, data["mediaonly"])
    if "slowmode" in data:
        done += await set_slow_rules(guild, data["slowmode"], why)
    return done


# ----- the cog -----
class GuardCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._load_task: Optional[asyncio.Task] = None

    async def cog_load(self):
        self._load_task = asyncio.create_task(self._load())
        self.slow_loop.start()

    async def cog_unload(self):
        self.slow_loop.cancel()
        if self._load_task:
            self._load_task.cancel()

    async def _load(self):
        n = await asyncio.to_thread(load_all_rules)
        print(f"[Auto Mod] Loaded rules for {n} server(s): {len(MEDIA)} media-only, {len(SLOW)} smart slowmode channel(s).")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        ok = interaction.guild is not None and (interaction.permissions.administrator or interaction.user.id == F.BOT_OWNER_ID or str(interaction.user.id) in F.COMMAND_ADMINS)
        if not ok:
            msg = F.embed_err("Permission Denied", "This command needs the `Administrator` permission and can only be used inside a server.")
            try:
                await interaction.response.send_message(embed=msg, ephemeral=True)
            except discord.HTTPException:
                pass
        return ok

    # ----- media only -----
    async def _media_check(self, message: discord.Message):
        if message.guild is None or message.author.bot or message.webhook_id:
            return
        rule = MEDIA.get(message.channel.id)
        if rule is None or message.type not in (discord.MessageType.default, discord.MessageType.reply):
            return
        author = message.author
        if not isinstance(author, discord.Member):
            return
        perms = author.guild_permissions
        if perms.administrator or (rule["exempt_mods"] and perms.manage_messages):
            return
        if rule["exempt_roles"] and any(r.id in rule["exempt_roles"] for r in author.roles):
            return
        kinds, text = G.message_parts(message.content, [(a.content_type, a.filename) for a in message.attachments],
                                      len(message.stickers), [e.type for e in message.embeds])
        reason = G.media_violation(rule, kinds, text)
        if not reason or reason == "empty":
            return
        try:
            await message.delete()
        except discord.NotFound:
            return
        except discord.Forbidden:
            _warn("Media Only", message.channel.id, f"I cannot delete messages in #{getattr(message.channel, 'name', '?')}. Give me Manage Messages.")
            return
        except discord.HTTPException as e:
            _warn("Media Only", message.channel.id, f"delete failed: {e}")
            return
        if not rule["notice"]:
            return
        now = time.monotonic()
        key = (message.channel.id, author.id)
        if now - NOTICE_AT.get(key, -NOTICE_GAP) < NOTICE_GAP:
            return
        if len(NOTICE_AT) > 2000:
            NOTICE_AT.clear()
        NOTICE_AT[key] = now
        try:
            await message.channel.send(f"{author.mention} {G.rule_notice(rule, reason)}", delete_after=8, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            pass

    @commands.Cog.listener("on_message")
    async def guard_on_message(self, message: discord.Message):
        if message.guild is None:
            return
        cid = message.channel.id
        if cid in SLOW and not message.author.bot:
            RATE.setdefault(cid, deque(maxlen=1200)).append(time.monotonic())
        if cid in MEDIA:
            await self._media_check(message)

    @commands.Cog.listener("on_message_edit")
    async def guard_on_edit(self, before: discord.Message, after: discord.Message):
        if after.channel.id in MEDIA and (before.content != after.content or len(before.attachments) != len(after.attachments)):
            await self._media_check(after)

    # ----- smart slowmode -----
    @tasks.loop(seconds=15)
    async def slow_loop(self):
        if not SLOW:
            return
        now = time.monotonic()
        for cid, (gid, rule) in list(SLOW.items()):
            try:
                await self._slow_one(cid, gid, rule, now)
            except Exception as e:                # one broken channel must never stop the others (a stopped loop does not restart by itself)
                print(f"[Smart Slowmode Error] channel {cid}: {e!r}")

    async def _slow_one(self, cid, gid, rule, now):
        ch = self.bot.get_channel(cid)
        if not isinstance(ch, discord.TextChannel):
            return
        state = SLOW_STATE.get(cid)
        if state is None:
            state = SLOW_STATE[cid] = G.SlowState(ch.slowmode_delay)
        state.cur = ch.slowmode_delay          # always start from what the channel really has
        dq = RATE.get(cid)
        per_min = sum(1 for t in dq if now - t <= 60.0) if dq else 0
        want = G.decide_slowmode(rule, state, per_min, now)
        if want is None:
            return
        try:
            await ch.edit(slowmode_delay=want, reason=f"Smart slowmode: {per_min} messages in the last minute")
            G.note_edit(state, want, now)
        except discord.Forbidden:
            state.blocked_until = now + 600
            _warn("Smart Slowmode", cid, f"I cannot change the slowmode of #{ch.name}. Give me Manage Channels.")
        except discord.HTTPException as e:
            state.blocked_until = now + 120
            _warn("Smart Slowmode", cid, f"change failed in #{ch.name}: {e}")

    @slow_loop.before_loop
    async def _slow_wait(self):
        await self.bot.wait_until_ready()

    @slow_loop.error
    async def _slow_error(self, error):
        print(f"[Smart Slowmode Loop Error] {error}")

    # ----- /mediaonly -----
    mediaonly = app_commands.Group(name="mediaonly", description="Channels where people can only post pictures, videos and other media", guild_only=True,
                                   default_permissions=discord.Permissions(administrator=True))

    @mediaonly.command(name="add", description="Make a channel media only (or change its settings)")
    @app_commands.describe(channel="The channel", images="Allow images and GIFs", videos="Allow videos", audio="Allow audio files", files="Allow other files",
                           stickers="Allow stickers", links="Allow any link (not only picture links)", allow_text="Allow text together with the media",
                           notice="Tell people why their message was removed")
    async def media_add(self, interaction: discord.Interaction, channel: discord.TextChannel, images: bool = True, videos: bool = True, audio: bool = False,
                        files: bool = False, stickers: bool = False, links: bool = False, allow_text: bool = True, notice: bool = True):
        kinds = [k for k, on in (("image", images), ("video", videos), ("audio", audio), ("file", files), ("sticker", stickers), ("link", links)) if on]
        if not kinds:
            await interaction.response.send_message(embed=F.embed_err("Nothing Allowed", "Allow at least one kind of media."), ephemeral=True)
            return
        cfg = F.get_guild_config(interaction.guild.id)
        rules = G.clean_media_rules(cfg.get("mediaonly"))
        old = next((r for r in rules if r["channel_id"] == channel.id), None)
        if old is None and len(rules) >= G.MAX_MEDIA_RULES:
            await interaction.response.send_message(embed=F.embed_err("Too Many Channels", f"You can have up to {G.MAX_MEDIA_RULES} media-only channels."), ephemeral=True)
            return
        rule = {"channel_id": channel.id, "kinds": kinds, "caption": allow_text, "notice": notice, "enabled": True,
                "exempt_roles": old["exempt_roles"] if old else [], "exempt_mods": old["exempt_mods"] if old else True}
        try:
            check_media_channel(interaction.guild, channel)
            await set_media_rules(interaction.guild, [r for r in rules if r["channel_id"] != channel.id] + [rule])
        except ValueError as e:
            await interaction.response.send_message(embed=F.embed_err("Could Not Save", str(e)), ephemeral=True)
            return
        names = ", ".join(G.MEDIA_KIND_NAMES[k].lower() for k in kinds)
        await interaction.response.send_message(embed=F.embed_ok("Media Only Is On", f"{channel.mention} now allows {names}" + (" (text with the media is fine)." if allow_text else " (no text).") +
                                                                 "\nAdministrators and people with Manage Messages are never affected."), ephemeral=True)

    @mediaonly.command(name="remove", description="Make a channel a normal channel again")
    async def media_remove(self, interaction: discord.Interaction, channel: discord.TextChannel):
        cfg = F.get_guild_config(interaction.guild.id)
        rules = G.clean_media_rules(cfg.get("mediaonly"))
        if not any(r["channel_id"] == channel.id for r in rules):
            await interaction.response.send_message(embed=F.embed_err("Not Media Only", f"{channel.mention} is not a media-only channel."), ephemeral=True)
            return
        await set_media_rules(interaction.guild, [r for r in rules if r["channel_id"] != channel.id])
        await interaction.response.send_message(embed=F.embed_ok("Media Only Removed", f"{channel.mention} is a normal channel again."), ephemeral=True)

    @mediaonly.command(name="exempt", description="Let a role post anything in a media-only channel (or take that back)")
    @app_commands.describe(channel="The media-only channel", role="The role", remove="Take the exception away again")
    async def media_exempt(self, interaction: discord.Interaction, channel: discord.TextChannel, role: discord.Role, remove: bool = False):
        cfg = F.get_guild_config(interaction.guild.id)
        rules = G.clean_media_rules(cfg.get("mediaonly"))
        rule = next((r for r in rules if r["channel_id"] == channel.id), None)
        if rule is None:
            await interaction.response.send_message(embed=F.embed_err("Not Media Only", f"{channel.mention} is not a media-only channel."), ephemeral=True)
            return
        if role.id == interaction.guild.id:
            await interaction.response.send_message(embed=F.embed_err("Not Allowed", "That would switch the rule off for everybody. Use `/mediaonly remove` instead."), ephemeral=True)
            return
        roles = [r for r in rule["exempt_roles"] if r != role.id]
        if not remove:
            if len(roles) >= G.MAX_EXEMPT_ROLES:
                await interaction.response.send_message(embed=F.embed_err("Too Many Roles", f"Up to {G.MAX_EXEMPT_ROLES} roles can be exempt in one channel."), ephemeral=True)
                return
            roles.append(role.id)
        rule["exempt_roles"] = roles
        await set_media_rules(interaction.guild, rules)
        await interaction.response.send_message(embed=F.embed_ok("Saved", f"{role.mention} " + ("can no longer post anything" if remove else "can post anything") + f" in {channel.mention}.",), ephemeral=True)

    @mediaonly.command(name="list", description="Show the media-only channels")
    async def media_list(self, interaction: discord.Interaction):
        rules = G.clean_media_rules(F.get_guild_config(interaction.guild.id).get("mediaonly"))
        if not rules:
            await interaction.response.send_message(embed=F.embed_ok("Media Only", "No media-only channels yet. Add one with `/mediaonly add`, or use the website dashboard."), ephemeral=True)
            return
        lines = []
        for r in rules:
            lines.append(f"<#{r['channel_id']}>: " + ", ".join(G.MEDIA_KIND_NAMES[k].lower() for k in r["kinds"]) + (", text allowed" if r["caption"] else ", no text") +
                         (f", {len(r['exempt_roles'])} exempt role(s)" if r["exempt_roles"] else ""))
        await interaction.response.send_message(embed=F.embed_ok("Media Only Channels", "\n".join(lines)[:4000]), ephemeral=True)

    # ----- /smartslow -----
    smartslow = app_commands.Group(name="smartslow", description="Slowmode that follows how fast the chat moves", guild_only=True,
                                   default_permissions=discord.Permissions(administrator=True))

    @smartslow.command(name="add", description="Turn on smart slowmode for a channel (or change its settings)")
    @app_commands.describe(channel="The channel", min_seconds="Slowmode when the chat is calm (0 = none)", max_seconds="Slowmode when the chat is flooded",
                           calm_below="Messages per minute at or under this count as calm", flood_above="Messages per minute at or over this count as flooded")
    async def slow_add(self, interaction: discord.Interaction, channel: discord.TextChannel, min_seconds: app_commands.Range[int, 0, 21600] = 0,
                       max_seconds: app_commands.Range[int, 1, 21600] = 60, calm_below: app_commands.Range[int, 1, 600] = 8, flood_above: app_commands.Range[int, 2, 1200] = 40):
        rules = G.clean_slow_rules(F.get_guild_config(interaction.guild.id).get("smartslow"))
        old = next((r for r in rules if r["channel_id"] == channel.id), None)
        if old is None and len(rules) >= G.MAX_SLOW_RULES:
            await interaction.response.send_message(embed=F.embed_err("Too Many Channels", f"You can have up to {G.MAX_SLOW_RULES} smart slowmode channels."), ephemeral=True)
            return
        rule = {"channel_id": channel.id, "min": min_seconds, "max": max_seconds, "low": calm_below, "high": flood_above, "enabled": True}
        if flood_above <= calm_below or max_seconds < min_seconds or G.clean_slow_rule(rule) is None:
            await interaction.response.send_message(embed=F.embed_err("Invalid Numbers", "Check the numbers: the flooded speed must be higher than the calm speed, and the maximum slowmode cannot be lower than the minimum."), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            done = await set_slow_rules(interaction.guild, [r for r in rules if r["channel_id"] != channel.id] + [rule], f"Smart slowmode (requested by {interaction.user})")
        except ValueError as e:
            await interaction.followup.send(embed=F.embed_err("Could Not Save", str(e)), ephemeral=True)
            return
        r = G.clean_slow_rule(rule)
        await interaction.followup.send(embed=F.embed_ok("Smart Slowmode Is On", f"{channel.mention}: slowmode goes from **{r['min']}s** (calm, up to {r['low']} messages a minute) "
                                                          f"to **{r['max']}s** (flooded, {r['high']}+ messages a minute). It rises at once and comes down after a calm minute."), ephemeral=True)

    @smartslow.command(name="remove", description="Turn smart slowmode off for a channel and restore its old slowmode")
    async def slow_remove(self, interaction: discord.Interaction, channel: discord.TextChannel):
        rules = G.clean_slow_rules(F.get_guild_config(interaction.guild.id).get("smartslow"))
        if not any(r["channel_id"] == channel.id for r in rules):
            await interaction.response.send_message(embed=F.embed_err("Not Active", f"{channel.mention} does not use smart slowmode."), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        await set_slow_rules(interaction.guild, [r for r in rules if r["channel_id"] != channel.id], f"Smart slowmode removed (requested by {interaction.user})")
        await interaction.followup.send(embed=F.embed_ok("Smart Slowmode Removed", f"{channel.mention} has its old slowmode back."), ephemeral=True)

    @smartslow.command(name="list", description="Show the channels that use smart slowmode")
    async def slow_list(self, interaction: discord.Interaction):
        rules = G.clean_slow_rules(F.get_guild_config(interaction.guild.id).get("smartslow"))
        if not rules:
            await interaction.response.send_message(embed=F.embed_ok("Smart Slowmode", "No channels yet. Add one with `/smartslow add`, or use the website dashboard."), ephemeral=True)
            return
        lines = []
        for r in rules:
            ch = interaction.guild.get_channel(r["channel_id"])
            lines.append(f"<#{r['channel_id']}>: {r['min']}s to {r['max']}s (calm up to {r['low']}/min, flooded from {r['high']}/min), now {getattr(ch, 'slowmode_delay', 0)}s")
        await interaction.response.send_message(embed=F.embed_ok("Smart Slowmode Channels", "\n".join(lines)[:4000]), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(GuardCog(bot))

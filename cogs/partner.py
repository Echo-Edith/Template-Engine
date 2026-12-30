"""Workspaces on the bot side.

The website saves applications and decisions in the database (see partners.py). This file is the Discord half:
it posts each application with Allow, Deny and Ask buttons, DMs the applicant, keeps the workspace role in sync
with the database, and runs the small jobs the website queues. The database is always the source of truth: the
role is only a label, and nothing here trusts a role to decide who may do what.
"""
import asyncio
import json
from typing import Optional

import discord

import partners as P
from cogs import features as F

SITE = lambda: (F.WEBSITE_URL or "").rstrip("/")
NO_PINGS = discord.AllowedMentions.none()
STATUS_STYLE = {"pending": (0xC9962B, "Waiting for a decision"), "approved": (F.COLOR_GREEN, "Approved"), "denied": (F.COLOR_RED, "Denied")}


def store():
    return getattr(F, "PARTNER_STORE", None)


def reviewer_ok(user_id) -> bool:
    uid = str(user_id)
    return uid in F.COMMAND_ADMINS or uid in F.OWNER_IDS


def _cut(text, n=1000):
    text = str(text or "")
    return text if len(text) <= n else text[: n - 1] + "…"


# ------------------------------------------------------------------ the application message
def application_embed(app: dict) -> discord.Embed:
    color, label = STATUS_STYLE.get(app.get("status"), STATUS_STYLE["pending"])
    e = discord.Embed(title="Workspace application", color=color, description=f"**{label}**")
    uid = app.get("user_id", "")
    e.add_field(name="Applicant", value=f"<@{uid}>\n{_cut(app.get('discord_username'), 60)}\n`{uid}`", inline=True)
    e.add_field(name="Name", value=_cut(app.get("name"), 100) or "-", inline=True)
    e.add_field(name="Studio or organization", value=_cut(app.get("studio"), 100) or "-", inline=True)
    e.add_field(name="What they offer", value=_cut(app.get("services")) or "-", inline=False)
    e.add_field(name="What they will use Tobi for", value=_cut(app.get("usage")) or "-", inline=False)
    thread = app.get("thread") or []
    if thread:
        lines = []
        for m in thread[-4:]:
            who = "Question" if m.get("from") == "admin" else "Answer"
            head = f" ({_cut(m.get('title'), 60)})" if m.get("title") else ""
            lines.append(f"**{who}{head}:** {_cut(m.get('text'), 220)}")
        e.add_field(name="Conversation", value=_cut("\n".join(lines)), inline=False)
    if app.get("status") != "pending" and app.get("reviewed_by"):
        extra = f"\nReason: {_cut(app.get('deny_reason'), 200)}" if app.get("deny_reason") else ""
        e.add_field(name="Decision", value=f"By <@{app['reviewed_by']}>{extra}", inline=False)
    e.set_footer(text=f"Application {app.get('_id', '')}")
    return e


class PartnerReviewButton(discord.ui.DynamicItem[discord.ui.Button], template=r"partner:(?P<act>allow|deny|ask):(?P<app>[0-9a-f]{12})"):
    """Allow, Deny and Ask. The application is in the custom id, so the buttons keep working after a restart."""
    STYLES = {"allow": (discord.ButtonStyle.success, "Allow"), "deny": (discord.ButtonStyle.danger, "Deny"), "ask": (discord.ButtonStyle.secondary, "Ask")}

    def __init__(self, act: str, app_id: str):
        style, label = self.STYLES[act]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"partner:{act}:{app_id}"))
        self.act, self.app_id = act, app_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match, /):
        return cls(match["act"], match["app"])

    async def callback(self, interaction: discord.Interaction):
        if not reviewer_ok(interaction.user.id):
            await interaction.response.send_message(embed=F.embed_err("Not allowed", "Only the owner can review workspace applications."), ephemeral=True)
            return
        if store() is None or not store().ready:
            await interaction.response.send_message(embed=F.embed_err("No database", "The workspace system needs the database."), ephemeral=True)
            return
        if self.act == "ask":
            await interaction.response.send_modal(AskModal(self.app_id))
            return
        await interaction.response.defer(ephemeral=True)
        actor = str(interaction.user.id)
        try:
            if self.act == "allow":
                await asyncio.to_thread(P.approve_application, store(), self.app_id, actor)
            else:
                await asyncio.to_thread(P.deny_application, store(), self.app_id, actor)
        except P.PartnerError as e:
            await refresh_message(interaction.client, self.app_id)       # if it was decided elsewhere, show that on the message
            await interaction.followup.send(embed=F.embed_err("Not processed", e.message), ephemeral=True)
            return
        except Exception as e:
            print(f"[Partner Decision Error] {e!r}")
            await interaction.followup.send(embed=F.embed_err("Something went wrong", "The decision could not be saved. Nothing was changed."), ephemeral=True)
            return
        notes = await finish_decision(interaction.client, self.app_id)
        verb = "Approved" if self.act == "allow" else "Denied"
        await interaction.followup.send(embed=F.embed_ok(f"Application {verb.lower()}", "\n".join(f"• {n}" for n in notes) or None), ephemeral=True)


class PartnerReplyButton(discord.ui.DynamicItem[discord.ui.Button], template=r"partner:reply:(?P<app>[0-9a-f]{12})"):
    """In the applicant's DM, under a question from an administrator."""

    def __init__(self, app_id: str):
        super().__init__(discord.ui.Button(label="Answer", style=discord.ButtonStyle.primary, custom_id=f"partner:reply:{app_id}"))
        self.app_id = app_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match, /):
        return cls(match["app"])

    async def callback(self, interaction: discord.Interaction):
        s = store()
        app = await asyncio.to_thread(lambda: s.apps.find_one({"_id": self.app_id})) if s is not None and s.ready else None
        if app is None or str(app.get("user_id")) != str(interaction.user.id):
            await interaction.response.send_message(embed=F.embed_err("Not yours", "This question belongs to another application."), ephemeral=True)
            return
        if app.get("status") != "pending":
            await interaction.response.send_message(embed=F.embed_err("Closed", f"This application was already {app.get('status')}."), ephemeral=True)
            return
        await interaction.response.send_modal(ReplyModal(self.app_id))


class AskModal(discord.ui.Modal, title="Ask the applicant"):
    qtitle = discord.ui.TextInput(label="Title", placeholder="A quick question about your studio", max_length=100)
    qtext = discord.ui.TextInput(label="Question or message", style=discord.TextStyle.paragraph, max_length=1500)

    def __init__(self, app_id: str):
        super().__init__()
        self.app_id = app_id

    async def on_submit(self, interaction: discord.Interaction):
        if not reviewer_ok(interaction.user.id):
            await interaction.response.send_message(embed=F.embed_err("Not allowed", "Only the owner can review workspace applications."), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        s = store()
        try:
            await asyncio.to_thread(P.add_thread_message, s, self.app_id, "admin", str(self.qtext), str(self.qtitle), str(interaction.user.id))
        except P.PartnerError as e:
            await refresh_message(interaction.client, self.app_id)
            await interaction.followup.send(embed=F.embed_err("Not sent", e.message), ephemeral=True)
            return
        app = await asyncio.to_thread(lambda: s.apps.find_one({"_id": self.app_id}))
        embed = discord.Embed(title=str(self.qtitle), description=str(self.qtext), color=F.COLOR_PURPLE)
        embed.set_footer(text="About your Workspace application. Press Answer, or reply on the Workspace page of the website.")
        view = discord.ui.View(timeout=None)
        view.add_item(PartnerReplyButton(self.app_id))
        if SITE():
            view.add_item(discord.ui.Button(label="Open website", style=discord.ButtonStyle.link, url=SITE()))
        ok, why = await dm_user(interaction.client, app["user_id"], embed=embed, view=view)
        if not ok:
            await asyncio.to_thread(P.set_notify_state, s, self.app_id, dm_failed=True)
        await refresh_message(interaction.client, self.app_id)
        text = "The question was sent to the applicant by DM." if ok else f"Could not DM the applicant ({why}). The question is saved, and they can read and answer it on the Workspace page of the website."
        await interaction.followup.send(embed=F.embed_ok("Question saved", text) if ok else F.embed_info("Question saved", text, F.COLOR_GOLD), ephemeral=True)


class ReplyModal(discord.ui.Modal, title="Your answer"):
    answer = discord.ui.TextInput(label="Answer", style=discord.TextStyle.paragraph, max_length=1500)

    def __init__(self, app_id: str):
        super().__init__()
        self.app_id = app_id

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        s = store()
        try:
            await asyncio.to_thread(P.applicant_reply, s, str(interaction.user.id), self.app_id, str(self.answer))
        except P.PartnerError as e:
            await interaction.followup.send(embed=F.embed_err("Not sent", e.message), ephemeral=True)
            return
        await announce_reply(interaction.client, self.app_id, str(self.answer))
        await interaction.followup.send(embed=F.embed_ok("Answer sent", "The team will see it with your application."), ephemeral=True)


# ------------------------------------------------------------------ talking to Discord, without ever raising
async def dm_user(bot, user_id, embed: Optional[discord.Embed] = None, view: Optional[discord.ui.View] = None):
    """Returns (ok, reason). DMs that are closed or fail never stop the rest of the work."""
    try:
        user = bot.get_user(int(user_id)) or await bot.fetch_user(int(user_id))
        await user.send(embed=embed, view=view, allowed_mentions=NO_PINGS) if view else await user.send(embed=embed, allowed_mentions=NO_PINGS)
        return True, ""
    except discord.Forbidden:
        return False, "their DMs are closed"
    except discord.NotFound:
        return False, "that Discord account was not found"
    except Exception as e:
        print(f"[Partner DM Error] {e!r}")
        return False, "Discord did not accept the message"


def _site_view():
    if not SITE():
        return None
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Open website", style=discord.ButtonStyle.link, url=SITE()))
    return view


async def notify_build_waiting(bot, b: dict) -> str:
    """Tells the people who can approve that a build is waiting. Best effort, never more than a few DMs."""
    s = store()
    ws = await asyncio.to_thread(lambda: s.workspaces.find_one({"_id": b["ws"]}))
    ids = [u for u in await asyncio.to_thread(P.approver_ids, s, b["ws"]) if u != b["user_id"]][:5]
    e = discord.Embed(title="A build is waiting for approval", color=0xB4A7F5,
                      description=f"<@{b['user_id']}> wants to build **{_cut(b.get('server_name'), 80)}** from the **{_cut(ws.get('name') if ws else 'your workspace', 60)}** workspace.")
    e.add_field(name="Target server", value=f"`{b.get('target_server_id', '')}`", inline=True)
    if b.get("client"):
        e.add_field(name="Client", value=_cut(b["client"], 80), inline=True)
    c = b.get("counts") or {}
    e.add_field(name="Design", value=f"{c.get('categories', 0)} categories, {c.get('channels', 0)} channels, {c.get('roles', 0)} roles", inline=True)
    if b.get("prompt"):
        e.add_field(name="Prompt", value=_cut(b["prompt"], 300), inline=False)
    e.set_footer(text="Approve or decline it on the Workspace page of the website, under Builds.")
    sent = 0
    for uid in ids:
        ok, _why = await dm_user(bot, uid, embed=e, view=_site_view())
        sent += 1 if ok else 0
    return f"{sent} of {len(ids)} approvers were told."


async def finish_build_decision(bot, b: dict) -> str:
    """An approver answered. Approved builds start now, from the saved design. Declined ones are closed and the person is told."""
    mid = str(b.get("message_id") or "")
    approved = b.get("status") == "approved"
    note = f"\nNote: {_cut(b.get('note'), 200)}" if b.get("note") else ""
    if approved:
        if not mid.isdigit() or not str(b.get("channel_id") or "").isdigit():
            F.set_build_status(mid, b["user_id"], "failed", "This build could not be started. Submit it again.")
            await asyncio.to_thread(P.build_progress, store(), b["_id"], "failed", "The log message is missing.")
            return "The build had no log message, so it was not started."
        channel = bot.get_channel(int(b["channel_id"])) or await bot.fetch_channel(int(b["channel_id"]))
        cog = bot.get_cog("FeaturesCog")
        if cog is None:
            raise ValueError("The build system is not loaded.")
        try:
            await channel.get_partial_message(int(mid)).reply(f"Approved by <@{b.get('decided_by', '')}>. The build is starting.", allowed_mentions=NO_PINGS, mention_author=False)
        except Exception as e:
            print(f"[Partner Build Reply Error] {e!r}")
        F.DESIGN_DONE.discard(int(mid))                       # it was held earlier, so it must be allowed to run once now
        await cog.process_design_submission(int(mid), channel, json.dumps(P.release_payload(b)).encode("utf-8"))
        text = f"Your build **{_cut(b.get('server_name'), 80)}** was approved and has started.{note}"
        color = F.COLOR_GREEN
    else:
        F.set_build_status(mid, b["user_id"], "failed", "A workspace approver declined this build.")
        text = f"Your build **{_cut(b.get('server_name'), 80)}** was declined by a workspace approver.{note}"
        color = F.COLOR_RED
        try:
            if mid.isdigit() and str(b.get("channel_id") or "").isdigit():
                ch = bot.get_channel(int(b["channel_id"])) or await bot.fetch_channel(int(b["channel_id"]))
                await ch.get_partial_message(int(mid)).reply(f"Declined by <@{b.get('decided_by', '')}>.", allowed_mentions=NO_PINGS, mention_author=False)
        except Exception as e:
            print(f"[Partner Build Reply Error] {e!r}")
    ok, why = await dm_user(bot, b["user_id"], embed=discord.Embed(title="Workspace build", description=text, color=color), view=_site_view())
    return ("Approved and started" if approved else "Declined") + ("; the person was told." if ok else f"; could not DM them ({why}).")


def review_view(app_id: str) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for act in ("allow", "deny", "ask"):
        view.add_item(PartnerReviewButton(act, app_id))
    return view


async def _get_message(bot, app) -> Optional[discord.Message]:
    cid, mid = app.get("channel_id"), app.get("message_id")
    if not (cid and mid):
        return None
    try:
        channel = bot.get_channel(int(cid)) or await bot.fetch_channel(int(cid))
        return await channel.fetch_message(int(mid))
    except Exception:
        return None


async def post_application(bot, app_id: str, force: bool = False) -> str:
    """Posts the application with its buttons in the application channel. Returns a short result for the owner panel."""
    s = store()
    app = await asyncio.to_thread(lambda: s.apps.find_one({"_id": str(app_id)}))
    if app is None:
        return "That application does not exist."
    if app.get("message_id") and not force and await _get_message(bot, app) is not None:
        return "Already posted."
    cid = (await asyncio.to_thread(P.get_config, s)).get("channel_id")
    if not cid:
        msg = "No application channel is set yet. Choose one in the Owner Panel under Workspaces, then press Resend."
        await asyncio.to_thread(P.set_notify_state, s, app_id, notify_error=msg)
        return msg
    try:
        channel = bot.get_channel(int(cid)) or await bot.fetch_channel(int(cid))
        view = review_view(app["_id"]) if app.get("status") == "pending" else None
        msg = await channel.send(embed=application_embed(app), view=view, allowed_mentions=NO_PINGS) if view else await channel.send(embed=application_embed(app), allowed_mentions=NO_PINGS)
    except discord.Forbidden:
        text = "I cannot post in the application channel. Give me View Channel, Send Messages and Embed Links there, then press Resend."
    except discord.NotFound:
        text = "The application channel was not found. Pick it again in the Owner Panel."
    except Exception as e:
        print(f"[Partner Post Error] {e!r}")
        text = "Discord did not accept the message. Press Resend to try again."
    else:
        await asyncio.to_thread(P.set_notify_state, s, app_id, channel_id=str(channel.id), message_id=str(msg.id), notify_error="")
        return "Posted."
    await asyncio.to_thread(P.set_notify_state, s, app_id, notify_error=text)
    return text


async def refresh_message(bot, app_id: str):
    """Redraws the application message after a decision, a question or an answer, whoever made it."""
    s = store()
    try:
        app = await asyncio.to_thread(lambda: s.apps.find_one({"_id": str(app_id)}))
        msg = await _get_message(bot, app) if app else None
        if msg is None:
            return
        view = review_view(app["_id"]) if app.get("status") == "pending" else discord.ui.View()
        await msg.edit(embed=application_embed(app), view=view)
    except Exception as e:
        print(f"[Partner Refresh Error] {e!r}")


async def announce_reply(bot, app_id: str, text: str):
    s = store()
    app = await asyncio.to_thread(lambda: s.apps.find_one({"_id": str(app_id)}))
    if app is None:
        return
    await refresh_message(bot, app_id)
    msg = await _get_message(bot, app)
    if msg is not None:
        try:
            await msg.reply(embed=discord.Embed(title="The applicant answered", description=_cut(text, 1800), color=F.COLOR_PURPLE), mention_author=False, allowed_mentions=NO_PINGS)
        except Exception as e:
            print(f"[Partner Reply Announce Error] {e!r}")


# ------------------------------------------------------------------ roles
async def sync_roles(bot, user_ids) -> dict:
    """Makes the workspace role match the database for these people. Returns {user_id: what happened}."""
    s = store()
    out = {}
    wanted = await asyncio.to_thread(P.role_targets, s, list(user_ids))
    if not wanted:
        return out
    guild = bot.get_guild(P.MAIN_GUILD_ID)
    if guild is None:
        try:
            guild = await bot.fetch_guild(P.MAIN_GUILD_ID)
        except Exception:
            guild = None
    role = guild.get_role(P.WORKSPACE_ROLE_ID) if guild else None
    if guild is None or role is None:
        why = "the main server is not reachable" if guild is None else "the workspace role was not found"
        for uid in wanted:
            out[uid] = f"not changed ({why})"
        await asyncio.to_thread(P.log, s, "", "bot", "role_sync_failed", ",".join(wanted)[:200], why)
        return out
    for uid, want in wanted.items():
        try:
            member = guild.get_member(int(uid))
            if member is None:
                try:
                    member = await guild.fetch_member(int(uid))
                except discord.NotFound:
                    out[uid] = "not in the main server"
                    continue
            has = role in member.roles
            if want and not has:
                await member.add_roles(role, reason="Tobi workspace member")
                out[uid] = "role added"
            elif not want and has:
                await member.remove_roles(role, reason="No longer in an active Tobi workspace")
                out[uid] = "role removed"
            else:
                out[uid] = "role already correct"
        except discord.Forbidden:
            out[uid] = "Discord refused (move my role above the workspace role)"
        except Exception as e:
            print(f"[Partner Role Error] {e!r}")
            out[uid] = "Discord error"
        await asyncio.sleep(0.4)                                   # gentle on Discord's rate limit
    bad = {u: r for u, r in out.items() if r.startswith(("Discord", "not in"))}
    if bad:
        await asyncio.to_thread(P.log, s, "", "bot", "role_sync_failed", ",".join(bad)[:200], "; ".join(sorted(set(bad.values())))[:250])
    return out


# ------------------------------------------------------------------ after a decision (from a button or from the Owner Panel)
async def finish_decision(bot, app_id: str) -> list:
    s = store()
    app = await asyncio.to_thread(lambda: s.apps.find_one({"_id": str(app_id)}))
    if app is None:
        return ["The application no longer exists."]
    notes = []
    uid = app["user_id"]
    if app.get("status") == "approved":
        res = await sync_roles(bot, [uid])
        notes.append(f"Workspace role: {res.get(uid, 'not changed')}.")
        embed = discord.Embed(title="Your Workspace is ready", color=F.COLOR_GREEN,
                              description=f"Your application for **{_cut(app.get('studio'), 80)}** was approved.\n\nOpen the **Workspace** page on the website to invite your team and set up your projects. "
                                          "Servers you build through Tobi are free for you and for employees you give that benefit.")
    elif app.get("status") == "denied":
        reason = f"\n\n**Reason:** {_cut(app.get('deny_reason'), 300)}" if app.get("deny_reason") else ""
        embed = discord.Embed(title="About your Workspace application", color=F.COLOR_RED,
                              description=f"Thank you for applying. Your application for **{_cut(app.get('studio'), 80)}** was not approved this time.{reason}\n\nYou can apply again after a day.")
    else:
        return ["The application is still pending."]
    view = None
    if SITE():
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Open website", style=discord.ButtonStyle.link, url=f"{SITE()}"))
    ok, why = await dm_user(bot, uid, embed=embed, view=view)
    notes.append("Applicant notified by DM." if ok else f"Could not DM the applicant ({why}). They will see the result on the Workspace page.")
    if not ok:
        await asyncio.to_thread(P.set_notify_state, s, app_id, dm_failed=True)
    await refresh_message(bot, app_id)
    return notes


# ------------------------------------------------------------------ jobs queued by the website
async def run_partner_job(bot, job: dict) -> str:
    """Website jobs. They only name records; every fact is read from the database here, never from the job."""
    t = str(job.get("type", ""))
    p = job.get("params") or {}
    s = store()
    if s is None or not s.ready:
        raise ValueError("The workspace system needs the database.")
    if t == "partner_notify":
        return await post_application(bot, str(p.get("app_id", "")), force=bool(p.get("force")))
    if t == "partner_decision":
        return " ".join(await finish_decision(bot, str(p.get("app_id", ""))))
    if t == "partner_reply":
        app = await asyncio.to_thread(lambda: s.apps.find_one({"_id": str(p.get("app_id", ""))}))
        if app is None or not app.get("thread"):
            return "No answer to announce."
        await announce_reply(bot, app["_id"], str(app["thread"][-1].get("text", "")))
        return "The answer was posted under the application."
    if t == "partner_roles":
        ids = {str(u) for u in (p.get("user_ids") or []) if P.valid_id(u)}
        if p.get("ws_id"):
            ids |= set(await asyncio.to_thread(P.member_ids, s, str(p["ws_id"])))
        res = await sync_roles(bot, sorted(ids)[:80])
        return f"{len(res)} people checked: " + (", ".join(f"{v}" for v in sorted(set(res.values()))) or "nobody")
    if t == "partner_invite_dm":
        inv = await asyncio.to_thread(lambda: s.invites.find_one({"_id": str(p.get("invite_id", ""))}))
        if inv is None or inv.get("status") != "pending":
            return "The invitation is no longer pending."
        ws = await asyncio.to_thread(lambda: s.workspaces.find_one({"_id": inv["ws"]}))
        embed = discord.Embed(title="You were invited to a workspace", color=F.COLOR_PURPLE,
                              description=f"**{_cut(ws.get('name') if ws else 'A workspace', 80)}** invited you to join their team on Tobi.\n\nOpen the **Workspace** page on the website to accept or decline. The invitation expires in {P.INVITE_DAYS} days.")
        view = None
        if SITE():
            view = discord.ui.View()
            view.add_item(discord.ui.Button(label="Open website", style=discord.ButtonStyle.link, url=SITE()))
        ok, why = await dm_user(bot, inv["user_id"], embed=embed, view=view)
        return "Invitation sent by DM." if ok else f"Could not DM them ({why}). They will see the invitation on the Workspace page."
    if t in ("partner_build_notify", "partner_build_decision"):
        b = await asyncio.to_thread(lambda: s.builds.find_one({"_id": str(p.get("build_id", ""))}))
        if b is None:
            return "That build no longer exists."
        if t == "partner_build_notify":
            if b.get("status") != "awaiting_approval":
                return "That build is no longer waiting."
            return await notify_build_waiting(bot, b)
        if b.get("status") not in ("approved", "rejected"):
            return "That build was not answered yet."
        return await finish_build_decision(bot, b)
    raise ValueError("Unknown workspace job.")


def register(bot):
    bot.add_dynamic_items(PartnerReviewButton, PartnerReplyButton)

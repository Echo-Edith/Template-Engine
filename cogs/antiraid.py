"""Anti-raid shield for ONE server (ANTIRAID_GUILD_ID). Watches new joins and, when a raid looks likely, stops @everyone from talking until it is unlocked.
Everything is event driven: nothing polls the database. The settings and the lock state are saved in db_settings["antiraid"] only when they change.

What counts as a raid (both limits are set in the Owner Panel):
  - mass join:      N people join within S seconds
  - young accounts: M accounts younger than D days join within W seconds
How the lock works: the chat permissions of the @everyone role are switched off, and the few channels where @everyone has an explicit "allow send messages"
get that overwrite set to deny. Roles that have their own Send Messages (staff, for example) can keep talking. Unlocking puts back exactly what was taken away."""
import asyncio
import time
from typing import Dict, List, Optional

import discord
from discord.ext import commands, tasks

import guard_rules as G
from cogs import features as F

ANTIRAID_GUILD_ID = 1284513257574629458
DOC_ID = "antiraid"
CHAT_BITS = ("send_messages", "send_messages_in_threads", "create_public_threads", "create_private_threads", "add_reactions")
CHAT_MASK = discord.Permissions(**{b: True for b in CHAT_BITS}).value
MAX_OVERWRITES = 60
LIST_CHANNELS, LIST_ROLES = 250, 200

CFG: dict = dict(G.RAID_DEFAULTS)
STATE: dict = {"locked": False, "since": 0.0, "unlock_at": 0.0, "reason": "", "by": "", "saved_perms": 0, "saved_overwrites": [], "partial": ""}
WATCH = G.RaidWatch()
LISTS: dict = {"channels": [], "roles": []}


def _blank_state() -> dict:
    return {"locked": False, "since": 0.0, "unlock_at": 0.0, "reason": "", "by": "", "saved_perms": 0, "saved_overwrites": [], "partial": ""}


def _doc() -> dict:
    return {"config": CFG, "state": STATE, "updated": time.time()}


def _save(with_lists: bool = False) -> bool:
    if F.db_settings is None:
        return False
    try:
        data = _doc()
        if with_lists:
            data["lists"] = LISTS
        F.db_settings.update_one({"_id": DOC_ID}, {"$set": data}, upsert=True)
        return True
    except Exception as e:
        print(f"[Anti-Raid Save Error] {e}")
        return False


def _load():
    global CFG, STATE
    if F.db_settings is None:
        return
    try:
        doc = F.db_settings.find_one({"_id": DOC_ID}) or {}
    except Exception as e:
        print(f"[Anti-Raid Load Error] {e}")
        return
    CFG = G.clean_raid_config(doc.get("config"))
    st = doc.get("state") if isinstance(doc.get("state"), dict) else {}
    STATE = dict(_blank_state(), **{k: st[k] for k in _blank_state() if k in st})
    STATE["locked"] = bool(STATE["locked"])


def can_unlock(user) -> bool:
    perms = getattr(user, "guild_permissions", None)
    return bool((perms and perms.administrator) or user.id == F.BOT_OWNER_ID or str(user.id) in F.COMMAND_ADMINS)


class AntiRaidUnlockButton(discord.ui.DynamicItem[discord.ui.Button], template=r"antiraid:unlock"):
    """The Unlock button of the alert message. It keeps working after a restart."""

    def __init__(self):
        super().__init__(discord.ui.Button(label="Unlock chat", style=discord.ButtonStyle.success, custom_id="antiraid:unlock", emoji="🔓"))

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match, /):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        if interaction.guild is None or interaction.guild.id != ANTIRAID_GUILD_ID or not can_unlock(interaction.user):
            await interaction.response.send_message(embed=F.embed_err("Permission Denied", "Only administrators can unlock the server."), ephemeral=True)
            return
        cog: Optional["AntiRaidCog"] = interaction.client.get_cog("AntiRaidCog")
        if cog is None:
            await interaction.response.send_message(embed=F.embed_err("Not Ready", "Try again in a moment."), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            did = await cog.unlock(interaction.guild, f"{interaction.user} ({interaction.user.id})")
        except Exception as e:
            await interaction.followup.send(embed=F.embed_err("Could Not Unlock", str(e)[:500]), ephemeral=True)
            return
        await interaction.followup.send(embed=F.embed_ok("Unlocked", "Everyone can talk again." if did else "The server was already unlocked."), ephemeral=True)


class AntiRaidCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._guard = asyncio.Lock()
        self._start: Optional[asyncio.Task] = None

    async def cog_load(self):
        self.bot.add_dynamic_items(AntiRaidUnlockButton)
        self._start = asyncio.create_task(self._startup())
        self.timer_loop.start()

    async def cog_unload(self):
        self.timer_loop.cancel()
        if self._start:
            self._start.cancel()

    async def _startup(self):
        await asyncio.to_thread(_load)
        await self.bot.wait_until_ready()
        guild = self.bot.get_guild(ANTIRAID_GUILD_ID)
        if guild is None:
            print("[Anti-Raid] The bot is not in the protected server, so the shield is idle.")
            return
        await self._refresh_lists(guild)
        print(f"[Anti-Raid] {'ON' if CFG['enabled'] else 'off'} for {guild.name}" + (" (the server is LOCKED right now)" if STATE["locked"] else "") + ".")

    async def _refresh_lists(self, guild: discord.Guild):
        LISTS["channels"] = [{"id": str(c.id), "name": c.name, "category": c.category.name if c.category else ""} for c in guild.text_channels[:LIST_CHANNELS]]
        LISTS["roles"] = [{"id": str(r.id), "name": r.name} for r in sorted(guild.roles, key=lambda r: -r.position) if not r.is_default() and not r.managed][:LIST_ROLES]
        await asyncio.to_thread(_save, True)

    # ----- detection -----
    @commands.Cog.listener("on_member_join")
    async def raid_on_join(self, member: discord.Member):
        if member.guild.id != ANTIRAID_GUILD_ID or member.bot or not CFG["enabled"] or STATE["locked"]:
            return
        age = max(0.0, (discord.utils.utcnow() - member.created_at).total_seconds() / 86400.0)
        hit = WATCH.note(CFG, time.monotonic(), age, f"{member} ({member.id}), account {age:.0f} days old" if age >= 1 else f"{member} ({member.id}), account under 1 day old")
        if hit:
            kind, hits = hit
            try:
                await self.lock(member.guild, G.raid_reason(kind, CFG, hits), "automatic", [h[2] for h in hits])
            except Exception as e:
                print(f"[Anti-Raid Error] lock failed: {e}")

    # ----- lock and unlock -----
    async def lock(self, guild: discord.Guild, reason: str, by: str, accounts: Optional[List[str]] = None) -> bool:
        """Locks the chat. Returns False when it was already locked. Raises ValueError with a plain message when it cannot."""
        async with self._guard:
            if STATE["locked"]:
                return False
            me = guild.me
            if not me.guild_permissions.manage_roles:
                raise ValueError("I need the Manage Roles permission to lock the server.")
            role = guild.default_role
            skip = set(CFG["skip_channel_ids"]) | ({CFG["alert_channel_id"]} if CFG["alert_channel_id"] else set())
            targets = []
            for ch in guild.text_channels:
                if ch.id in skip:
                    continue
                if ch.overwrites_for(role).send_messages is True:
                    targets.append(ch)
            partial = ""
            if len(targets) > MAX_OVERWRITES:
                partial = f"{len(targets) - MAX_OVERWRITES} channel(s) with an explicit allow could not be locked."
                targets = targets[:MAX_OVERWRITES]
            if targets and not me.guild_permissions.manage_channels:
                partial = partial or "I need Manage Channels to lock the channels where everyone is explicitly allowed to talk."
                targets = []
            STATE.update(_blank_state())
            STATE.update({"locked": True, "since": time.time(), "reason": reason[:300], "by": by[:100], "saved_perms": role.permissions.value,
                          "saved_overwrites": [c.id for c in targets], "partial": partial,
                          "unlock_at": time.time() + CFG["auto_unlock_minutes"] * 60 if CFG["auto_unlock_minutes"] else 0.0})
            await asyncio.to_thread(_save)          # saved first, so a restart in the middle can still unlock cleanly
            why = f"Anti-raid lock: {reason}"[:480]
            try:
                locked = discord.Permissions(role.permissions.value & ~CHAT_MASK)
                await role.edit(permissions=locked, reason=why)
                for ch in targets:
                    ow = ch.overwrites_for(role)
                    ow.send_messages = False
                    await ch.set_permissions(role, overwrite=ow, reason=why)
            except discord.Forbidden:
                STATE.update(_blank_state())
                await asyncio.to_thread(_save)
                raise ValueError("Discord refused. My role must be above @everyone and have Manage Roles (and Manage Channels).")
            except discord.HTTPException as e:
                partial = f"Locked, but Discord stopped part of the work: {str(e)[:100]}"
                STATE["partial"] = partial
                await asyncio.to_thread(_save)
        await self._alert_locked(guild, reason, by, accounts or [])
        print(f"[Anti-Raid] LOCKED {guild.name} ({by}): {reason}")
        return True

    async def unlock(self, guild: discord.Guild, by: str) -> bool:
        """Puts back what the lock took away. Returns False when the server was not locked."""
        async with self._guard:
            if not STATE["locked"]:
                return False
            role = guild.default_role
            why = f"Anti-raid unlock ({by})"[:480]
            # only the chat bits we switched off are given back, so changes made by hand in the meantime are kept
            restored = discord.Permissions(role.permissions.value | (int(STATE["saved_perms"]) & CHAT_MASK))
            try:
                if restored.value != role.permissions.value:
                    await role.edit(permissions=restored, reason=why)
                for cid in STATE["saved_overwrites"]:
                    ch = guild.get_channel(int(cid))
                    if isinstance(ch, discord.TextChannel):
                        ow = ch.overwrites_for(role)
                        if ow.send_messages is False:
                            ow.send_messages = True
                            await ch.set_permissions(role, overwrite=ow, reason=why)
            except discord.Forbidden:
                raise ValueError("Discord refused. My role must be above @everyone and have Manage Roles (and Manage Channels).")
            since = STATE["since"]
            STATE.update(_blank_state())
            WATCH.clear()
            await asyncio.to_thread(_save)
        await self._alert_unlocked(guild, by, since)
        print(f"[Anti-Raid] UNLOCKED {guild.name} ({by})")
        return True

    async def _alert_channel(self, guild: discord.Guild) -> Optional[discord.TextChannel]:
        ch = guild.get_channel(CFG["alert_channel_id"]) if CFG["alert_channel_id"] else None
        if isinstance(ch, discord.TextChannel):
            pm = ch.permissions_for(guild.me)
            if pm.view_channel and pm.send_messages and pm.embed_links:
                return ch
        return None

    async def _alert_locked(self, guild: discord.Guild, reason: str, by: str, accounts: List[str]):
        ch = await self._alert_channel(guild)
        if ch is None:
            return
        embed = discord.Embed(title="Raid protection: chat is locked", color=0xF43F5E,
                              description="@everyone cannot talk right now. Roles that have their own Send Messages permission (like staff) can still talk.")
        embed.add_field(name="Why", value=reason[:1000], inline=False)
        embed.add_field(name="Started by", value="The raid watch" if by == "automatic" else by[:200], inline=True)
        if STATE["unlock_at"]:
            embed.add_field(name="Unlocks by itself", value=f"<t:{int(STATE['unlock_at'])}:R>", inline=True)
        else:
            embed.add_field(name="Unlocks by itself", value="No. Press the button below.", inline=True)
        if accounts:
            shown = "\n".join(accounts[:10]) + (f"\nand {len(accounts) - 10} more" if len(accounts) > 10 else "")
            embed.add_field(name="Accounts that joined", value=shown[:1000], inline=False)
        if STATE["partial"]:
            embed.add_field(name="Heads up", value=STATE["partial"][:500], inline=False)
        view = discord.ui.View(timeout=None)
        view.add_item(AntiRaidUnlockButton())
        content = f"<@&{CFG['alert_role_id']}>" if CFG["alert_role_id"] and guild.get_role(CFG["alert_role_id"]) else None
        try:
            await ch.send(content=content, embed=embed, view=view, allowed_mentions=discord.AllowedMentions(roles=True, everyone=False, users=False))
        except discord.HTTPException as e:
            print(f"[Anti-Raid Error] alert failed: {e}")

    async def _alert_unlocked(self, guild: discord.Guild, by: str, since: float):
        ch = await self._alert_channel(guild)
        if ch is None:
            return
        mins = max(1, round((time.time() - since) / 60)) if since else 0
        embed = discord.Embed(title="Raid protection: chat is unlocked", color=0x2ECC71,
                              description=f"Everyone can talk again. Unlocked by {by}." + (f" The lock lasted about {mins} minute(s)." if mins else ""))
        try:
            await ch.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            pass

    @tasks.loop(seconds=20)
    async def timer_loop(self):
        if not STATE["locked"] or not STATE["unlock_at"] or time.time() < STATE["unlock_at"]:
            return
        guild = self.bot.get_guild(ANTIRAID_GUILD_ID)
        if guild is None:
            return
        try:
            await self.unlock(guild, "the timer")
        except Exception as e:
            STATE["unlock_at"] = time.time() + 300           # try again in 5 minutes
            print(f"[Anti-Raid Error] automatic unlock failed: {e}")

    @timer_loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    # ----- Owner Panel jobs -----
    async def run_job(self, job_type: str, p: dict) -> str:
        guild = self.bot.get_guild(ANTIRAID_GUILD_ID)
        if guild is None:
            raise ValueError("The bot is not in the protected server.")
        if job_type == "antiraid_refresh":
            await self._refresh_lists(guild)
            return f"Refreshed the channel and role lists ({len(LISTS['channels'])} channels, {len(LISTS['roles'])} roles)."
        if job_type == "antiraid_lock":
            did = await self.lock(guild, "The owner locked the server from the Owner Panel.", "the owner")
            return "The chat is locked." if did else "The server was already locked."
        if job_type == "antiraid_unlock":
            did = await self.unlock(guild, "the owner")
            return "The chat is unlocked." if did else "The server was not locked."
        if job_type == "antiraid_config":
            global CFG
            raw = dict(p)
            if "skip" in raw:
                raw["skip_channel_ids"] = raw.pop("skip")
            new = G.clean_raid_config(raw, CFG)
            for key, label in (("alert_channel_id", "alert channel"), ("alert_role_id", "role to ping")):
                if str(raw.get(key) or "").strip() and not new[key]:
                    raise ValueError(f"The {label} is not valid. Refresh the lists and pick it again.")
            for key, label in (("alert_channel_id", "alert channel"),):
                if new[key] and not isinstance(guild.get_channel(new[key]), discord.TextChannel):
                    raise ValueError(f"The {label} is not a text channel of the protected server. Refresh the lists and pick it again.")
            if new["alert_role_id"] and guild.get_role(new["alert_role_id"]) is None:
                raise ValueError("The role to ping does not exist. Refresh the lists and pick it again.")
            if new["enabled"] and not guild.me.guild_permissions.manage_roles:
                raise ValueError("Give the bot the Manage Roles permission first, then turn the shield on.")
            CFG = new
            if STATE["locked"]:
                STATE["unlock_at"] = STATE["since"] + CFG["auto_unlock_minutes"] * 60 if CFG["auto_unlock_minutes"] else 0.0
            WATCH.clear()
            await asyncio.to_thread(_save, True)
            warn = "" if guild.me.guild_permissions.manage_channels else " Note: without Manage Channels, channels where @everyone is explicitly allowed to talk stay open during a lock."
            return ("Anti-raid is ON." if CFG["enabled"] else "Anti-raid is off.") + " Settings saved." + warn
        raise ValueError("Unknown anti-raid action.")


async def setup(bot: commands.Bot):
    await bot.add_cog(AntiRaidCog(bot))

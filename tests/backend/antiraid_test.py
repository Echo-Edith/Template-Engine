import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, time, asyncio
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test")
import datetime as dt
import discord
from discord.ext import commands
import guard_rules as G
from cogs import features as F
from cogs import antiraid as A

# ---------- fakes
class FRole:
    def __init__(s, id, perms, name="@everyone", default=False, managed=False, position=0):
        s.id = id; s.permissions = perms; s.name = name; s._default = default; s.managed = managed; s.position = position; s.edits = []
    def is_default(s): return s._default
    async def edit(s, permissions=None, reason=None):
        if s.fail: raise s.fail
        s.permissions = permissions; s.edits.append(permissions.value)
    fail = None
class FMember(discord.Member):
    def __init__(s, id, age_days=100, bot=False, perms=None):
        s._id = id; s._bot = bot; s._age = age_days; s._perms = perms or discord.Permissions.none(); s.guild = GUILD
    id = property(lambda s: s._id); bot = property(lambda s: s._bot); guild_permissions = property(lambda s: s._perms)
    created_at = property(lambda s: discord.utils.utcnow() - dt.timedelta(days=s._age))
    def __str__(s): return f"user{s._id}"
class FChan(discord.TextChannel):
    def __init__(s, id, name, allow=False, can=True):
        s._id = id; s._name = name; s.ow = discord.PermissionOverwrite(send_messages=True) if allow else discord.PermissionOverwrite(); s.sent = []; s.can = can; s.sets = []
    id = property(lambda s: s._id); name = property(lambda s: s._name); category = property(lambda s: None)
    def overwrites_for(s, role): return discord.PermissionOverwrite.from_pair(*s.ow.pair())
    async def set_permissions(s, role, overwrite=None, reason=None):
        if s.fail: raise s.fail
        s.ow = overwrite or discord.PermissionOverwrite(); s.sets.append(overwrite)
    fail = None
    def permissions_for(s, m): return discord.Permissions(view_channel=s.can, send_messages=s.can, embed_links=s.can)
    async def send(s, content=None, **kw): s.sent.append((content, kw))
class FGuild:
    id = A.ANTIRAID_GUILD_ID; name = "Raid Test"
GUILD = FGuild()
base = discord.Permissions(view_channel=True, send_messages=True, add_reactions=True, embed_links=True, create_public_threads=True, send_messages_in_threads=True, read_message_history=True)
everyone = FRole(GUILD.id, base, default=True); staff = FRole(5 * 10 ** 17, discord.Permissions(send_messages=True), "Staff", position=3)
GUILD.default_role = everyone; GUILD.me = FMember(1, perms=discord.Permissions(manage_roles=True, manage_channels=True))
ids = iter(range(10 ** 17, 10 ** 17 + 500))
chat = FChan(next(ids), "chat", allow=True); rules = FChan(next(ids), "rules"); verify = FChan(next(ids), "verify", allow=True); alerts = FChan(next(ids), "alerts", allow=True); announce = FChan(next(ids), "news", allow=True)
GUILD.text_channels = [chat, rules, verify, alerts, announce]; GUILD.roles = [everyone, staff]
GUILD.get_channel = lambda i: {c.id: c for c in GUILD.text_channels}.get(i)
GUILD.get_role = lambda i: {r.id: r for r in GUILD.roles}.get(i)
class DB:
    def __init__(s): s.doc = {}; s.writes = 0
    def update_one(s, q, u, upsert=False):
        import copy; s.doc.update(copy.deepcopy(u["$set"])); s.writes += 1
    def find_one(s, q): return dict(s.doc, _id="antiraid") if s.doc else None
F.db_settings = DB()
bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
bot.get_guild = lambda i: GUILD if i == A.ANTIRAID_GUILD_ID else None
cog = A.AntiRaidCog(bot)
def joins(n, age=100, gap=0.0):
    return [FMember(next(ids), age) for _ in range(n)]
def mono(): return time.monotonic()

async def main():
    # ---- config
    assert A.CFG["enabled"] is False
    assert "5 channels, 1 roles" in await cog.run_job("antiraid_refresh", {})
    out = await cog.run_job("antiraid_config", {"enabled": True, "join_count": 5, "join_window": 10, "young_days": 7, "young_count": 3, "young_window": 60, "auto_unlock_minutes": 30,
                                                 "alert_channel_id": str(alerts.id), "alert_role_id": str(staff.id), "skip": f"{verify.id},{verify.id},bad"})
    assert "ON" in out and A.CFG["enabled"] and A.CFG["alert_channel_id"] == alerts.id and A.CFG["skip_channel_ids"] == [verify.id], A.CFG
    assert F.db_settings.doc["config"]["enabled"] is True and "lists" in F.db_settings.doc and len(F.db_settings.doc["lists"]["channels"]) == 5 and [r["name"] for r in F.db_settings.doc["lists"]["roles"]] == ["Staff"]
    for bad in ({"alert_channel_id": "123"}, {"alert_channel_id": str(10 ** 17 + 400)}, {"alert_role_id": str(10 ** 17 + 400)}):
        try: await cog.run_job("antiraid_config", bad); raise SystemExit(f"must refuse {bad}")
        except ValueError: pass
    assert A.CFG["alert_channel_id"] == alerts.id, "a refused change keeps the old settings"
    r = await cog.run_job("antiraid_config", {"join_count": 99999, "join_window": 0}); assert A.CFG["join_count"] == 50 and A.CFG["join_window"] == 2, "numbers are kept inside safe limits"
    await cog.run_job("antiraid_config", {"join_count": 5, "join_window": 10})
    GUILD.me._perms = discord.Permissions(manage_channels=True)
    try: await cog.run_job("antiraid_config", {"enabled": True}); raise SystemExit("needs Manage Roles")
    except ValueError as e: assert "Manage Roles" in str(e)
    GUILD.me._perms = discord.Permissions(manage_roles=True, manage_channels=True)
    print("config OK")

    # ---- detection
    A.CFG["enabled"] = False
    for m in joins(10): await cog.raid_on_join(m)
    assert not A.STATE["locked"], "off means off"
    A.CFG["enabled"] = True; A.WATCH.clear()
    other = FMember(next(ids)); other.guild = type("G", (), {"id": 5})()
    for m in joins(10): m.guild = other.guild; await cog.raid_on_join(m)
    assert not A.STATE["locked"], "other servers are ignored"
    for m in [FMember(next(ids), bot=True) for _ in range(10)]: await cog.raid_on_join(m)
    assert not A.STATE["locked"], "bots do not count"
    for m in joins(4): await cog.raid_on_join(m)
    assert not A.STATE["locked"], "4 old accounts in a row is below the limit of 5"
    # young accounts, joined slowly (outside the 10 second window)
    A.WATCH.clear(); t0 = mono()
    class Clock:  # drive the clock for the slow case
        now = t0
    import time as _t
    orig_mono = _t.monotonic
    try:
        A.time.monotonic = lambda: Clock.now
        for m in joins(2, age=2): await cog.raid_on_join(m); Clock.now += 20
        assert not A.STATE["locked"]
        await cog.raid_on_join(FMember(next(ids), 40)); Clock.now += 5
        assert not A.STATE["locked"], "an old account does not count as young"
        await cog.raid_on_join(FMember(next(ids), 3))
    finally:
        A.time.monotonic = orig_mono
    assert A.STATE["locked"] and "younger than 7 days" in A.STATE["reason"], A.STATE
    print("detection (young accounts) OK")

    # ---- what the lock did
    assert not (everyone.permissions.value & A.CHAT_MASK), "the chat bits are gone from @everyone"
    assert everyone.permissions.view_channel and everyone.permissions.read_message_history and everyone.permissions.embed_links, "everything else stays"
    assert chat.ow.send_messages is False and announce.ow.send_messages is False, "explicit allows are overridden"
    assert verify.ow.send_messages is True and alerts.ow.send_messages is True, "skip channel and alert channel are not touched"
    assert rules.ow.send_messages is None and rules.sets == []
    assert sorted(A.STATE["saved_overwrites"]) == sorted([chat.id, announce.id]) and A.STATE["saved_perms"] == base.value
    assert A.STATE["unlock_at"] > time.time() + 29 * 60 and F.db_settings.doc["state"]["locked"] is True and F.db_settings.doc["state"]["saved_perms"] == base.value
    content, kw = alerts.sent[-1]; assert content == f"<@&{staff.id}>" and kw["embed"].title.startswith("Raid protection: chat is locked") and kw["view"].children[0].custom_id == "antiraid:unlock"
    assert kw["allowed_mentions"].everyone is False and kw["allowed_mentions"].roles is True
    assert "joined" in str([f.name for f in kw["embed"].fields]) and any("account" in f.value for f in kw["embed"].fields)
    assert await cog.lock(GUILD, "again", "x") is False, "locking twice does nothing"
    n = len(alerts.sent)
    for m in joins(20): await cog.raid_on_join(m)
    assert len(alerts.sent) == n, "no second alert while locked"
    print("lock OK")

    # ---- restart while locked
    saved = F.db_settings.doc; A.STATE.update(A._blank_state()); A.CFG.update(G.RAID_DEFAULTS); A._load()
    assert A.STATE["locked"] and A.CFG["enabled"] and A.CFG["alert_channel_id"] == alerts.id and sorted(A.STATE["saved_overwrites"]) == sorted([chat.id, announce.id])

    # ---- unlock keeps manual changes, restores the rest
    everyone.permissions = discord.Permissions(everyone.permissions.value | discord.Permissions(attach_files=True).value)     # someone added attach files meanwhile
    assert await cog.unlock(GUILD, "tester") is True
    assert everyone.permissions.value == base.value | discord.Permissions(attach_files=True).value, "chat bits back and the manual change kept"
    assert chat.ow.send_messages is True and announce.ow.send_messages is True and rules.ow.send_messages is None
    assert not A.STATE["locked"] and F.db_settings.doc["state"]["locked"] is False and not A.WATCH.joins
    assert alerts.sent[-1][1]["embed"].title.endswith("unlocked") and "tester" in alerts.sent[-1][1]["embed"].description
    assert await cog.unlock(GUILD, "x") is False
    print("unlock OK")

    # ---- mass join, a manual change of an overwrite while locked
    everyone.permissions = base
    for m in joins(5): await cog.raid_on_join(m)
    assert A.STATE["locked"] and "5 people joined within 10 seconds" in A.STATE["reason"]
    chat.ow = discord.PermissionOverwrite(send_messages=None)          # staff reset the overwrite by hand while locked
    await cog.unlock(GUILD, "x"); assert chat.ow.send_messages is None, "an overwrite changed by hand is not touched on unlock"
    # ---- owner jobs, timer
    assert "locked" in await cog.run_job("antiraid_lock", {}) and A.STATE["locked"] and A.STATE["by"] == "the owner"
    assert "already locked" in await cog.run_job("antiraid_lock", {})
    A.STATE["unlock_at"] = time.time() - 1; await cog.timer_loop.coro(cog); assert not A.STATE["locked"], "the timer unlocks"
    await cog.run_job("antiraid_lock", {}); A.CFG["auto_unlock_minutes"] = 0; A.STATE["unlock_at"] = 0
    await cog.timer_loop.coro(cog); assert A.STATE["locked"], "0 minutes means it stays locked"
    await cog.run_job("antiraid_config", {"auto_unlock_minutes": 10}); assert 590 < A.STATE["unlock_at"] - time.time() <= 600 + (time.time() - A.STATE["since"]), "changing the minutes updates the running lock"
    A.STATE["unlock_at"] = time.time() - 1; everyone.fail = discord.Forbidden(type("R", (), {"status": 403, "reason": "x"})(), "no")
    await cog.timer_loop.coro(cog); assert A.STATE["locked"] and A.STATE["unlock_at"] > time.time() + 200, "a failed automatic unlock tries again later"
    everyone.fail = None; await cog.run_job("antiraid_unlock", {}); assert not A.STATE["locked"]
    assert "not locked" in await cog.run_job("antiraid_unlock", {})
    # ---- a lock that Discord refuses leaves nothing behind
    everyone.permissions = base; everyone.fail = discord.Forbidden(type("R", (), {"status": 403, "reason": "x"})(), "no")
    try: await cog.run_job("antiraid_lock", {}); raise SystemExit("must raise")
    except ValueError as e: assert "Manage Roles" in str(e)
    assert not A.STATE["locked"] and F.db_settings.doc["state"]["locked"] is False
    everyone.fail = None
    GUILD.me._perms = discord.Permissions(manage_channels=True)
    try: await cog.run_job("antiraid_lock", {}); raise SystemExit("needs Manage Roles")
    except ValueError: pass
    # without Manage Channels the role is still locked and the alert says what stayed open
    GUILD.me._perms = discord.Permissions(manage_roles=True); everyone.permissions = base; chat.ow = discord.PermissionOverwrite(send_messages=True)
    await cog.run_job("antiraid_lock", {}); assert A.STATE["locked"] and "Manage Channels" in A.STATE["partial"] and chat.ow.send_messages is True
    assert "Heads up" in [f.name for f in alerts.sent[-1][1]["embed"].fields]
    GUILD.me._perms = discord.Permissions(manage_roles=True, manage_channels=True); await cog.unlock(GUILD, "x")
    # no alert channel configured: still locks
    await cog.run_job("antiraid_config", {"alert_channel_id": ""}); n = len(alerts.sent); await cog.run_job("antiraid_lock", {}); assert A.STATE["locked"] and len(alerts.sent) == n; await cog.unlock(GUILD, "x")
    print("jobs, timer, failures OK")

    # ---- the unlock button
    class Resp:
        def __init__(s): s.sent = []; s.deferred = False
        async def send_message(s, *a, **k): s.sent.append(k)
        async def defer(s, **k): s.deferred = True
    class Inter:
        def __init__(s, user, guild=GUILD): s.user = user; s.guild = guild; s.response = Resp(); s.followup = Resp(); s.client = bot
        async def _x(s): pass
    followup_send = Resp.send_message
    Resp.send = lambda s, *a, **k: s.sent.append(k) or asyncio.sleep(0)
    async def _send(s, *a, **k): s.sent.append(k)
    Resp.send = _send
    bot.get_cog = lambda n: cog if n == "AntiRaidCog" else None
    await cog.run_job("antiraid_lock", {}); btn = A.AntiRaidUnlockButton()
    i = Inter(FMember(next(ids))); await btn.callback(i); assert A.STATE["locked"] and "Permission Denied" in i.response.sent[0]["embed"].title, "ordinary members cannot unlock"
    i = Inter(FMember(next(ids), perms=discord.Permissions(manage_messages=True))); await btn.callback(i); assert A.STATE["locked"], "a mod without Administrator cannot either"
    i = Inter(FMember(next(ids), perms=discord.Permissions(administrator=True)), guild=type("G", (), {"id": 5})()); await btn.callback(i); assert A.STATE["locked"], "wrong server"
    i = Inter(FMember(next(ids), perms=discord.Permissions(administrator=True))); await btn.callback(i); assert not A.STATE["locked"] and "Unlocked" in i.followup.sent[0]["embed"].title
    i = Inter(FMember(next(ids), perms=discord.Permissions(administrator=True))); await btn.callback(i); assert "already unlocked" in i.followup.sent[0]["embed"].description
    print("button OK")
    # ---- writes stay small: nothing is saved by joins that do not trigger
    w = F.db_settings.writes; A.WATCH.clear()
    for m in joins(3): await cog.raid_on_join(m)
    assert F.db_settings.writes == w, "joins alone never write to the database"
asyncio.run(main())
print("ANTIRAID TESTS PASSED")

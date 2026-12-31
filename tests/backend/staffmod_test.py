import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio, json
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
import mongomock, discord
from datetime import timedelta
from cogs import features as F
from cogs import staffmod as S

db = mongomock.MongoClient().db
F.db_settings, F.db_premium, F.db_cases, F.db_counters = db.settings, db.premium, db.cases, db.counters
OWNER = next(iter(F.OWNER_IDS)); STAFF = "222222222222222222"; PLAIN = "333333333333333333"
db.premium.insert_one({"discord_id": STAFF, "staff": True})
GID = 111111111111111111; GID2 = 999999999999999999
db.settings.insert_one({"_id": "staff_panel", "guilds": [str(GID)]})

class Resp: status = 403; reason = "x"
def forbidden(): return discord.Forbidden(Resp(), "no")
def notfound(): r = Resp(); r.status = 404; return discord.NotFound(r, "no")
class Role:
    def __init__(s, pos): s.position = pos
    def __le__(s, o): return s.position <= o.position
    def __lt__(s, o): return s.position < o.position
class Perms: administrator = False
class Member:
    def __init__(s, uid, pos=1, admin=False, muted=False, dm_ok=True):
        s.id = uid; s.display_name = f"M{uid % 1000}"; s.top_role = Role(pos); s.guild_permissions = Perms(); s.guild_permissions.administrator = admin
        s.muted = muted; s.dm_ok = dm_ok; s.dms = []; s.timeouts = []; s.kicked = False; s.fail = False
    def is_timed_out(s): return s.muted
    async def timeout(s, delta, reason=None):
        if s.fail: raise forbidden()
        s.timeouts.append((delta, reason)); s.muted = delta is not None
    async def kick(s, reason=None):
        if s.fail: raise forbidden()
        s.kicked = True
    async def send(s, embed=None):
        if not s.dm_ok: raise forbidden()
        s.dms.append(embed)
class FakeChan(discord.TextChannel):
    def __init__(s, cid, name="general"):
        s.id = cid; s.name = name; s.ow = discord.PermissionOverwrite(); s.sent = []; s.slow = 0; s.fail = False
    def overwrites_for(s, role): return s.ow
    async def set_permissions(s, role, overwrite=None, reason=None):
        if s.fail: raise forbidden()
        s.ow = overwrite
    async def send(s, embed=None, **k): s.sent.append(embed)
    async def edit(s, **k):
        if s.fail: raise forbidden()
        s.slow = k.get("slowmode_delay", s.slow)
class Guild:
    def __init__(s):
        s.id = GID; s.name = "TE"; s.owner_id = 444444444444444444; s.me = Member(555555555555555555, pos=10); s.default_role = object()
        s.members = {}; s.bans = {}; s.channels = {}; s.banned_calls = []; s.fail_ban = False
    def get_member(s, uid): return s.members.get(uid)
    async def fetch_member(s, uid):
        if uid in s.members: return s.members[uid]
        raise notfound()
    def get_channel(s, cid): return s.channels.get(cid)
    async def fetch_ban(s, obj):
        if obj.id in s.bans: return s.bans[obj.id]
        raise notfound()
    async def ban(s, obj, reason=None, delete_message_seconds=0):
        if s.fail_ban: raise forbidden()
        s.bans[obj.id] = True; s.banned_calls.append((obj.id, delete_message_seconds, reason))
    async def unban(s, obj, reason=None): s.bans.pop(obj.id, None)
class Bot:
    def __init__(s, g): s.g = g; s.user = g.me
    def get_guild(s, gid): return s.g if gid == GID else None
    def get_user(s, uid): return None
    async def fetch_user(s, uid): raise notfound()

g = Guild(); bot = Bot(g)
def job(t, by=STAFF, **p): p.setdefault("guild_id", str(GID)); return {"type": t, "by": by, "params": p}
def run(j): return asyncio.run(S.run_staff_job(bot, j))
def bad(j, text):
    try: run(j)
    except ValueError as e: assert text in str(e), (text, str(e)); return
    raise AssertionError(f"expected an error with {text!r}")
def cases(uid): return list(db.cases.find({"user_id": str(uid)}))

# ---- 1. who may do this, and where
bad(job("staff_mod", by=PLAIN, action="warn", user_id="777777777777777777", reason="x"), "Only staff")
bad(job("staff_mod", by="abc", action="warn", user_id="777777777777777777", reason="x"), "Only staff")
bad(job("staff_mod", guild_id=str(GID2), action="warn", user_id="777777777777777777", reason="x"), "not switched on")
g.members[777777777777777777] = M = Member(777777777777777777)
bad(job("staff_mod", action="warn", user_id="12345"), "valid Discord ID")
bad(job("staff_mod", action="dance", user_id=str(M.id)), "Pick what to do")
print("access ok")

# ---- 2. warn: needs a reason, case belongs to the staff member, the user is told but never who did it
bad(job("staff_mod", action="warn", user_id=str(M.id)), "needs a reason")
r = run(job("staff_mod", action="warn", user_id=str(M.id), reason="spam", message="please stop"))
c = cases(M.id); assert len(c) == 1 and c[0]["action"] == "warn" and c[0]["moderator_id"] == STAFF and c[0]["moderator_message"] == "please stop", c
assert "Warned M" in r and "Case #1" in r and "told by DM" in r, r
dm = M.dms[-1]; assert "spam" in str(dm.to_dict()) and STAFF not in str(dm.to_dict()), "the moderator is never named"
M.dm_ok = False; r = run(job("staff_mod", by=OWNER, action="warn", user_id=str(M.id), reason="again")); assert "DMs are closed" in r and cases(M.id)[-1]["moderator_id"] == OWNER; M.dm_ok = True
print("warn ok")

# ---- 3. mute / unmute
bad(job("staff_mod", action="mute", user_id=str(M.id), duration="soon"), "1s to 28d")
bad(job("staff_mod", action="mute", user_id=str(M.id), duration="29d"), "1s to 28d")
bad(job("staff_mod", action="mute", user_id=str(M.id)), "1s to 28d")
r = run(job("staff_mod", action="mute", user_id=str(M.id), duration="2h", reason="calm down")); assert M.muted and M.timeouts[-1][0] == timedelta(hours=2) and "audit" not in r
assert "via the website, by" in M.timeouts[-1][1], M.timeouts[-1][1]
assert [x["duration"] for x in cases(M.id) if x["action"] == "mute"] == ["2h"], cases(M.id)
M.fail = True; M.muted = False; bad(job("staff_mod", action="mute", user_id=str(M.id), duration="1h"), "Moderate Members"); M.fail = False
assert len([x for x in cases(M.id) if x["action"] == "mute"]) == 1, "a failed mute leaves no case"
M.muted = False; bad(job("staff_mod", action="unmute", user_id=str(M.id)), "not muted")
M.muted = True; r = run(job("staff_mod", action="unmute", user_id=str(M.id))); assert not M.muted and "Unmuted" in r
print("mute ok")

# ---- 4. kick
K = g.members[888888888888888801] = Member(888888888888888801)
K.fail = True; bad(job("staff_mod", action="kick", user_id=str(K.id), reason="x"), "Kick Members"); assert cases(K.id) == [], "failed kick removes its case"; K.fail = False
r = run(job("staff_mod", action="kick", user_id=str(K.id))); assert K.kicked and "Kicked" in r and cases(K.id)[0]["reason"] == "No reason provided" and K.dms
print("kick ok")

# ---- 5. ban (member and non-member), delete days, failure, unban
B = g.members[888888888888888802] = Member(888888888888888802)
r = run(job("staff_mod", action="ban", user_id=str(B.id), reason="raid", delete_days="9")); assert g.bans.get(B.id) and g.banned_calls[-1][1] == 7 * 86400 and B.dms and "told by DM" in r
r = run(job("staff_mod", action="ban", user_id="888888888888888803", reason="rule break", delete_days=2)); assert g.bans.get(888888888888888803) and g.banned_calls[-1][1] == 2 * 86400 and "DM" not in r, r
assert cases("888888888888888803")[0]["action"] == "ban"
g.fail_ban = True; bad(job("staff_mod", action="ban", user_id="888888888888888804"), "Ban Members"); g.fail_ban = False; assert cases("888888888888888804") == []
bad(job("staff_mod", action="unban", user_id="888888888888888899"), "not banned")
r = run(job("staff_mod", action="unban", user_id="888888888888888803")); assert 888888888888888803 not in g.bans and "Unbanned" in r
assert [x["action"] for x in cases("888888888888888803")] == ["ban", "unban"]
bad(job("staff_mod", action="warn", user_id="888888888888888805", reason="x"), "not in the server")
print("ban ok")

# ---- 6. people who cannot be moderated here
def protected(uid, text, **kw):
    n = db.cases.count_documents({}); bad(job("staff_mod", action=kw.pop("action", "kick"), user_id=str(uid), reason="x", **kw), text); assert db.cases.count_documents({}) == n, "no case is made"
protected(STAFF, "yourself")
protected(g.owner_id, "server owner")
protected(g.me.id, "myself")
protected(OWNER, "staff of the website")
db.premium.insert_one({"discord_id": "666666666666666601", "staff": True}); protected(666666666666666601, "staff of the website")
A = g.members[666666666666666602] = Member(666666666666666602, admin=True); protected(A.id, "administrator"); assert not A.kicked
H = g.members[666666666666666603] = Member(666666666666666603, pos=10); protected(H.id, "highest role"); assert not H.kicked
protected(A.id, "administrator", action="ban")
print("protections ok")

# ---- 7. channels
c1 = g.channels[100000000000000001] = FakeChan(100000000000000001)
r = run(job("staff_channel", channel_id=str(c1.id), action="lock")); assert c1.ow.send_messages is False and "Locked" in r and c1.sent
bad(job("staff_channel", channel_id=str(c1.id), action="lock"), "already locked")
r = run(job("staff_channel", channel_id=str(c1.id), action="unlock")); assert c1.ow.send_messages is None and "Unlocked" in r
bad(job("staff_channel", channel_id=str(c1.id), action="unlock"), "not locked")
r = run(job("staff_channel", channel_id=str(c1.id), action="slowmode", duration="30s")); assert c1.slow == 30 and "30s" in r, r
run(job("staff_channel", channel_id=str(c1.id), action="slowmode", duration="off")); assert c1.slow == 0
bad(job("staff_channel", channel_id=str(c1.id), action="slowmode", duration="7h"), "1s to 6h")
bad(job("staff_channel", channel_id=str(c1.id), action="slowmode", duration="x"), "1s to 6h")
bad(job("staff_channel", channel_id="100000000000000099", action="lock"), "text channel")
c1.fail = True; bad(job("staff_channel", channel_id=str(c1.id), action="lock"), "Manage Channels"); c1.fail = False
bad(job("staff_channel", channel_id=str(c1.id), action="explode"), "Pick what to do")
print("channels ok")

# ---- 8. cases
out = json.loads(run(job("staff_cases", user_id=str(M.id)))); assert out["total"] >= 3 and out["cases"][0]["case_id"] > out["cases"][-1]["case_id"] and "label" in out["cases"][0], out
assert json.loads(run(job("staff_cases", user_id="999999999999999998")))["total"] == 0
cid = cases("888888888888888802")[0]["case_id"]
r = run(job("staff_case_remove", case_id=str(cid))); assert "Removed case" in r and "still banned" in r, r
bad(job("staff_case_remove", case_id=str(cid)), "no case")
bad(job("staff_case_remove", case_id="abc"), "not a case number")
print("cases ok")

# ---- 9. it is wired into the bot's job runner (no owner check for staff, own check instead)
async def via_runner(by): return await F.run_owner_job(bot, {"type": "staff_cases", "by": by, "params": {"guild_id": str(GID), "user_id": str(M.id)}})
assert json.loads(asyncio.run(via_runner(STAFF)))["user_id"] == str(M.id)
try: asyncio.run(via_runner(PLAIN)); raise AssertionError("a normal member got through")
except ValueError as e: assert "Only staff" in str(e)
try: asyncio.run(F.run_owner_job(bot, {"type": "maintenance", "by": STAFF, "params": {"on": True}})); raise AssertionError("staff must not run owner jobs")
except ValueError as e: assert "not made by an owner" in str(e)
print("runner ok")
print("STAFFMOD TESTS PASSED")

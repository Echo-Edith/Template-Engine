import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio, types
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock
import keep_alive as K
from cogs import features as F
from cogs import commands as C
db = mongomock.MongoClient().db
K.db_settings = db["settings"]; F.db_settings = db["settings"]
BAD, OK, OWN = "555555555555555555", "666666666666666666", next(iter(K.OWNER_IDS))

# ---- bot: helpers
assert not F.is_web_banned(BAD)
assert F.set_web_ban(BAD, True, "spam", "1")
assert F.is_web_banned(BAD) and F.list_web_bans()[BAD]["reason"] == "spam"
assert K.db_settings.find_one({"_id": "web_ban"})["users"][BAD]["by"] == "1"
assert not F.is_user_blacklisted(BAD), "must NOT touch the bot blacklist"
assert K.db_settings.find_one({"_id": "blacklist"}) is None

# ---- bot: commands (owner only, id validation, staff protected)
class Resp:
    def __init__(s): s.sent=[]
    async def send_message(s, **k): s.sent.append(k)
    async def defer(s, **k): pass
    def is_done(s): return False
class FU:
    def __init__(s, e): s.sent=[]; s.e=e
    async def send(s, **k): s.sent.append(k)
def inter(uid):
    i = types.SimpleNamespace(user=types.SimpleNamespace(id=uid), response=Resp()); i.followup = FU(0); return i
cog = C.CommandsCog.__new__(C.CommandsCog) if hasattr(C, "CommandsCog") else None
if cog is None:
    cls = [v for v in vars(C).values() if isinstance(v, type) and hasattr(v, "web_ban_add")][0]
    cog = cls.__new__(cls)
def title(i):
    m = (i.followup.sent or i.response.sent)[-1]; return m["embed"].title
run = asyncio.run
i = inter(12345); run(cog.web_ban_add.callback(cog, i, OK, None)); assert title(i) == "Permission Denied"; assert not F.is_web_banned(OK)
i = inter(C.BOT_OWNER_ID); run(cog.web_ban_add.callback(cog, i, "abc", None)); assert title(i) == "Not A Discord ID"
i = inter(C.BOT_OWNER_ID); run(cog.web_ban_add.callback(cog, i, str(C.BOT_OWNER_ID), None)); assert title(i) == "Can't Ban Staff"
i = inter(C.BOT_OWNER_ID); run(cog.web_ban_add.callback(cog, i, f"<@{OK}>", "r")); assert title(i) == "Banned From The Website", title(i); assert F.is_web_banned(OK)
i = inter(C.BOT_OWNER_ID); run(cog.web_ban_add.callback(cog, i, OK, None)); assert title(i) == "Already Banned"
i = inter(C.BOT_OWNER_ID); run(cog.web_ban_list.callback(cog, i)); assert "Website Bans (2)" == title(i)
i = inter(C.BOT_OWNER_ID); run(cog.web_ban_remove.callback(cog, i, OK)); assert title(i) == "Website Ban Removed" and not F.is_web_banned(OK)
i = inter(C.BOT_OWNER_ID); run(cog.web_ban_remove.callback(cog, i, OK)); assert title(i) == "Not Banned"
print("bot OK")

# ---- website
app = K.app; app.testing = True
K._WB["at"] = 0
def login(c, uid):
    with c.session_transaction() as s: s["user"] = {"id": uid, "username": "u"}
c = app.test_client(); login(c, BAD)
r = c.get("/api/owner/blacklist"); assert r.status_code == 403 and "blocked" in r.get_json()["error"].lower(), r.status_code
r = c.get("/"); assert r.status_code == 403 and b"Access blocked" in r.data
r = c.post("/api/submit-design", json={}); assert r.status_code == 403
c2 = app.test_client(); login(c2, OK)
assert c2.get("/").status_code == 200
assert c2.post("/api/submit-design", json={}).status_code != 403
# owner can never be locked out, even with a hand-written ban
K.db_settings.update_one({"_id": "web_ban"}, {"$set": {f"users.{OWN}": {}}}, upsert=True); K._WB["at"] = 0
assert not K.is_blocked_user(OWN)
# removing the ban lets them back in after the short cache
F.set_web_ban(BAD, False); K._WB["at"] = 0
c = app.test_client(); login(c, BAD); assert c.get("/").status_code == 200
# sign-in: banned id is refused and no session is created
F.set_web_ban(BAD, True); K._WB["at"] = 0
class R:
    def __init__(s, j): s.j = j; s.ok = True
    def json(s): return s.j
def post(*a, **k): return R({"access_token": "t"})
def get(url, *a, **k): return R({"id": BAD, "username": "bad"}) if url.endswith("@me") else R([])
K.requests.post, K.requests.get = post, get
c = app.test_client(); r = c.get("/callback?code=x"); assert r.status_code == 403 and b"Access blocked" in r.data
with c.session_transaction() as s: assert "user" not in s
print("website OK")
print("ALL PASSED")

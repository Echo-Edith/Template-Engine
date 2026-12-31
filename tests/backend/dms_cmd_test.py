import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "t"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock
from cogs import features as F, commands as C
mc = mongomock.MongoClient().db; F.db_web_users = mc["web_users"]
class Resp:
    def __init__(s): s.sent = None
    async def send_message(s, **k): s.sent = k
class Inter:
    def __init__(s, uid): s.user = type("U", (), {"id": uid})(); s.response = Resp()
class Choice:
    def __init__(s, v): s.value = v
cog = C.CommandsCog.__new__(C.CommandsCog)
cb = C.CommandsCog.update_dms_cmd.callback
def run(uid, v):
    i = Inter(uid); asyncio.run(cb(cog, i, Choice(v))); return i.response.sent["embed"].title
assert "No DMs For You" in run(10, "off") and mc["web_users"].count_documents({}) == 0, "no stub rows"
mc["web_users"].insert_one({"_id": "10", "accepts": True})
assert run(10, "off") == "Update DMs Off" and mc["web_users"].find_one({"_id": "10"})["no_update_dms"] is True
assert F._update_recipients() == [] if False else "10" not in F._update_recipients()
assert run(10, "on") == "Update DMs On" and "no_update_dms" not in mc["web_users"].find_one({"_id": "10"}) and "10" in F._update_recipients()
i = Inter(11); asyncio.run(cb(cog, i, Choice("on"))); assert "signed in" in i.response.sent["embed"].description or "Sign in" in i.response.sent["embed"].description, i.response.sent["embed"].description
assert mc["web_users"].count_documents({}) == 1
assert "updatedms" in C.PUBLIC_COMMANDS
print("DMS COMMAND TESTS PASSED")

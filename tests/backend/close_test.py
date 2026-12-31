import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio, types
from datetime import datetime, timezone
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
import discord, mongomock
from cogs import features as F
db = mongomock.MongoClient().db
F.db_transcripts = db["t"]; F.db_transcript_files = db["f"]; F.WEBSITE_URL = "https://site.test"

class Av:
    url = "https://cdn.discordapp.com/a.png"
    def replace(s, **k): return s
class Who:
    def __init__(s, i, n): s.id=i; s.display_name=n; s.name=n; s.bot=False; s.display_avatar=Av(); s.color=discord.Color(0); s.mention=f"<@{i}>"
    def __str__(s): return s.display_name
class Msg:
    def __init__(s, who, text, n):
        s.id=n; s.author=who; s.content=text; s.created_at=datetime(2026,12,21,1,n,tzinfo=timezone.utc); s.embeds=[]; s.attachments=[]; s.type=types.SimpleNamespace(value=0)
        s.edited_at=None; s.reference=None; s.components=[]; s.reactions=[]; s.mentions=[]; s.system_content=""
opener, staff = Who(111111111111111111, "Sam"), Who(222222222222222222, "Edith")
class Guild:
    id = 7; name = "S"; icon = None
    def get_member(s, i): return None
    def get_role(s, i): return None
    def get_channel(s, i): return None
class Chan:
    id = 999000000000000001; name = "support-0003-sam"; topic = ""; guild = Guild(); deleted = False
    async def history(s, limit=None, oldest_first=True):
        for m in (Msg(opener, "hi", 1), Msg(staff, "hello", 2)): yield m
    async def delete(s, reason=None): s.deleted = True
class Log:
    def __init__(s, fail=False): s.sent = []; s.fail = fail
    async def send(s, **kw):
        if s.fail: raise discord.Forbidden(types.SimpleNamespace(status=403, reason="x"), "no")
        s.sent.append(kw)
class Bot:
    def __init__(s, log): s.log = log
    def get_channel(s, i): return s.log
    def get_user(s, i): return None
    async def fetch_user(s, i): raise RuntimeError("no dm")


def log_text(kw):
    if "embed" in kw: return "\n".join(f"**{f.name}**\n{f.value}" for f in kw["embed"].fields)
    parts = []
    for c in kw["view"].children:
        for t in getattr(c, "children", []):
            if hasattr(t, "content"): parts.append(t.content)
    return "\n".join(parts)

async def run(fail):
    ch = Chan(); ch.deleted = False
    F.save_ticket({"ticket_id": 3, "guild_id": 7, "channel_id": ch.id, "user_id": opener.id, "kind": "support", "subject": "x", "created_at": datetime.now(timezone.utc).timestamp() - 3700, "status": "open", "claimed_by": None})
    F.get_guild_config(7)["tickets"] = {"log_channel_id": 5}
    log = Log(fail); ok = await F.close_ticket(Bot(log), ch, staff, "Solved")
    return ok, ch, log
ok, ch, log = asyncio.run(run(False))
txt = log_text(log.sent[0]); print("closed:", ok, "| channel deleted:", ch.deleted)
assert ok and ch.deleted and "**Transcript**\n[Read it online](https://site.test/t/" in txt and "**Reason**\nSolved" in txt
assert db["t"].count_documents({}) == 1 and log.sent[0]["file"].filename == "transcript-0003.txt"
db["t"].delete_many({})
ok, ch, log = asyncio.run(run(True))
print("log channel failing -> closed:", ok, "| channel kept:", not ch.deleted, "| copies left:", db["t"].count_documents({}))
assert not ok and not ch.deleted and db["t"].count_documents({}) == 0
F.db_transcripts = None
ok, ch, log = asyncio.run(run(False))
txt = log_text(log.sent[0]); print("no database -> still closes:", ok, "| Transcript field:", "**Transcript**" in txt)
assert ok and "**Transcript**" not in txt
print("CLOSE FLOW OK")

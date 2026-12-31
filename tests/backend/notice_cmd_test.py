import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio, types
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
import mongomock, discord
from cogs import features as F, commands as C
F.db_settings = mongomock.MongoClient().db["settings"]
cls = [v for v in vars(C).values() if isinstance(v, type) and hasattr(v, "tos_notice_cmd")][0]; cog = cls.__new__(cls)
class Resp:
    def __init__(s): s.sent=[]
    async def send_message(s, **k): s.sent.append(k)
class Perms:
    def __init__(s, ok): s.view_channel = s.send_messages = s.embed_links = ok
class Chan(discord.TextChannel):
    def __init__(s, cid, ok=True): s._cid = cid; s._ok = ok
    id = property(lambda s: s._cid)
    mention = property(lambda s: f"<#{s._cid}>")
    guild = property(lambda s: types.SimpleNamespace(me=object()))
    def permissions_for(s, m): return Perms(s._ok)
def inter(uid, chan=None):
    return types.SimpleNamespace(user=types.SimpleNamespace(id=uid), channel=chan, response=Resp())
title = lambda i: i.response.sent[-1]["embed"].title
run = asyncio.run
assert F.get_tos_notice_channel() == "1585198367137341440"   # default before anything is chosen
i = inter(12345); run(cog.tos_notice_cmd.callback(cog, i, None, False)); assert title(i) == "Permission Denied" and F.get_tos_notice_channel() == "1585198367137341440"
here = Chan(111111111111111111)
i = inter(C.BOT_OWNER_ID, here); run(cog.tos_notice_cmd.callback(cog, i, None, False)); assert title(i) == "Notice Channel Set" and F.get_tos_notice_channel() == "111111111111111111"   # defaults to this channel
other = Chan(222222222222222222)
i = inter(C.BOT_OWNER_ID, here); run(cog.tos_notice_cmd.callback(cog, i, other, False)); assert F.get_tos_notice_channel() == "222222222222222222"
nope = Chan(333333333333333333, ok=False)
i = inter(C.BOT_OWNER_ID, here); run(cog.tos_notice_cmd.callback(cog, i, nope, False)); assert title(i) == "I Can't Post There" and F.get_tos_notice_channel() == "222222222222222222"
i = inter(C.BOT_OWNER_ID, here); run(cog.tos_notice_cmd.callback(cog, i, None, True)); assert title(i) == "Notices Off" and F.get_tos_notice_channel() == ""
print("tosnotice OK")

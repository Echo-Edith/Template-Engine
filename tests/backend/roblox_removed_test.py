import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio, pathlib
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "t"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
from cogs import features as F, commands as C
import keep_alive as K
for name in ("RobloxVerifyModal", "RobloxVerificationView", "RobloxUnsyncView", "VERIFY_PANEL_TEXT", "UNSYNC_PANEL_TEXT", "PENDING_VERIFICATION_CODES"):
    assert not hasattr(F, name), name
cmds = {c.name for c in C.CommandsCog.set_group.commands}; assert cmds == {"points", "code"}, cmds
assert hasattr(C.CommandsCog, "roblox_group") and hasattr(C.CommandsCog, "roblox_user_cmd"), "lookups stay"
class Ch:
    id = 5; name = "general"; guild = type("G", (), {"name": "S"})()
    def __init__(s): s.sent = []
    async def send(s, **k): s.sent.append(k)
ch = Ch()
async def fake(bot, p): return ch
F._job_text_channel = fake
async def go(kind):
    return await F.run_owner_job(object(), {"type": "panel", "by": "1219266886143967245", "params": {"kind": kind, "channel_id": "5"}})
for kind in ("verification", "unsync", "nope"):
    try: asyncio.run(go(kind)); raise SystemExit("should refuse " + kind)
    except ValueError as e: assert "Unknown panel type" in str(e), e
assert "Ticket panel" in asyncio.run(go("ticket")) and len(ch.sent) == 1
assert K.OWNER_JOB_SPECS["panel"] == {"kind", "channel_id"}
html = pathlib.Path("templates/index.html").read_text()
assert "Roblox Verification" not in html and "Roblox Un-Sync" not in html and "tdSaveAm()" in html and "ownPanel('ticket')" not in html
print("ROBLOX REMOVAL TESTS PASSED")

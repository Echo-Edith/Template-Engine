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
import partners as P
from cogs import features as F
from cogs import partner as C

db = mongomock.MongoClient().db
S = P.store_from(db); P.ensure_indexes(S); F.PARTNER_STORE = S
F.db_settings = db.settings; F.db_owner_jobs = db.owner_jobs
OWN, EMP, EMP2, ADM = "111111111111111111", "222222222222222222", "333333333333333333", "900000000000000001"
TARGET = "123456789012345678"; CHAN = int(F.NON_PREMIUM_DESIGN_CHANNEL_ID)
FORM = {"name": "Ada Lovelace", "studio": "Analytical Studio", "services": "We build community servers for game studios.", "usage": "Free builds for our client servers every week.", "discord_username": "ada"}
app = P.submit_application(S, OWN, FORM); _, ws = P.approve_application(S, app["_id"], ADM); WS = ws["_id"]
for uid, perms in ((EMP, {"free_build": True}), (EMP2, {"free_build": True, "approve_builds": True})):
    inv = P.invite_member(S, WS, OWN, uid, perms); P.respond_invite(S, uid, inv["_id"], True)
P.set_require_approval(S, WS, True, OWN)
BP = lambda uid: {"submitting_user_id": uid, "target_server_id": TARGET, "server_name": "Client Hub", "prompt": "p", "is_premium": False, "build_mode": "rebuild", "layout": {"categories": [], "roles": []}}
_n = [0]
def new_build(uid, **kw):
    b = P.create_build(S, uid, WS, {"target_server_id": TARGET, "blueprint": BP(uid), "server_name": "Client Hub", "prompt": "p", "categories": 2, "channels": 5, "roles": 1, **kw})
    _n[0] += 1; mid = 990000000000000000 + _n[0]
    P.attach_delivery(S, b["_id"], CHAN, mid); return b, mid

class Resp: status = 403; reason = "x"
class User:
    def __init__(s): s.dms = []
    async def send(s, embed=None, view=None, **k): s.dms.append(embed)
class Partial:
    def __init__(s, ch, mid): s.ch = ch; s.mid = mid
    async def reply(s, text, **k): s.ch.replies.append((s.mid, text))
class Chan:
    id = CHAN
    def __init__(s): s.replies = []
    def get_partial_message(s, mid): return Partial(s, mid)
class FakeGuild:
    id = int(TARGET); name = "Client Server"
calls = {"build": [], "pay_dm": [], "limit": [], "record": []}
class Stub:
    def __init__(s, bot): s.bot = bot
    async def process_design_submission(s, mid, ch, data): return await F.FeaturesCog.process_design_submission(s, mid, ch, data)
    async def execute_auto_build(s, guild, layout, mode, build_id, uid): calls["build"].append((build_id, uid))
    async def send_non_premium_verification_dm(s, *a, **k): calls["pay_dm"].append(a[0])
    async def send_limit_dm(s, *a, **k): calls["limit"].append(a)
    async def notify_missing_bot(s, *a, **k): pass
    async def notify_build_denied(s, *a, **k): pass
    async def send_backup_dm(s, *a, **k): pass
class Bot:
    def __init__(s): s.chan = Chan(); s.users = {}; s.stub = Stub(s)
    def get_guild(s, gid): return FakeGuild() if gid == int(TARGET) else None
    def get_channel(s, cid): return s.chan if cid == CHAN else None
    async def fetch_channel(s, cid): raise discord.NotFound(Resp(), "no")
    def get_cog(s, name): return s.stub if name == "FeaturesCog" else None
    def get_user(s, uid): return s.users.setdefault(str(uid), User())
    async def fetch_user(s, uid): return s.get_user(uid)
bot = Bot()
async def ok_build(*a, **k): return True, ""
F.can_build_in_guild = ok_build
F.check_build_limit = lambda uid: (True, 3, 0, 0)
F.record_build = lambda uid: calls["record"].append(uid)
F.is_free_mode = lambda: False
F.is_payment_exempt = lambda uid: False
def run(c): return asyncio.run(c)
def process(mid, payload):
    return run(F.FeaturesCog.process_design_submission(bot.stub, mid, bot.chan, json.dumps(payload).encode()))
def stage(mid): return F.LOCAL_BUILD_STATUS.get(str(mid), {}).get("stage")
def dms(uid): return [e.description or "" for e in bot.get_user(uid).dms]
def reset(): [v.clear() for v in calls.values()]; F.DESIGN_DONE.clear()

# 1. personal submission by an employee: no longer free, so the payment DM goes out (the old behaviour is gone)
reset(); process(1, BP(EMP)); assert calls["pay_dm"] == [EMP] and not calls["build"], calls

# 2. employee build while approval is required: held, nothing built, status says why
reset(); b, mid = new_build(EMP, client="Nova Gaming"); assert b["status"] == "awaiting_approval"
process(mid, dict(BP(EMP), workspace_id=WS, workspace_build_id=b["_id"]))
assert stage(mid) == "waiting_approval" and not calls["build"] and not calls["pay_dm"] and not calls["record"], (stage(mid), calls)
assert S.builds.find_one({"_id": b["_id"]})["status"] == "awaiting_approval"

# 3. the approver is told, the person who asked is not
res = run(C.run_partner_job(bot, {"type": "partner_build_notify", "params": {"build_id": b["_id"]}}))
assert "approvers were told" in res and any("Client Hub" in d for d in dms(OWN)) and not dms(EMP), (res, dms(OWN), dms(EMP))
assert any(f.name == "Client" and f.value == "Nova Gaming" for e in bot.get_user(OWN).dms for f in e.fields), "the approver sees the client"
S.builds.update_one({"_id": b["_id"]}, {"$set": {"status": "cancelled"}}); S.builds.update_one({"_id": b["_id"]}, {"$set": {"status": "awaiting_approval"}})

# 4. approval releases the build exactly once, free, with the saved design
P.decide_build(S, WS, b["_id"], EMP2, True, "go ahead")
res = run(C.run_partner_job(bot, {"type": "partner_build_decision", "params": {"build_id": b["_id"]}}))
assert "Approved" in res and calls["build"] == [(str(mid), EMP)] and not calls["pay_dm"], (res, calls)
assert calls["record"] == [EMP]                                          # the weekly count still applies
assert any("approved" in d and "go ahead" in d for d in dms(EMP)), dms(EMP)
assert bot.chan.replies and "Approved" in bot.chan.replies[-1][1]
assert S.builds.find_one({"_id": b["_id"]})["status"] == "building" and stage(mid) == "received"
F.set_build_status(str(mid), EMP, "done", "Server built")
x = S.builds.find_one({"_id": b["_id"]}); assert x["status"] == "done" and x["detail"] == "Server built", x
run(C.run_partner_job(bot, {"type": "partner_build_decision", "params": {"build_id": b["_id"]}})); assert len(calls["build"]) == 1   # a repeat never builds twice

# 5. declined: never built, the person is told and the status fails
reset(); b2, mid2 = new_build(EMP); process(mid2, dict(BP(EMP), workspace_id=WS, workspace_build_id=b2["_id"]))
P.decide_build(S, WS, b2["_id"], OWN, False, "wrong server")
res = run(C.run_partner_job(bot, {"type": "partner_build_decision", "params": {"build_id": b2["_id"]}}))
assert "Declined" in res and not calls["build"] and stage(mid2) == "failed" and any("declined" in d and "wrong server" in d for d in dms(EMP)), (res, calls, stage(mid2))

# 6. a decision job for a build nobody answered does nothing
b3, mid3 = new_build(EMP); assert "not answered" in run(C.run_partner_job(bot, {"type": "partner_build_decision", "params": {"build_id": b3["_id"]}}))
assert "no longer exists" in run(C.run_partner_job(bot, {"type": "partner_build_decision", "params": {"build_id": "nope"}}))
P.cancel_build(S, WS, b3["_id"], EMP); assert "no longer waiting" in run(C.run_partner_job(bot, {"type": "partner_build_notify", "params": {"build_id": b3["_id"]}}))

# 7. the workspace is suspended after approval but before the build starts: it is refused
reset(); b4, mid4 = new_build(EMP); P.decide_build(S, WS, b4["_id"], OWN, True)
P.set_status(S, WS, "suspended", ADM)
run(C.run_partner_job(bot, {"type": "partner_build_decision", "params": {"build_id": b4["_id"]}}))
assert not calls["build"] and stage(mid4) == "failed" and S.builds.find_one({"_id": b4["_id"]})["status"] == "rejected", (calls, stage(mid4))
P.set_status(S, WS, "active", ADM)

# 8. the owner builds without waiting, and it is free
reset(); b5, mid5 = new_build(OWN); assert b5["status"] == "queued"
process(mid5, dict(BP(OWN), workspace_id=WS, workspace_build_id=b5["_id"]))
assert calls["build"] == [(str(mid5), OWN)] and not calls["pay_dm"], calls

# 9. forged payloads are refused: somebody else's build id, a different target server, a made-up id, the same message twice
reset(); b6, mid6 = new_build(OWN)
process(mid6, dict(BP(EMP), workspace_id=WS, workspace_build_id=b6["_id"]))                      # EMP tries to use OWN's build
assert not calls["build"] and stage(mid6) == "failed" and S.builds.find_one({"_id": b6["_id"]})["status"] == "queued"
reset(); process(mid6 + 100, dict(BP(OWN), target_server_id="999999999999999999", workspace_build_id=b6["_id"]))
assert not calls["build"] and S.builds.find_one({"_id": b6["_id"]})["status"] == "queued"
reset(); process(mid6 + 101, dict(BP(OWN), workspace_build_id="doesnotexist"))
assert not calls["build"] and stage(mid6 + 101) == "failed"
reset(); process(mid6, dict(BP(OWN), workspace_build_id=b6["_id"])); process(mid6, dict(BP(OWN), workspace_build_id=b6["_id"]))
assert len(calls["build"]) == 1, calls                                                             # DESIGN_DONE stops the second read

# 10. database gone: refused with a clear message, no crash and nothing built
reset(); F.PARTNER_STORE = None; b7, mid7 = (None, 990000000000009999)
process(mid7, dict(BP(OWN), workspace_build_id="whatever"))
assert not calls["build"] and "not available" in F.LOCAL_BUILD_STATUS[str(mid7)]["detail"], F.LOCAL_BUILD_STATUS.get(str(mid7)); F.PARTNER_STORE = S

# 11. a workspace owner's build with approval off is queued and runs without any approver
P.set_require_approval(S, WS, False, OWN); reset(); b8, mid8 = new_build(EMP); assert b8["status"] == "queued"
process(mid8, dict(BP(EMP), workspace_id=WS, workspace_build_id=b8["_id"])); assert calls["build"] == [(str(mid8), EMP)] and not calls["pay_dm"]
print("PARTNER BUILD BOT TESTS PASSED")

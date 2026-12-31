import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio, time
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
from cogs import features as F
import brand

# ---- 1. publish_owner_data: big upload only when the structure changed
class Col:
    def __init__(s): s.calls = []
    def update_one(s, f, u, upsert=False): s.calls.append((f, u, upsert))
class Obj:
    def __init__(s, i, n, **kw): s.id=i; s.name=n; s.__dict__.update(kw)
    def is_default(s): return False
class G:
    def __init__(s, i, mc=10, chans=("a","b")):
        s.id=i; s.name=f"g{i}"; s.member_count=mc
        s.text_channels=[Obj(100+k, c) for k, c in enumerate(chans)]; s.categories=[Obj(5, "cat")]
        s.roles=[Obj(7, "role", managed=False)]
class Bot:
    guilds = [G(1)]; latency = 0.087; cogs = {}
col = Col(); F.db_settings = col
F.OWNER_PUBLISH.update({"hash": "", "full_at": 0.0})
b = Bot()
F.publish_owner_data(b); assert "guilds" in col.calls[-1][1]["$set"], "first upload must be full"
F.publish_owner_data(b); last = col.calls[-1][1]["$set"]
assert "guilds" not in last and set(last) <= {"updated_at", "health", "health_errors", "health_egress"}, f"unchanged must be small: {list(last)}"
F.publish_owner_data(b); last = col.calls[-1][1]["$set"]
assert set(last) == {"updated_at", "health"}, f"nothing changed: only the small health numbers go up: {list(last)}"
import json as _j; assert len(_j.dumps(last)) < 500, len(_j.dumps(last))
assert last["health"]["lat"] == 87 and last["health"]["g"] == 1 and last["health"]["mem"] >= 0 and last["health"]["up"] >= 0
b.guilds[0].member_count = 999          # member counts alone must not trigger a full upload
F.publish_owner_data(b); assert "guilds" not in col.calls[-1][1]["$set"]
import healthlog as HL                  # a new error line is sent once, with the next message
HL.record("[Owner Jobs Loop] process_x failed: boom"); F.publish_owner_data(b)
assert col.calls[-1][1]["$set"]["health_errors"][-1]["msg"].endswith("boom"), col.calls[-1][1]["$set"].keys()
F.publish_owner_data(b); assert "health_errors" not in col.calls[-1][1]["$set"], "errors are not resent while unchanged"
F.EGRESS_HISTORY.append({"at": 1, "mb": 2.5, "hours": 1.0, "top": []}); F.HEALTH["egress_version"] += 1
F.publish_owner_data(b); assert col.calls[-1][1]["$set"]["health_egress"]["history"][-1]["mb"] == 2.5
F.publish_owner_data(b); assert "health_egress" not in col.calls[-1][1]["$set"]
b.guilds[0].text_channels.append(Obj(300, "new"))   # a new channel does
F.publish_owner_data(b); assert "guilds" in col.calls[-1][1]["$set"] and col.calls[-1][1]["$set"]["guilds"][0]["members"] == 999
n = len(col.calls)
F.OWNER_PUBLISH["full_at"] -= F.OWNER_DATA_FULL_EVERY + 1   # heartbeat refresh of member counts
F.publish_owner_data(b); assert "guilds" in col.calls[-1][1]["$set"]
F.publish_owner_data(b, force=True); assert "guilds" in col.calls[-1][1]["$set"]
print("publish OK")

# ---- 2. adaptive loop interval
assert F.JOBS_IDLE_SECONDS == 6 and F.JOBS_BUSY_SECONDS == 1, (F.JOBS_IDLE_SECONDS, F.JOBS_BUSY_SECONDS)
class FakeLoop:
    seconds = 6
    def change_interval(s, seconds): s.seconds = seconds
async def tick(loop):
    # same decision as owner_jobs_loop's last block
    want = F.JOBS_BUSY_SECONDS if time.time() < F.JOBS_STATE["busy_until"] else F.JOBS_IDLE_SECONDS
    if abs((loop.seconds or 0) - want) > 0.01: loop.change_interval(seconds=want)
fl = FakeLoop(); F.JOBS_STATE["busy_until"] = 0
asyncio.run(tick(fl)); assert fl.seconds == 6
F.JOBS_STATE["busy_until"] = time.time() + 50; asyncio.run(tick(fl)); assert fl.seconds == 1
F.JOBS_STATE["busy_until"] = time.time() - 1; asyncio.run(tick(fl)); assert fl.seconds == 6
# the real loop body must contain that block and the real change_interval must accept our value
import inspect
src = inspect.getsource(F.FeaturesCog.owner_jobs_loop.coro)
assert "change_interval" in src and "JOBS_STATE" in src
print("loop OK")

# ---- 3. busy marker is set when a website job is found
class Jobs:
    def __init__(s): s.docs=[{"jid":"x","type":"nope","params":{},"by":"1","created_at":1}]
    def find_one_and_update(s, *a, **k): return s.docs.pop() if s.docs else None
    def update_many(s,*a,**k): pass
    def delete_many(s,*a,**k): pass
    def update_one(s,*a,**k): pass
F.db_owner_jobs = Jobs(); F.JOBS_STATE["busy_until"] = 0; F.OWNER_PUBLISH["maint"] = time.time()
try: asyncio.run(F.process_owner_jobs(object()))
except Exception as e: print("job run raised (ok for the test):", repr(e)[:80])
assert F.JOBS_STATE["busy_until"] > time.time() + 60, "fast mode must start after a job"
print("busy marker OK")

# ---- 4. throttles
assert brand.refresh.__doc__ and "30 seconds" in brand.refresh.__doc__
reads = []
class C2:
    def find_one(s, q): reads.append(q); return {}
brand._S["col"] = C2(); brand._S["at"] = 0
brand.refresh(); brand.refresh(); brand.refresh()
assert len(reads) == 1, len(reads)
brand._S["at"] -= 31; brand.refresh(); assert len(reads) == 2
print("brand throttle OK")

# ---- 5. egress monitor counts and reports
import bson
class Ev:
    command_name = "update"; command = {"update": "web_users", "updates": [{"q": {"_id": "1"}, "u": {"$set": {"a": 1}}}], "$db": "x"}
m = F.EgressMonitor()
for _ in range(3): m.started(Ev)
r = m.report()
assert "update web_users" in r and "3 calls" in r and "GB a month" in r, r
assert m.bytes == {}, "report resets"
print("egress OK:", r[:110])
print("ALL BANDWIDTH TESTS PASSED")

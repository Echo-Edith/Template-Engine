import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, io, time, asyncio
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import healthlog as HL

# ---- 1. the error recorder
HL.ERRORS.clear(); HL.STATE["version"] = 0
for line in ["hello world", "[Egress] 1 MB sent", "[Owner Jobs Loop] process_x failed: boom", "[Owner Jobs Loop] process_x failed: boom", "[Transcript Read Error] timeout",
             "  [Odd]   spaced   Error  here ", "ValueError: bad", "just a normal log line with error in it", "[Brand] changed to Foo"]:
    HL.record(line)
msgs = [e["msg"] for e in HL.ERRORS]
assert msgs == ["[Owner Jobs Loop] process_x failed: boom", "[Transcript Read Error] timeout", "[Odd] spaced Error here", "ValueError: bad"], msgs
assert HL.ERRORS[0]["n"] == 2, "the same line twice in a row is counted, not repeated"
for i in range(40): HL.record(f"[Loop] step {i} failed")
assert len(HL.ERRORS) == 15 and HL.STATE["version"] > 0
buf = io.StringIO(); tee = HL._Tee(buf)
print("[Tee Error] seen", file=tee); tee.write("partial "); tee.write("[Tee Failed] split across writes\n"); tee.flush()
assert buf.getvalue() == "[Tee Error] seen\npartial [Tee Failed] split across writes\n", "output must pass through unchanged"
# note: a line that starts mid-way ("partial [Tee ...") is not an error line start, that is fine
assert any(e["msg"] == "[Tee Error] seen" for e in HL.ERRORS) and tee.isatty() is False
print("recorder OK")

# ---- 2. restore the earlier hours after a restart, and the real health numbers
from cogs import features as F
class Col:
    def __init__(s, doc): s.calls = []; s.doc = doc
    def find_one(s, *a, **k): return s.doc
    def update_one(s, f, u, upsert=False): s.calls.append(u["$set"])
F.db_settings = Col({"health_egress": {"history": [{"at": 10, "mb": 1.0, "hours": 1.0, "top": []}, {"bad": 1}, {"at": 20, "mb": 2.0, "hours": 1.0, "top": []}]}})
class G:
    id = 1; name = "g"; member_count = 3; text_channels = []; categories = []; roles = []
class Bot: guilds = [G()]; latency = float("nan"); cogs = {}
F.EGRESS_HISTORY.clear(); F.HEALTH.update(restored=False, egress_version=0, sent_egress=-1); F.OWNER_PUBLISH.update(hash="", full_at=0.0)
F.publish_owner_data(Bot())
assert [e["mb"] for e in F.EGRESS_HISTORY] == [1.0, 2.0], list(F.EGRESS_HISTORY)
assert F.db_settings.calls[-1]["health"]["lat"] is None, "a not-yet-connected bot must not send NaN"
h = F._health_small(Bot()); assert h["py"] and h["dpy"] and isinstance(h["mem"], float) and h["down"] == []
print("restore OK")

# ---- 3. a stopped loop is reported
from discord.ext import commands, tasks
class C(commands.Cog):
    @tasks.loop(seconds=5)
    async def alive(self): pass
    @tasks.loop(seconds=5)
    async def stopped(self): pass
async def run():
    c = C(); c.alive.start(); await asyncio.sleep(0.05)
    class B2(Bot): cogs = {"C": c}
    d = F._health_small(B2()); c.alive.cancel(); return d
d = asyncio.run(run()); assert d["down"] == ["stopped"], d["down"]
print("loop report OK")

# ---- 4. the owner endpoint
import mongomock
import keep_alive as K
mc = mongomock.MongoClient().db
K.db_settings = mc["settings"]; K.db_owner_jobs = mc["jobs"]
app = K.app; app.testing = True; K.sec_trip = lambda *a, **k: None; K.sec_raise = lambda *a, **k: None
OWN = next(iter(K.OWNER_IDS)); co = app.test_client()
with co.session_transaction() as s: s["user"] = {"id": OWN, "username": "o"}
r = co.get("/api/owner/health").get_json(); assert r["success"] and not r["online"] and r["age"] is None and r["warnings"] and "has not reported" in r["warnings"][0]["text"]
now = time.time()
hist = [{"at": int(now - 3600 * (5 - i)), "mb": 2.0, "hours": 1.0, "top": []} for i in range(5)]
mc["settings"].insert_one({"_id": "owner_guilds", "guilds": [{"id": "1"}] * 3, "updated_at": now - 10,
    "health": {"up": 5000, "lat": 90, "mem": 150.0, "g": 3, "ji": 6, "down": [], "commit": "abc1234", "dpy": "2.6", "py": "3.12", "eg_mb": 1.0, "eg_h": 0.5},
    "health_errors": [{"at": int(now - 30), "msg": "[X Error] y", "n": 3}], "health_egress": {"history": hist, "top": [["update a", 12, 3]]}})
r = co.get("/api/owner/health").get_json()
assert r["online"] and r["age"] <= 12 and r["health"]["g"] == 3 and "guilds" not in r, r.keys()
assert abs(r["egress"]["month_gb"] - round((10 + 1.0) / 5.5 * 720 / 1024, 2)) < 0.01, r["egress"]["month_gb"]   # (5 h x 2 MB + this half hour) / 5.5 h
assert [w["level"] for w in r["warnings"]] == ["warn"] and "3 errors in the last hour" in r["warnings"][0]["text"], r["warnings"]
# queue and the warnings
mc["jobs"].insert_many([{"jid": str(i), "status": "pending", "created_at": now - 400} for i in range(12)] + [{"jid": "r", "status": "running", "created_at": now - 5},
                       {"jid": "f", "status": "error", "finished_at": now - 60, "created_at": now - 90}])
r = co.get("/api/owner/health").get_json(); q = r["queue"]
assert (q["waiting"], q["running"], q["failed_recent"]) == (12, 1, 1) and q["oldest_wait"] >= 399, q
assert any("Website jobs are waiting" in w["text"] for w in r["warnings"])
mc["settings"].update_one({"_id": "owner_guilds"}, {"$set": {"health.down": ["scheduler_loop"], "health.mem": 490.0, "health.lat": 2500, "health_egress.history": [{"at": 1, "mb": 10.0, "hours": 1.0, "top": []}] * 24}})
r = co.get("/api/owner/health").get_json(); texts = " | ".join(w["text"] for w in r["warnings"])
assert "scheduler_loop" in texts and "490 MB" in texts and "2500 ms" in texts and "GB a month" in texts and r["egress"]["month_gb"] > 5, texts
assert all(w["level"] in ("warn", "bad") for w in r["warnings"]) and r["warnings"][0]["level"] == "bad"
mc["settings"].update_one({"_id": "owner_guilds"}, {"$set": {"updated_at": now - 700}})
r = co.get("/api/owner/health").get_json(); assert not r["online"] and len(r["warnings"]) == 1 and "11 minutes" in r["warnings"][0]["text"], r["warnings"]
# only the owner
for c in (app.test_client(), ):
    assert c.get("/api/owner/health").status_code in (401, 403, 404, 429)
cu = app.test_client()
with cu.session_transaction() as s: s["user"] = {"id": "1234567890123456", "username": "x"}
assert cu.get("/api/owner/health").status_code in (401, 403, 404, 429)
print("HEALTH TESTS PASSED")

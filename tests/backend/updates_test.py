import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio, time, copy
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock, discord
from cogs import features as F
import keep_alive as K
mc = mongomock.MongoClient().db
F.db_updates = mc["site_updates"]; K.db_updates = mc["site_updates"]
F.db_web_users = mc["web_users"]; K.db_web_users = mc["web_users"]; K.db_owner_jobs = mc["owner_jobs"]
F.UPDATE_DM_GAP = 0
F.list_web_bans = lambda: {"4"}; K.is_blocked_user = lambda uid: uid in ("4", "5")
F.is_user_blacklisted = lambda uid: uid == "5"

# ---- validation
for bad in ({}, {"title": "x"}, {"body": "x"}, {"title": "   ", "body": "x"}):
    try: F.clean_update(bad); raise SystemExit(f"should reject {bad}")
    except ValueError: pass
u = F.clean_update({"title": "  A   long   title  " + "x" * 200, "header": "h" * 400, "body": "b" * 5000, "note": "n" * 900})
assert len(u["title"]) == 100 and len(u["header"]) == 150 and len(u["body"]) == 1400 and len(u["note"]) == 250 and u["title"].startswith("A long title")
print("validation OK")

# ---- DM text: title, header, body, small note
doc = {"title": "Tickets 2.0", "header": "Faster support", "body": "- one\n- two", "note": "Restart your app"}
t = F.update_dm_text(doc)
lines = t.split("\n")
assert lines[0] == "# Tickets 2.0" and lines[1] == "## Faster support" and "- one" in lines and "-# Restart your app" in lines and lines[-1].startswith("-# You get this"), lines
assert "## " not in F.update_dm_text(dict(doc, header="")) and "-# Restart" not in F.update_dm_text(dict(doc, note=""))
assert len(F.update_dm_text(dict(doc, body="x" * 1400, note="n" * 250))) <= 2000
print("dm text OK")

# ---- recipients: website users only, minus banned, blacklisted and opted out
for uid, extra in (("1", {}), ("2", {}), ("3", {"no_update_dms": True}), ("4", {}), ("5", {}), ("abc", {}), ("6", {"no_update_dms": False})):
    mc["web_users"].insert_one(dict(_id=uid, **extra))
assert sorted(F._update_recipients()) == ["1", "2", "6"], F._update_recipients()
print("recipients OK")

# ---- publishing
sent = []
class FakeUser:
    def __init__(s, i): s.id = i
    async def send(s, text, **kw):
        if s.id == 2: raise discord.Forbidden(type("R", (), {"status": 403, "reason": "x"})(), "closed")
        sent.append((s.id, text, kw.get("view") is not None))
class Bot:
    def is_closed(s): return False
    def get_user(s, i): return FakeUser(i)
    async def fetch_user(s, i): return FakeUser(i)
async def run():
    r = await F.publish_update(Bot(), {"title": "T1", "header": "H", "body": "B", "note": "N", "dm": False}, "1")
    assert "Nobody was sent a DM" in r and mc["site_updates"].count_documents({}) == 1 and not sent
    d = mc["site_updates"].find_one(); assert d["title"] == "T1" and d["dm"]["state"] == "off" and d["id"] == d["_id"] and len(d["id"]) == 12
    r = await F.publish_update(Bot(), {"title": "T2", "header": "H", "body": "B", "note": "N", "dm": True}, "1")
    assert "3 people" in r, r
    for _ in range(100):
        await asyncio.sleep(0.02)
        if not F.UPDATE_DM["running"] and sent: break
    await asyncio.sleep(0.05)
    d = mc["site_updates"].find_one({"title": "T2"})
    assert d["dm"] == {"state": "done", "total": 3, "sent": 2, "failed": 1, "at": d["dm"]["at"]}, d["dm"]
    assert sorted(x[0] for x in sent) == [1, 6] and all(x[2] for x in sent) and sent[0][1].startswith("# T2")
    # second broadcast while one is running is refused
    F.UPDATE_DM["running"] = True
    try: await F.publish_update(Bot(), {"title": "T3", "body": "B", "dm": True}, "1"); raise SystemExit("should refuse")
    except ValueError as e: assert "still being sent" in str(e)
    r = await F.publish_update(Bot(), {"title": "T3", "body": "B", "dm": False}, "1"); assert "website" in r   # website-only publish still allowed
    F.UPDATE_DM["running"] = False
    # keep only the newest 20
    for i in range(25):
        await F.publish_update(Bot(), {"title": f"u{i}", "body": "b"}, "1"); await asyncio.sleep(0.002)
    assert mc["site_updates"].count_documents({}) == 20
    assert mc["site_updates"].find_one({"title": "u24"}) and not mc["site_updates"].find_one({"title": "T1"})
asyncio.run(run())
print("publish OK")

# ---- owner jobs: publish, delete, and the website only passes the allowed settings
async def jobs():
    r = await F.run_owner_job(Bot(), {"type": "update_publish", "by": "1219266886143967245", "params": {"title": "J", "body": "b", "dm": False}})
    d = mc["site_updates"].find_one({"title": "J"}); assert d
    r = await F.run_owner_job(Bot(), {"type": "update_delete", "by": "1219266886143967245", "params": {"id": d["_id"]}}); assert "Removed" in r
    try: await F.run_owner_job(Bot(), {"type": "update_delete", "by": "1219266886143967245", "params": {"id": d["_id"]}}); raise SystemExit("twice")
    except ValueError: pass
    try: await F.run_owner_job(Bot(), {"type": "update_publish", "by": "999", "params": {"title": "x", "body": "y"}}); raise SystemExit("non-owner")
    except ValueError: pass
asyncio.run(jobs())
assert K.OWNER_JOB_SPECS["update_publish"] == {"title", "header", "body", "note", "dm"} and K.OWNER_JOB_SPECS["update_delete"] == {"id"}
print("jobs OK")

# ---- interrupted broadcast is marked at startup
mc["site_updates"].update_one({"title": "u24"}, {"$set": {"dm.state": "sending"}})
cog = F.FeaturesCog.__new__(F.FeaturesCog); asyncio.run(cog._updates_dm_cleanup())
assert mc["site_updates"].find_one({"title": "u24"})["dm"]["state"] == "interrupted"
print("cleanup OK")

# ---- website endpoints
K.app.config["TESTING"] = True
mc["site_updates"].delete_many({})
mc["site_updates"].insert_many([
    {"_id": "a", "id": "a", "at": 100.0, "edited": 0, "title": "Old", "header": "", "body": "b1", "note": "", "dm": {"state": "done", "total": 5, "sent": 4, "failed": 1}, "by": "1"},
    {"_id": "b", "id": "b", "at": 200.0, "edited": 0, "title": "New", "header": "Head", "body": "- x", "note": "small", "dm": {"state": "off"}, "by": "1"}])
K._UPDATES_CACHE.update(at=0.0, items=[])
c = K.app.test_client()
j = c.get("/api/updates").get_json()
assert [x["id"] for x in j["updates"]] == ["b", "a"] and j["updates"][0] == {"id": "b", "at": 200.0, "edited": 0.0, "title": "New", "header": "Head", "body": "- x", "note": "small"}, j
assert "dm" not in j["updates"][0] and "by" not in j["updates"][0]
assert c.get("/api/owner/updates").status_code == 404, "owner only"
with c.session_transaction() as s: s["user"] = {"id": "1219266886143967245", "username": "o"}
r = c.get("/api/owner/updates"); assert r.status_code == 200, r.status_code
j = r.get_json(); assert j["recipients"] == 3 and j["updates"][0]["title"] == "New" and j["updates"][1]["dm"] == {"state": "done", "total": 5, "sent": 4, "failed": 1}, j
r = c.post("/api/owner/job", json={"type": "update_publish", "params": {"title": "W", "body": "B", "dm": True, "evil": "x", "by": "7"}}); assert r.status_code == 200, r.get_json()
qj = mc["owner_jobs"].find_one(); assert qj and qj["type"] == "update_publish" and qj["params"] == {"title": "W", "body": "B", "dm": True}, qj
print("endpoints OK")
print("ALL UPDATES TESTS PASSED")

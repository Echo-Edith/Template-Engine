import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, time
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock
import keep_alive as K
mc = mongomock.MongoClient().db
K.db_settings = mc["settings"]; K.db_owner_jobs = mc["jobs"]
app = K.app; app.testing = True; cl = app.test_client()
for u in ("/api/owner/antiraid",): assert cl.get(u).status_code in (401, 403, 404, 429), "owner only"
assert cl.post("/api/owner/job", json={"type": "antiraid_lock"}).status_code in (401, 403, 404, 429)
owner_id = next(iter(K.OWNER_IDS)) if getattr(K, "OWNER_IDS", None) else "1"
with cl.session_transaction() as ses: ses["user"] = {"id": str(owner_id), "username": "o"}
r = cl.get("/api/owner/antiraid"); assert r.status_code == 200, r.status_code
j = r.get_json(); assert j["success"] and j["seen"] is False and j["guild_id"] == "1284513257574629458"
assert j["config"]["enabled"] is False and j["config"]["join_count"] == 5 and j["config"]["alert_channel_id"] == "" and j["state"]["locked"] is False and j["channels"] == []
K.db_settings.insert_one({"_id": "antiraid", "config": {"enabled": True, "join_count": 7, "alert_channel_id": 1284513257574629999, "skip_channel_ids": [1284513257574629111, "x"], "join_window": 99999},
                          "state": {"locked": True, "since": 123.0, "unlock_at": 456.0, "reason": "R" * 900, "by": "automatic", "partial": "p", "saved_perms": 5, "saved_overwrites": [1]},
                          "lists": {"channels": [{"id": "1", "name": "chat", "category": "Text"}] * 300, "roles": [{"id": "2", "name": "Staff"}]}, "updated": 99})
j = cl.get("/api/owner/antiraid").get_json()
assert j["seen"] and j["config"]["enabled"] and j["config"]["join_count"] == 7 and j["config"]["join_window"] == 300, j["config"]
assert j["config"]["alert_channel_id"] == "1284513257574629999" and j["config"]["skip_channel_ids"] == ["1284513257574629111"]
assert j["state"]["locked"] and len(j["state"]["reason"]) == 300 and "saved_perms" not in j["state"], "internal numbers stay private"
assert len(j["channels"]) == 250 and j["roles"][0]["name"] == "Staff"
# jobs: only the allowed fields get through
r = cl.post("/api/owner/job", json={"type": "antiraid_config", "params": {"enabled": True, "join_count": 9, "skip": "1,2", "alert_channel_id": "123", "evil": "x", "alert_role_id": ["no"]}}); assert r.status_code == 200, r.get_data()
job = K.db_owner_jobs.find_one({"jid": r.get_json()["id"]}); assert job["type"] == "antiraid_config" and job["params"] == {"enabled": True, "join_count": 9, "skip": "1,2", "alert_channel_id": "123"}, job["params"]
for t in ("antiraid_lock", "antiraid_unlock", "antiraid_refresh"):
    assert cl.post("/api/owner/job", json={"type": t, "params": {"x": 1}}).status_code == 200
    assert K.db_owner_jobs.find_one({"type": t})["params"] == {}
assert cl.post("/api/owner/job", json={"type": "antiraid_nuke"}).status_code == 400
print("ANTIRAID WEB TESTS PASSED")

import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL", "OWNER_IDS"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock, keep_alive as K
db = mongomock.MongoClient().db
K.db_settings, K.db_premium, K.db_owner_jobs, K.db_web_users = db.settings, db.premium, db.jobs, db.web
K.OWNER_IDS.add("900"); K.wake.poke = lambda *a, **k: False
WRONG = []; K.sec_wrong_access = lambda: WRONG.append(1)    # the real one blocks people who keep trying (that is the point); count the calls instead
db.premium.insert_one({"discord_id": "200", "staff": True}); db.web.insert_one({"_id": "200", "name": "Sam Staff"})
GID, GID2 = "111111111111111111", "999999999999999999"
db.settings.insert_one({"_id": "owner_guilds", "guilds": [
    {"id": GID, "name": "TE Community", "channels": [{"id": "100000000000000001", "name": "general"}], "members": 5},
    {"id": GID2, "name": "Other", "channels": [{"id": "100000000000000002", "name": "x"}], "members": 9}]})
db.settings.insert_one({"_id": "staff_panel", "guilds": [GID]})

def client(uid=None):
    c = K.app.test_client()
    if uid:
        with c.session_transaction() as s: s["user"] = {"id": uid, "username": "u", "avatar": "a"}
    K._TIER_CACHE.clear(); K._STAFF_CFG["at"] = 0.0; K._MAINT["at"] = 0.0
    return c
def post(c, url, body): return c.post(url, json=body)

# ---- 1. only staff and the owner reach the Staff panel API (others get 404, like the Owner Panel)
for url in ("/api/staff/overview", "/api/staff/job/abc"):
    assert client().get(url).status_code == 404 and client("555").get(url).status_code == 404, url
assert post(client("555"), "/api/staff/job", {"type": "staff_cases"}).status_code == 404
assert post(client("555"), "/api/staff/lockdown", {"on": True}).status_code == 404
assert client("200").get("/api/staff/overview").status_code == 200 and client("900").get("/api/staff/overview").status_code == 200
assert len(WRONG) == 6, "every denied try is counted by the security system"
print("access ok")

# ---- 2. overview: only the servers the owner switched on, with their channels; no secrets
o = client("200").get("/api/staff/overview").get_json()
assert [g["id"] for g in o["guilds"]] == [GID] and o["guilds"][0]["channels"][0]["name"] == "general" and o["guilds"][0]["name"] == "TE Community"
assert o["lockdown"] == {"on": False, "message": "", "by": "", "at": None, "auto": False}, o["lockdown"]
db.settings.update_one({"_id": "staff_panel"}, {"$set": {"guilds": [GID, "777777777777777777"]}}); K._STAFF_CFG["at"] = 0.0
o = client("200").get("/api/staff/overview").get_json(); assert [g["id"] for g in o["guilds"]] == [GID, "777777777777777777"] and o["guilds"][1].get("offline")
db.settings.update_one({"_id": "staff_panel"}, {"$set": {"guilds": [GID]}}); K._STAFF_CFG["at"] = 0.0
print("overview ok")

# ---- 3. queueing jobs
c = client("200")
good = {"guild_id": GID, "user_id": "777777777777777777", "action": "warn", "reason": "spam", "evil": "x", "duration": "", "message": "hi"}
r = post(c, "/api/staff/job", {"type": "staff_mod", "params": good}).get_json(); assert r["success"], r
j = db.jobs.find_one({"jid": r["id"]}); assert j["by"] == "200" and j["status"] == "pending" and j["type"] == "staff_mod" and "evil" not in j["params"], j
bads = [({"type": "owner_panel", "params": good}, 400),                                           # not a staff job
        ({"type": "staff_mod", "params": dict(good, guild_id=GID2)}, 403),                         # server not switched on
        ({"type": "staff_mod", "params": dict(good, guild_id="")}, 403),
        ({"type": "staff_mod", "params": dict(good, user_id="12")}, 400),
        ({"type": "staff_mod", "params": dict(good, user_id="7" * 25)}, 400),
        ({"type": "staff_mod", "params": dict(good, user_id="abc")}, 400),
        ({"type": "staff_mod", "params": dict(good, action="nuke")}, 400),
        ({"type": "staff_channel", "params": {"guild_id": GID, "channel_id": "5", "action": "lock"}}, 400),
        ({"type": "staff_channel", "params": {"guild_id": GID, "channel_id": "100000000000000001", "action": "delete"}}, 400),
        ({"type": "staff_case_remove", "params": {"guild_id": GID, "case_id": "x"}}, 400),
        ({"type": "staff_cases", "params": {"guild_id": GID}}, 400)]
for body, code in bads:
    r = post(c, "/api/staff/job", body); assert r.status_code == code and not r.get_json()["success"], (body, r.status_code)
assert post(c, "/api/staff/job", {"type": "staff_mod", "params": dict(good, reason="x" * 700)}).get_json()["success"], "an over-long text is simply dropped, the bot trims the rest"
assert db.jobs.find_one({"params.reason": "x" * 700}) is None
assert c.post("/api/staff/job", data="no json", content_type="text/plain").status_code == 400
assert post(c, "/api/staff/job", {"type": "staff_cases", "params": {"guild_id": GID, "user_id": "777777777777777777"}}).get_json()["success"]
assert post(c, "/api/staff/job", {"type": "staff_channel", "params": {"guild_id": GID, "channel_id": "100000000000000001", "action": "slowmode", "duration": "5s"}}).get_json()["success"]
print("queue ok")

# ---- 4. results: only your own job (or the owner's view); only staff jobs
jid = db.jobs.find_one({"type": "staff_cases"})["jid"]; db.jobs.update_one({"jid": jid}, {"$set": {"status": "done", "result": "{}"}})
assert client("200").get(f"/api/staff/job/{jid}").get_json()["status"] == "done"
db.premium.insert_one({"discord_id": "201", "staff": True})
assert client("201").get(f"/api/staff/job/{jid}").status_code == 404, "another staff member's job"
assert client("900").get(f"/api/staff/job/{jid}").status_code == 200, "the owner can see it"
db.jobs.insert_one({"jid": "ownerjob", "type": "maintenance", "by": "900", "status": "done", "result": "secret"})
assert client("200").get("/api/staff/job/ownerjob").status_code == 404 and client("900").get("/api/staff/job/ownerjob").status_code == 404
print("results ok")

# ---- 5. rate limit
c = client("201"); n = 0
for i in range(40):
    if post(c, "/api/staff/job", {"type": "staff_cases", "params": {"guild_id": GID, "user_id": "777777777777777777"}}).status_code == 429: break
    n += 1
assert 25 <= n <= 31, n
print("rate limit ok")

# ---- 6. lockdown: staff lock and unlock; visitors are locked out, staff and the owner stay in; the website lock page for everyone else
c = client("200")
r = post(c, "/api/staff/lockdown", {"on": True, "message": "Back in 10 minutes. " + "x" * 400}).get_json(); assert r["success"] and r["on"]
doc = db.settings.find_one({"_id": "maintenance"}); assert doc["on"] is True and doc["by"] == "200" and len(doc["message"]) == 300 and doc["at"]
K._MAINT["at"] = 0.0
assert client().get("/").status_code == 503 and client("555").get("/").status_code == 503, "visitors are locked out"
page = client("555").get("/").get_data(as_text=True); assert "Back in 10 minutes." in page
assert client("555").get("/api/points").status_code == 503
assert client("200").get("/").status_code == 200 and client("900").get("/").status_code == 200, "staff and the owner still get in"
live = client("555").get("/api/live").get_json(); assert live["maintenance"]["on"] is True and "Back in 10" in live["maintenance"]["message"]
assert client("200").get("/api/live").get_json()["maintenance"]["on"] is False, "staff do not see the lock screen"
o = client("200").get("/api/staff/overview").get_json()["lockdown"]; assert o["on"] and o["by"] == "Sam Staff" and o["at"] and not o["auto"], o
assert client("201").get("/api/staff/overview").status_code == 200, "other staff can still reach the panel while locked"
assert post(client("201"), "/api/staff/lockdown", {"on": False}).get_json()["success"], "any staff member can lift it"
K._MAINT["at"] = 0.0; assert client("555").get("/").status_code == 200 and db.settings.find_one({"_id": "maintenance"})["on"] is False
print("lockdown ok")

# ---- 7. the automatic security lockdown cannot be lifted by staff
K.sec_level = lambda: 4
r = post(client("200"), "/api/staff/lockdown", {"on": False}); assert r.status_code == 409 and "automatic" in r.get_json()["error"].lower()
assert client("200").get("/api/staff/overview").get_json()["lockdown"]["auto"] is True
assert client("200").get("/").status_code == 200, "staff are not locked out by it either"
K.sec_level = lambda: 0
print("auto lock ok")

# ---- 8. the owner chooses the servers
assert client("200").get("/api/owner/staffpanel").status_code == 404 and post(client("200"), "/api/owner/staffpanel", {"guilds": [GID]}).status_code == 404, "staff cannot change it"
o = client("900"); r = o.get("/api/owner/staffpanel").get_json(); assert r["selected"] == [GID] and {a["id"] for a in r["available"]} == {GID, GID2}
assert post(o, "/api/owner/staffpanel", {"guilds": [GID, GID2, GID]}).get_json()["guilds"] == [GID, GID2], "duplicates dropped"
assert db.settings.find_one({"_id": "staff_panel"})["guilds"] == [GID, GID2] and db.settings.find_one({"_id": "staff_panel"})["by"] == "900"
for bad_body in ({"guilds": ["abc"]}, {"guilds": "x"}, {"guilds": ["1" * 17] * 1 + ["2" * 5]}, {"guilds": [str(10**17 + i) for i in range(26)]}, {}):
    assert post(o, "/api/owner/staffpanel", bad_body).status_code == 400, bad_body
assert post(o, "/api/owner/staffpanel", {"guilds": []}).get_json()["guilds"] == []
assert [g["id"] for g in client("200").get("/api/staff/overview").get_json()["guilds"]] == [], "switching all off takes effect at once"
assert post(client("200"), "/api/staff/job", {"type": "staff_cases", "params": {"guild_id": GID, "user_id": "777777777777777777"}}).status_code == 403
post(o, "/api/owner/staffpanel", {"guilds": [GID]})
print("owner settings ok")

# ---- 9. the owner sees what staff did
log = client("900").get("/api/owner/staff-log").get_json()["items"]
assert log and all(i["type"].startswith("staff_") for i in log) and log[0]["at"] >= log[-1]["at"]
assert any(i["by"] == "Sam Staff" and i["action"] == "warn" for i in log), log[:3]
assert not any(i["type"] == "maintenance" for i in log)
assert client("200").get("/api/owner/staff-log").status_code == 404
print("log ok")
print("STAFF API TESTS PASSED")

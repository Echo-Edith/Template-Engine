import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, types
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s"); os.environ.setdefault("DISCORD_REDIRECT_URI", "http://x/callback")
import mongomock
import keep_alive as K
db = mongomock.MongoClient().db
K.db_settings = db["settings"]; K.db_owner_jobs = db["owner_jobs"]
app = K.app; app.testing = True
A, B = "111111111111111111", "222222222222222222"
UID = "333333333333333333"
K.db_settings.insert_one({"_id": f"webguilds:{UID}", "guilds": [{"id": A, "name": "Mine", "icon": "", "owner": True}]})
K.db_settings.insert_one({"_id": f"ticketscan:{A}", "guild": {"id": A}, "by": "x", "config": {}})
K.db_settings.insert_one({"_id": f"ticketscan:{B}", "guild": {"id": B}, "by": "x", "config": {}})

def login(c, uid=UID):
    with c.session_transaction() as s: s["user"] = {"id": uid, "username": "u"}

c = app.test_client()
assert c.get("/api/ticketdash/servers").status_code == 401
assert c.post("/api/ticketdash/scan", json={"guild_id": A}).status_code == 401
login(c)
r = c.get("/api/ticketdash/servers").get_json(); assert r["servers"][0]["id"] == A and r["loaded"], r
assert c.post("/api/ticketdash/scan", json={"guild_id": "abc"}).status_code == 400
r = c.post("/api/ticketdash/scan", json={"guild_id": B}); assert r.status_code == 403 and r.get_json().get("relogin")
assert c.get(f"/api/ticketdash/scan/{B}").status_code == 403           # cannot read another server's scan
r = c.post("/api/ticketdash/scan", json={"guild_id": A}); assert r.status_code == 200, r.get_data(); jid = r.get_json()["id"]
job = K.db_owner_jobs.find_one({"jid": jid}); assert job["by"] == UID and job["type"] == "ticket_scan" and job["params"] == {"guild_id": A}
scan = c.get(f"/api/ticketdash/scan/{A}").get_json()["scan"]; assert "by" not in scan and "_id" not in scan
assert c.get(f"/api/ticketdash/job/{jid}").get_json()["status"] == "pending"
c2 = app.test_client(); login(c2, "444444444444444444")
assert c2.get(f"/api/ticketdash/job/{jid}").status_code == 404            # someone else cannot see the job
print("auth + scan OK")

# apply: validation and sanitising
good = {"guild_id": A, "category": {"mode": "new", "name": "T" * 500, "evil": {"$ne": 1}}, "staff_role": {"mode": "existing", "id": 123456789012345678},
        "log_channel": {"mode": "new", "name": "logs", "parent": {"mode": "bogus"}}, "settings": {"limit": 99, "autoclose_hours": "5", "claim": "yes", "welcome": "w" * 5000, "x": 1},
        "panel": {"post": True, "title": "t", "channel": {"mode": "new", "name": "p", "parent": {"mode": "existing", "id": "555555555555555555"}}}}
K.db_owner_jobs.delete_many({})
r = c.post("/api/ticketdash/apply", json=good); assert r.status_code == 200, r.get_data()
p = K.db_owner_jobs.find_one({"type": "ticket_apply"})["params"]
assert len(p["category"]["name"]) == 100 and "evil" not in p["category"], p["category"]
assert p["settings"] == {"welcome": "w" * 1000, "limit": 10, "autoclose_hours": 5}, p["settings"]
assert p["log_channel"]["parent"]["mode"] == "none" and p["panel"]["channel"]["parent"]["id"] == "555555555555555555"
assert p["staff_role"]["id"] == "123456789012345678"
bad = dict(good); bad.pop("category"); assert c.post("/api/ticketdash/apply", json=bad).status_code == 400
assert c.post("/api/ticketdash/apply", json={**good, "guild_id": B}).status_code == 403
for _ in range(2): assert c.post("/api/ticketdash/scan", json={"guild_id": A}).status_code == 200
assert c.post("/api/ticketdash/scan", json={"guild_id": A}).status_code == 429   # 3 waiting jobs is the limit
print("apply validation + queue limit OK")

# the bot owner may use any server; owner-only routes stay closed to normal admins
oc = app.test_client(); login(oc, sorted(K.OWNER_IDS)[0]); K.db_owner_jobs.delete_many({})
assert oc.post("/api/ticketdash/scan", json={"guild_id": B}).status_code == 200
assert c.get("/api/owner/overview").status_code == 404 and c.post("/api/owner/job", json={"type": "panel"}).status_code == 404
print("owner bypass + owner routes closed OK")

# welcome / roles route
K.db_owner_jobs.delete_many({})
good = {"guild_id": A, "welcome": {"join": {"on": True, "message": "m" * 3000, "channel": {"mode": "new", "name": "welcome", "parent": {"mode": "new", "name": "Start"}}},
        "leave": {"on": False, "channel": {}}, "dm": "d" * 2000, "bogus": 1}, "autoroles": ["123456789012345678", "nope", {"x": 1}] + ["123456789012345678"] * 40,
        "panel": {"post": True, "mode": "verify", "title": "t" * 400, "channel": {"mode": "existing", "id": "555555555555555555"}, "roles": [{"id": "123456789012345678", "label": "L" * 200, "emoji": "e" * 200}, {"id": "bad"}, "x"]},
        "delete_panels": ["ab12cd", "../../x", 5]}
r = c.post("/api/ticketdash/server", json=good); assert r.status_code == 200, r.get_data()
p = K.db_owner_jobs.find_one({"type": "server_apply"})["params"]
assert len(p["welcome"]["join"]["message"]) == 1500 and len(p["welcome"]["dm"]) == 1000 and "bogus" not in p["welcome"], p["welcome"]
assert p["autoroles"] == ["123456789012345678"] * 23, len(p["autoroles"])
assert p["panel"]["mode"] == "verify" and len(p["panel"]["title"]) == 250 and len(p["panel"]["roles"]) == 1 and len(p["panel"]["roles"][0]["label"]) == 80, p["panel"]
assert p["delete_panels"] == ["ab12cd"]
assert c.post("/api/ticketdash/server", json={"guild_id": A, "welcome": {"join": {"on": True}}}).status_code == 400          # on, but no channel
assert c.post("/api/ticketdash/server", json={"guild_id": A, "panel": {"post": True, "channel": {"mode": "new", "name": "x"}, "roles": []}}).status_code == 400
assert c.post("/api/ticketdash/server", json={**good, "guild_id": B}).status_code == 403
assert app.test_client().post("/api/ticketdash/server", json=good).status_code == 401
K.db_owner_jobs.delete_many({})

# message log through the same route: anyone who administers the server, never another server, and it must name a channel
ml_new = {"on": True, "channel": {"mode": "new", "name": "m" * 300, "parent": {"mode": "new", "name": "Logs"}, "extra": 1}}
r = c.post("/api/ticketdash/server", json={"guild_id": A, "messagelog": ml_new}); assert r.status_code == 200, r.get_data()
p = K.db_owner_jobs.find_one({"type": "server_apply"})["params"]
assert p["messagelog"]["on"] is True and len(p["messagelog"]["channel"]["name"]) == 100 and "extra" not in p["messagelog"]["channel"], p["messagelog"]
assert p["messagelog"]["channel"]["parent"]["mode"] == "new" and p["guild_id"] == A
K.db_owner_jobs.delete_many({})
assert c.post("/api/ticketdash/server", json={"guild_id": A, "messagelog": {"on": True}}).status_code == 400                      # on, but no channel
assert c.post("/api/ticketdash/server", json={"guild_id": A, "messagelog": {"on": True, "channel": {"mode": "bogus"}}}).status_code == 400
r = c.post("/api/ticketdash/server", json={"guild_id": A, "messagelog": {"on": False, "channel": {}}}); assert r.status_code == 200
assert K.db_owner_jobs.find_one({"type": "server_apply"})["params"]["messagelog"] == {"on": False, "channel": {}}
assert c.post("/api/ticketdash/server", json={"guild_id": B, "messagelog": ml_new}).status_code == 403
assert app.test_client().post("/api/ticketdash/server", json={"guild_id": A, "messagelog": ml_new}).status_code == 401
K.db_owner_jobs.delete_many({})
print("message log route OK")
print("server route OK")

# sign-in saves only servers where the person is Administrator or owner
class R:
    def __init__(s, data, ok=True): s._d = data; s.ok = ok
    def json(s): return s._d
K.requests.post = lambda *a, **k: R({"access_token": "tok"})
def fake_get(url, **k):
    if url.endswith("/users/@me"): return R({"id": UID, "username": "u", "global_name": "U", "avatar": None})
    return R([{"id": A, "name": "Admin here", "permissions": "8", "owner": False}, {"id": B, "name": "Just a member", "permissions": "1024", "owner": False},
              {"id": "999999999999999999", "name": "Owned", "permissions": "0", "owner": True}])
K.requests.get = fake_get
c3 = app.test_client()
with c3.session_transaction() as s: s["after_login"] = "tickets"
r = c3.get("/callback?code=x"); assert r.status_code == 302 and r.headers["Location"].endswith("page=tickets"), r.headers["Location"]
saved = K.db_settings.find_one({"_id": f"webguilds:{UID}"})["guilds"]
assert sorted(g["id"] for g in saved) == sorted([A, "999999999999999999"]), saved
print("sign-in saves admin servers only OK:", [g["name"] for g in saved])
r = app.test_client().get("/login?to=tickets"); assert r.status_code == 302
print("ALL WEB TESTS PASSED")

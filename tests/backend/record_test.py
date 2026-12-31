import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock
import keep_alive as K
mc = mongomock.MongoClient().db
K.db_settings = mc["settings"]; K.db_web_users = mc["web_users"]; K.db_tos_accept = mc["tos_acceptances"]
app = K.app; app.testing = True
K.sec_trip = lambda *a, **k: None; K.sec_raise = lambda *a, **k: None
K.requests.post = lambda url, **k: type("R", (), {"status_code": 200, "text": "", "json": lambda s: {}})(); K.DISCORD_BOT_TOKEN = "tok"
OWN = next(iter(K.OWNER_IDS)); A, B, C = "111111111111111111", "222222222222222222", "333333333333333333"
def login(c, uid, name="u"):
    with c.session_transaction() as s: s["user"] = {"id": uid, "username": name}
co = app.test_client(); login(co, OWN)

# nothing published: record is empty and accept does nothing
assert co.get("/api/owner/tos/record").get_json()["versions"] == []
a = app.test_client(); login(a, A, "alice")
assert a.post("/api/tos/accept", json={"version": 0}).get_json()["version"] == 0
assert mc["tos_acceptances"].count_documents({}) == 0

# publish v1: the text is saved
r = co.post("/api/owner/tos", json={"text": "# Terms\n\nversion one", "publish": True}).get_json(); assert r["version"] == 1
snap = mc["settings"].find_one({"_id": "tosver:1"}); assert snap["text"].endswith("version one") and snap["captured"] == "publish" and len(snap["hash"]) == 16

# alice agrees; a second click keeps the FIRST time; a wrong version is refused and not recorded
assert a.post("/api/tos/accept", json={"version": 1}).get_json()["success"]
first = mc["tos_acceptances"].find_one({"_id": f"1:{A}"}); assert first["username"] == "alice" and first["hash"] == snap["hash"]
import time; time.sleep(0.01)
assert a.post("/api/tos/accept", json={"version": 1}).get_json()["success"]
assert mc["tos_acceptances"].find_one({"_id": f"1:{A}"})["at"] == first["at"] and mc["tos_acceptances"].count_documents({}) == 1
b = app.test_client(); login(b, B, "bob")
assert b.post("/api/tos/accept", json={"version": 5}).status_code == 409 and mc["tos_acceptances"].count_documents({}) == 1
assert b.post("/api/tos/accept", json={"version": 1}).get_json()["success"]
anon = app.test_client(); assert anon.post("/api/tos/accept", json={"version": 1}).get_json()["success"]   # logged out: counted only
assert mc["tos_acceptances"].count_documents({}) == 2 and mc["settings"].find_one({"_id": "tosver:1"})["anon"] == 1

# owner lookup
v = co.get("/api/owner/tos/record").get_json()
assert v["current"] == 1 and v["versions"][0]["accepted"] == 2 and v["versions"][0]["anonymous"] == 1, v
u = co.get(f"/api/owner/tos/record?user_id={A}").get_json()
assert u["agreed_current"] and u["agreements"][0]["version"] == 1 and u["agreements"][0]["username"] == "alice" and not u["agreements"][0]["text_changed_since"], u
assert co.get(f"/api/owner/tos/record?user_id={C}").get_json()["agreements"] == []
assert co.get("/api/owner/tos/record?user_id=abc").status_code == 400
assert "version one" in co.get("/api/owner/tos/version/1").get_json()["text"] and co.get("/api/owner/tos/version/9").status_code == 404

# a quiet edit keeps version 1 but the record shows the wording changed since alice agreed
co.post("/api/owner/tos", json={"text": "# Terms\n\nversion one, typo fixed"})
u = co.get(f"/api/owner/tos/record?user_id={A}").get_json(); assert u["agreements"][0]["text_changed_since"] and u["agreed_current"]
assert "typo fixed" in co.get("/api/owner/tos/version/1").get_json()["text"]

# publish v2: nobody has agreed to it; the old record stays
co.post("/api/owner/tos", json={"text": "# Terms\n\nversion two", "publish": True})
u = co.get(f"/api/owner/tos/record?user_id={A}").get_json(); assert not u["agreed_current"] and u["current"] == 2 and u["agreements"][0]["version"] == 1
assert [x["version"] for x in co.get("/api/owner/tos/record").get_json()["versions"]] == [2, 1]
assert b.post("/api/tos/accept", json={"version": 2}).get_json()["success"] and mc["tos_acceptances"].count_documents({"user_id": B}) == 2

# versions published before this feature existed: first acceptance captures the text
mc["settings"].delete_one({"_id": "tosver:2"})
assert a.post("/api/tos/accept", json={"version": 2}).get_json()["success"]
assert mc["settings"].find_one({"_id": "tosver:2"})["captured"] == "first_accept"

# only the owner can read the record
for path in ("/api/owner/tos/record", f"/api/owner/tos/record?user_id={A}", "/api/owner/tos/version/1"):
    assert b.get(path).status_code in (401, 403, 404, 429, 302), (path, b.get(path).status_code)
    assert app.test_client().get(path).status_code in (401, 403, 404, 429, 302)
print("ACCEPTANCE RECORD TESTS PASSED")

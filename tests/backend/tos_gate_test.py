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
K.db_settings = mongomock.MongoClient().db["settings"]
K.db_web_users = mongomock.MongoClient().db["web_users"]
app = K.app; app.testing = True
K.sec_trip = lambda *a, **k: None; K.sec_raise = lambda *a, **k: None
OWN = next(iter(K.OWNER_IDS)); U = "777777777777777777"; CH = "123456789012345678"
def login(c, uid):
    with c.session_transaction() as s: s["user"] = {"id": uid, "username": "u"}
posts = []
class R:
    def __init__(s, code=200): s.status_code = code; s.text = ""
    def json(s): return {}
K.requests.post = lambda url, **k: (posts.append((url, k)), R())[1]; K.DISCORD_BOT_TOKEN = "tok"
co = app.test_client(); login(co, OWN)

# --- nothing published yet: no pop-up, nothing blocked
anon = app.test_client()
assert K.get_tos_version(fresh=True) == 0
h = anon.get("/").get_data(as_text=True); assert 'class="tos-gate"' in h and 'tos-gate open' not in h
assert anon.get("/api/usage").status_code != 403
# a quiet save never bumps the version
r = co.post("/api/owner/tos", json={"text": "# Terms\n\nfirst"}).get_json(); assert r["success"] and r["version"] == 0 and not r["published"] and "announced" not in r
assert not posts
# --- nothing chosen yet: the notice goes to the default channel the owner gave
DEF = "1585198367137341440"; assert K.get_tos_notice_channel() == DEF
r = co.post("/api/owner/tos", json={"text": "# Terms\n\nv1 text", "publish": True}).get_json()
assert r["version"] == 1 and r["published"] and r["announced"] is True and len(posts) == 1 and posts[0][0].endswith(f"/channels/{DEF}/messages"), r
posts.clear()
# switching notices off (empty channel) is remembered and nothing is posted
assert co.post("/api/owner/tos/channel", json={"channel_id": ""}).get_json()["channel_id"] == "" and K.get_tos_notice_channel() == ""
r = co.post("/api/owner/tos", json={"text": "# Terms\n\nv1 text again"}).get_json()
assert not posts
assert anon.get("/api/tos").get_json()["version"] == 1
# --- channel setting: validated, owner only
assert co.post("/api/owner/tos/channel", json={"channel_id": "abc"}).status_code == 400
nu = app.test_client(); login(nu, U); assert nu.post("/api/owner/tos/channel", json={"channel_id": CH}).status_code in (302, 401, 403, 404)
assert co.post("/api/owner/tos/channel", json={"channel_id": CH}).get_json()["channel_id"] == CH
assert co.get("/api/owner/tos/info").get_json() == {"success": True, "version": 1, "channel_id": CH}

# --- the gate: nobody has agreed to v1 yet
K._TOSV["at"] = 0
for c in (anon, nu):
    r = c.get("/api/usage"); j = r.get_json(); assert r.status_code == 403 and j["tos_required"] is True, (r.status_code, j)
    assert c.post("/generate-blueprint", json={"prompt": "x"}).status_code == 403
    assert c.get("/api/tos").status_code == 200                                   # the terms themselves stay readable
assert 'tos-gate open' in anon.get("/").get_data(as_text=True)                    # pop-up is open when the page loads
assert co.get("/api/owner/overview").status_code == 200                          # owner is never locked out of the panel
assert 'tos-gate open' in co.get("/").get_data(as_text=True)                      # but still sees the pop-up on the site
# --- accepting
assert nu.post("/api/tos/accept", json={"version": 0}).status_code == 409
assert nu.post("/api/tos/accept", json={"version": True}).status_code == 409
assert nu.post("/api/tos/accept", json={}).status_code == 409
r = nu.post("/api/tos/accept", json={"version": 1}); assert r.status_code == 200 and "te_tos=1" in r.headers.get("Set-Cookie", "")
assert nu.get("/api/usage").status_code != 403 and 'tos-gate open' not in nu.get("/").get_data(as_text=True)
assert K._web_user(U)["tos_v"] == 1                                                 # remembered on the account
# new browser, same account: no pop-up again
nu2 = app.test_client(); login(nu2, U); assert nu2.get("/api/usage").status_code != 403
# logged out afterwards (session cleared): the cookie still remembers
nu.get("/logout"); assert nu.get("/api/usage").status_code != 403
assert anon.get("/api/usage").status_code == 403                                   # someone else is still asked
# anonymous visitor can agree too
assert anon.post("/api/tos/accept", json={"version": 1}).status_code == 200 and anon.get("/api/usage").status_code != 403

# --- publishing again re-asks everyone, and posts exactly one notice with the site link
posts.clear()
r = co.post("/api/owner/tos", json={"text": "# Terms\n\nv2 text", "publish": True}).get_json()
assert r["version"] == 2 and r["announced"] is True, r
assert len(posts) == 1 and posts[0][0].endswith(f"/channels/{CH}/messages") and posts[0][1]["headers"]["Authorization"] == "Bot tok"
emb = posts[0][1]["json"]["embeds"][0]; assert emb["title"] == "Terms of Service updated" and "visit the website" in emb["description"] and "http" in emb["description"]
assert posts[0][1]["json"]["allowed_mentions"] == {"parse": []}
K._TOSV["at"] = 0
for c in (anon, nu, nu2): assert c.get("/api/usage").status_code == 403, "version 2 must ask everyone again"
assert nu.post("/api/tos/accept", json={"version": 1}).status_code == 409           # stale pop-up can't agree to the old one
assert nu.post("/api/tos/accept", json={"version": 2}).status_code == 200 and nu.get("/api/usage").status_code != 403
# quiet save after publishing: still version 2, nobody asked again
posts.clear(); r = co.post("/api/owner/tos", json={"text": "# Terms\n\nv2 typo fixed"}).get_json(); assert r["version"] == 2 and not posts
assert nu.get("/api/usage").status_code != 403
# default text restore does not change the version
assert co.post("/api/owner/tos", json={"reset": True}).get_json()["version"] == 2 and K.get_tos_version(fresh=True) == 2
# Discord refusing the notice: update stays live, owner is told
class Bad(R):
    def __init__(s): super().__init__(403); s.text = "Missing Access"
K.requests.post = lambda url, **k: Bad()
r = co.post("/api/owner/tos", json={"text": "# Terms\n\nv3", "publish": True}).get_json()
assert r["success"] and r["version"] == 3 and r["announced"] is False and "refused" in r["note"], r
print("ALL PASSED")

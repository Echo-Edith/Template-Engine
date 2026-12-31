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
K.db_settings = mongomock.MongoClient().db["settings"]
app = K.app; app.testing = True
OWN = next(iter(K.OWNER_IDS)); U = "777777777777777777"; SRV = "888888888888888888"
def login(c, uid):
    with c.session_transaction() as s: s["user"] = {"id": uid, "username": "u"}
# pretend Discord accepts every post
class Rsp:
    status_code = 200; text = ""
    def json(s): return {"id": "m1"}
sent = []
def fake_post(url, **k): sent.append(url); return Rsp()
K.requests.post = fake_post; K.DISCORD_BOT_TOKEN = "x"
body = {"target_server_id": SRV, "server_name": "S", "prompt": "p", "layout": {}}

c = app.test_client(); login(c, U)
# defaults: 3 per 10 minutes
for n in range(3): assert c.post("/api/submit-design", json=body).status_code == 200, n
r = c.post("/api/submit-design", json=body); j = r.get_json()
assert r.status_code == 429 and not j["success"] and "3 designs every 10 minutes" in j["error"] and 590 <= j["retry_after"] <= 601, j
assert len(sent) == 3, "blocked submission must not reach Discord"
for n in range(12): assert c.post("/api/submit-design", json=body).status_code == 429, "hammering the button must stay a plain 429, not a security block"
assert len(sent) == 3
# someone else is not affected
c2 = app.test_client(); login(c2, "999999999999999999"); assert c2.post("/api/submit-design", json=body).status_code == 200
# owner is never limited
co = app.test_client(); login(co, OWN)
for n in range(6): assert co.post("/api/submit-design", json=body).status_code == 200
# window slides: age the stored times by 11 minutes -> allowed again
doc = K.db_settings.find_one({"_id": f"subs:{U}"}); K.db_settings.update_one({"_id": f"subs:{U}"}, {"$set": {"ts": [t - 660 for t in doc["ts"]]}})
assert c.post("/api/submit-design", json=body).status_code == 200
# failed delivery gives the slot back
class Bad(Rsp): status_code = 500
K.requests.post = lambda url, **k: Bad()
c3 = app.test_client(); login(c3, "121212121212121212")
for n in range(5): assert c3.post("/api/submit-design", json=body).status_code == 502, n   # never 429: nothing was used up
K.requests.post = fake_post

K.sec_trip = lambda *a, **k: None; K.sec_raise = lambda *a, **k: None   # the probes below poke owner routes on purpose; don't let the existing auto-blocker react
# owner settings: only the owner, validated, saved
assert c.get("/api/owner/cooldown").status_code in (302, 401, 403, 404)
assert c.post("/api/owner/cooldown", json={"max": 1, "minutes": 5}).status_code in (302, 401, 403, 404)
assert co.get("/api/owner/cooldown").get_json()["cooldown"] == {"max": 3, "minutes": 10, "p_max": 10, "p_minutes": 5}
for bad in ({"max": -1, "minutes": 5}, {"max": 101, "minutes": 5}, {"max": 1, "minutes": 0}, {"max": 1, "minutes": 1441}, {"max": "3", "minutes": 5}, {"max": True, "minutes": 5}, {"max": 1}, {}):
    assert co.post("/api/owner/cooldown", json=bad).status_code == 400, bad
assert co.post("/api/owner/cooldown", json={"max": 1, "minutes": 5}).get_json()["cooldown"] == {"max": 1, "minutes": 5, "p_max": 10, "p_minutes": 5}   # premium numbers are kept when not sent
c4 = app.test_client(); login(c4, "343434343434343434")
assert c4.post("/api/submit-design", json=body).status_code == 200
r = c4.post("/api/submit-design", json=body); assert r.status_code == 429 and "1 design every 5 minutes" in r.get_json()["error"], r.get_json()
co.post("/api/owner/cooldown", json={"max": 0, "minutes": 5})                      # 0 = off
for n in range(5): assert c4.post("/api/submit-design", json=body).status_code == 200
# ---- TE Premium has its own, more generous numbers
co.post("/api/owner/cooldown", json={"max": 2, "minutes": 10, "p_max": 5, "p_minutes": 2})
PREM = "565656565656565656"; K.is_user_premium = lambda uid: str(uid) == PREM
cp = app.test_client(); login(cp, PREM)
for n in range(5): assert cp.post("/api/submit-design", json=body).status_code == 200, n          # 5 allowed, not 2
r = cp.post("/api/submit-design", json=body); j = r.get_json()
assert r.status_code == 429 and "5 designs every 2 minutes" in j["error"] and 110 <= j["retry_after"] <= 121, j
cs = app.test_client(); login(cs, "676767676767676767")
for n in range(2): assert cs.post("/api/submit-design", json=body).status_code == 200
r = cs.post("/api/submit-design", json=body); assert r.status_code == 429 and "2 designs every 10 minutes" in r.get_json()["error"]
for n in range(10): assert cp.post("/api/submit-design", json=body).status_code == 429, "premium hammering must stay a plain 429, never a security block"
d = K.db_settings.find_one({"_id": f"subs:{PREM}"}); K.db_settings.update_one({"_id": f"subs:{PREM}"}, {"$set": {"ts": [t - 130 for t in d["ts"]]}})
assert cp.post("/api/submit-design", json=body).status_code == 200                              # 2 minute window slid
for bad in ({"max": 1, "minutes": 5, "p_max": 101}, {"max": 1, "minutes": 5, "p_minutes": 0}, {"max": 1, "minutes": 5, "p_max": "9"}):
    assert co.post("/api/owner/cooldown", json=bad).status_code == 400, bad
co.post("/api/owner/cooldown", json={"max": 3, "minutes": 10, "p_max": 0, "p_minutes": 5})        # premium limit off
for n in range(12): assert cp.post("/api/submit-design", json=body).status_code == 200
K.is_user_premium = lambda uid: False
print("cooldown OK")

# ToS
assert app.test_client().get("/api/tos").get_json()["text"].startswith("# Terms of Service")      # public, default text
assert c.post("/api/owner/tos", json={"text": "x"}).status_code in (302, 401, 403, 404)           # normal user can't edit
assert co.post("/api/owner/tos", json={"text": "  "}).status_code == 400
assert co.post("/api/owner/tos", json={"text": "a" * 20001}).status_code == 400
assert co.post("/api/owner/tos", json={}).status_code == 400
evil = "# Rules <script>alert(1)</script>\n\n- be nice\n- <img src=x onerror=alert(1)>"
assert co.post("/api/owner/tos", json={"text": evil}).get_json()["success"]
assert app.test_client().get("/api/tos").get_json()["text"] == evil                               # stored as plain text
r = co.post("/api/owner/tos", json={"reset": True}).get_json(); assert r["success"] and r["default"] and r["text"].startswith("# Terms")
assert app.test_client().get("/api/tos").get_json()["text"].startswith("# Terms of Service")
# footer link opens /terms in a new tab; the old in-site page is gone; owner tab only for the owner
html = app.test_client().get("/").get_data(as_text=True)
assert '<a href="/terms" target="_blank" rel="noopener">Terms of Service</a>' in html and 'class="site-foot"' in html
assert 'id="page-tos"' not in html and "function openTos" not in html and 'id="own-rules"' not in html
ho = co.get("/").get_data(as_text=True); assert 'id="own-rules"' in ho and 'data-tab="rules"' in ho and "function rulesLoad" in ho and 'href="/terms" target="_blank"' in ho
assert "function rulesLoad" not in html
# /terms: a page of its own, public, escaped, with a Discord preview
evil = "# Terms of Service\n\nIntro <script>alert(1)</script> line one\nline two\n\n# Rules <b>x</b>\n- be nice\n- <img src=x onerror=alert(1)>\n\nBye"
assert co.post("/api/owner/tos", json={"text": evil, "publish": True}).get_json()["success"]
t = app.test_client().get("/terms"); th = t.get_data(as_text=True)
assert t.status_code == 200 and "<script>alert" not in th and "<img src=x" not in th and "&lt;script&gt;alert(1)&lt;/script&gt;" in th and "&lt;b&gt;x&lt;/b&gt;" in th
assert th.count("<h1>") == 1 and "<h2>Rules &lt;b&gt;x&lt;/b&gt;</h2>" in th and "<li>be nice</li>" in th and "line one<br>line two" in th
assert 'property="og:title" content="Terms of Service - Template Engine"' in th and 'content="Intro &lt;script&gt;alert(1)&lt;/script&gt; line one line two"' in th and "noindex" not in th
assert "Version 1" in th and "Updated " in th
assert app.test_client().get("/terms/").status_code in (404, 308, 301)
BANNED = "898989898989898989"; K.db_settings.update_one({"_id": "web_ban"}, {"$set": {f"users.{BANNED}": {}}}, upsert=True); K._WB["at"] = 0
cb = app.test_client(); login(cb, BANNED); assert cb.get("/api/usage").status_code == 403; assert cb.get("/terms").status_code == 200      # a banned person can still read the terms
co.post("/api/owner/tos", json={"reset": True})
assert "Terms of Service" in app.test_client().get("/terms").get_data(as_text=True)
print("tos OK")
print("ALL PASSED")

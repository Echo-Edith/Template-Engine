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
os.environ.setdefault("DISCORD_REDIRECT_URI", "https://site.test/callback")
import mongomock
import keep_alive as K
mc = mongomock.MongoClient().db
K.db_settings = mc["settings"]; K.db_transcripts = mc["t"]; K.db_transcript_files = mc["tf"]
app = K.app; app.testing = True
K.sec_trip = lambda *a, **k: None; K.sec_raise = lambda *a, **k: None
OWN = next(iter(K.OWNER_IDS))
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
TOK_P, TOK_L = "P" * 24, "L" * 24
base = {"v": 1, "guild": {"id": "900", "name": "G", "icon": ""}, "channel": {"name": "c", "topic": ""}, "ticket": {"id": 1, "subject": "s"},
        "closed_by": {"id": "7", "n": "x"}, "reason": "", "closed": 1, "count": 0, "truncated": False, "msgs": [], "names": {"u": {}, "r": {}, "c": {}}}
mc["t"].insert_one({"_id": TOK_P, **base, "access": "private", "viewers": ["111", "222"]})
mc["t"].insert_one({"_id": TOK_L, **base, "access": "link", "viewers": ["111"]})
mc["tf"].insert_one({"_id": f"{TOK_P}:0", "token": TOK_P, "mime": "image/png", "data": PNG})
now = time.time()
mc["settings"].insert_one({"_id": "webguilds:333", "guilds": [{"id": "900", "name": "G"}], "at": now})                     # admin of the server
mc["settings"].insert_one({"_id": "webguilds:444", "guilds": [{"id": "900", "name": "G"}], "at": now - 20 * 86400})         # admin, but list is old
mc["settings"].insert_one({"_id": "webguilds:555", "guilds": [{"id": "901", "name": "Other"}], "at": now})                 # admin elsewhere

def client(uid=None):
    c = app.test_client()
    if uid:
        with c.session_transaction() as s: s["user"] = {"id": uid, "username": "u"}
    return c

# private: not signed in -> sign-in page (401), never the content
r = client().get(f"/t/{TOK_P}"); assert r.status_code == 401 and b"Sign in with Discord" in r.data and f"/login?t={TOK_P}".encode() in r.data and b"msgs" not in r.data
assert r.headers["Cache-Control"] == "private, no-store"
assert client().get(f"/t/{TOK_P}/f/0").status_code == 404, "pictures of a private transcript need access too"
# signed in but not in the ticket -> 403
for uid in ("999", "555", "444"):
    r = client(uid).get(f"/t/{TOK_P}"); assert r.status_code == 403 and b"do not have access" in r.data, (uid, r.status_code)
    assert client(uid).get(f"/t/{TOK_P}/f/0").status_code == 404
# people in the ticket, server admin, site owner -> 200
for uid, can_del in (("111", False), ("222", False), ("333", True), (OWN, True)):
    r = client(uid).get(f"/t/{TOK_P}"); assert r.status_code == 200, (uid, r.status_code)
    assert (b'"can_delete": true' in r.data) == can_del, (uid, can_del)
    assert b'"viewers"' not in r.data and b'"access"' not in r.data and b"111" not in r.data.replace(b"1111", b""), "access list must not leak into the page"
    f = client(uid).get(f"/t/{TOK_P}/f/0"); assert f.status_code == 200 and f.data == PNG and f.headers["Cache-Control"] == "private, no-store"
assert "form-action 'self'" in client("333").get(f"/t/{TOK_P}").headers["Content-Security-Policy"] and "form-action 'none'" in client("111").get(f"/t/{TOK_P}").headers["Content-Security-Policy"]
# link mode behaves as before: anyone, no delete control
r = client().get(f"/t/{TOK_L}"); assert r.status_code == 200 and b"\"can_delete\": true" not in r.data
# login remembers the private link, and ignores junk
c = client(); r = c.get(f"/login?t={TOK_P}"); assert r.status_code == 302 and "discord.com" in r.headers["Location"]
with c.session_transaction() as s: assert s.get("after_login_t") == TOK_P
c = client(); c.get("/login?t=../../evil"); 
with c.session_transaction() as s: assert "after_login_t" not in s

# delete: needs a manager AND the right csrf token
def csrf_for(uid, tok):
    c = client(uid); html = c.get(f"/t/{tok}").data.decode(); import re
    return c, re.search(r'"csrf": "([0-9a-f]{32})"', html).group(1)
c, tk = csrf_for("333", TOK_P)
assert c.post(f"/t/{TOK_P}/delete", data={"csrf": "x" * 32}).status_code == 403 and mc["t"].count_documents({"_id": TOK_P}) == 1
assert client("111").post(f"/t/{TOK_P}/delete", data={"csrf": tk}).status_code == 403, "a person in the ticket cannot delete"
assert client().post(f"/t/{TOK_P}/delete", data={"csrf": tk}).status_code in (403, 404)
c2 = client(OWN); assert c2.post(f"/t/{TOK_P}/delete", data={"csrf": tk}).status_code == 403, "csrf token is tied to the person"
r = c.post(f"/t/{TOK_P}/delete", data={"csrf": tk}); assert r.status_code == 302
assert mc["t"].count_documents({"_id": TOK_P}) == 0 and mc["tf"].count_documents({"token": TOK_P}) == 0
assert c.get(f"/t/{TOK_P}").status_code == 404
print("PRIVATE TRANSCRIPT TESTS PASSED")

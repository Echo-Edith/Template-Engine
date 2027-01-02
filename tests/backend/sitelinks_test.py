import os, sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL", "DISCORD_SERVER_INVITE"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock
import sitelinks as SL

# ---- the support link: only a Discord invite is ever accepted ----
ok = {
    "https://discord.gg/abc123": "https://discord.gg/abc123",
    "discord.gg/abc123": "https://discord.gg/abc123",
    "http://discord.gg/abc123/": "https://discord.gg/abc123",
    "  https://www.discord.gg/Ab-c  ": "https://discord.gg/Ab-c",
    "https://discord.com/invite/abc123": "https://discord.gg/abc123",
    "https://discordapp.com/invite/abc123": "https://discord.gg/abc123",
    "": "", "   ": "", None: "",
}
for raw, want in ok.items():
    url, err = SL.clean_support_url(raw)
    assert err is None and url == want, (raw, url, err)
bad = ["https://evil.example/abc", "https://discord.gg.evil.example/abc", "https://discord.gg/", "https://discord.gg/a b", "https://discord.gg/abc?x=1",
       "javascript:alert(1)", "https://discord.com/channels/1/2", "https://discord.gg/abc/def", "https://notdiscord.gg/abc", "https://discord.gg/" + "a" * 40]
for raw in bad:
    url, err = SL.clean_support_url(raw)
    assert url == "" and err, (raw, url, err)
print("validation ok")

# ---- saved link, then the environment setting, then nothing ----
db = mongomock.MongoClient().db.settings
assert SL.get_support_url(db) == ""
os.environ["DISCORD_SERVER_INVITE"] = "https://discord.gg/fromenv"
assert SL.get_support_url(db) == "https://discord.gg/fromenv"
url, err = SL.save_support_url(db, "discord.gg/saved1"); assert (url, err) == ("https://discord.gg/saved1", None)
assert SL.get_support_url(db) == "https://discord.gg/saved1"            # the owner's link wins over the environment
url, err = SL.save_support_url(db, "https://evil.example/x"); assert url is None and err
assert SL.get_support_url(db) == "https://discord.gg/saved1"            # a refused save changes nothing
SL.save_support_url(db, "")
assert SL.get_support_url(db) == "https://discord.gg/fromenv"           # emptied: back to the environment
os.environ["DISCORD_SERVER_INVITE"] = "https://evil.example/x"
assert SL.get_support_url(db) == ""                                     # a bad environment value is ignored, the button hides
os.environ.pop("DISCORD_SERVER_INVITE")
db.update_one({"_id": SL.DOC_ID}, {"$set": {"support_url": "https://evil.example/hand-edited"}}, upsert=True)
assert SL.get_support_url(db) == ""                                     # even a hand-edited database value is checked on the way out
assert SL.save_support_url(None, "discord.gg/abc")[1]
class Broken:
    def find_one(self, *a, **k): raise RuntimeError("down")
assert SL.get_support_url(Broken()) == ""
print("support link ok")

# ---- the public numbers: cached, and never an error ----
class Coll:
    def __init__(self, n): self.n, self.calls = n, 0
    def estimated_document_count(self): self.calls += 1; return self.n
u, d = Coll(120), Coll(45)
SL.reset_stats_cache()
assert SL.public_stats(u, d, now=1000) == {"people": 120, "designs": 45}
u.n = 999
assert SL.public_stats(u, d, now=1300)["people"] == 120 and u.calls == 1                        # inside 10 minutes: no new count
assert SL.public_stats(u, d, now=1700)["people"] == 999 and u.calls == 2                        # after 10 minutes: counted again
class Down:
    def estimated_document_count(self): raise RuntimeError("down")
assert SL.public_stats(Down(), d, now=5000) == {"people": 999, "designs": 45}                   # a failing database keeps the last good numbers
SL.reset_stats_cache()
assert SL.public_stats(Down(), d, now=1) is None and SL.public_stats(None, None, now=1) is None   # nothing known: the page hides the numbers
print("stats ok")

# ---- the routes ----
import keep_alive as K
c = K.app.test_client()
SL.reset_stats_cache()
r = c.get("/api/public/stats"); j = r.get_json()
assert r.status_code == 200 and j == {"success": False} and "max-age=600" in r.headers.get("Cache-Control", ""), (r.status_code, j, r.headers.get("Cache-Control"))
mdb = mongomock.MongoClient().db
mdb.web_users.insert_many([{"_id": str(i)} for i in range(7)]); mdb.web_designs.insert_many([{"_id": str(i)} for i in range(3)])
K.db_web_users, K.db_designs = mdb.web_users, mdb.web_designs
SL.reset_stats_cache()
j = c.get("/api/public/stats").get_json(); assert j == {"success": True, "people": 7, "designs": 3}, j
assert c.get("/api/owner/links").status_code == 404                                                                                        # not for visitors
with c.session_transaction() as s: s["user"] = {"id": "5", "username": "x", "avatar": ""}
assert c.get("/api/owner/links").status_code == 404                                                                                        # nor for a normal member
K.OWNER_IDS.add("5")
K.db_settings = mongomock.MongoClient().db.settings
assert c.get("/api/owner/links").get_json() == {"success": True, "support_url": ""}
r = c.post("/api/owner/links", json={"support_url": "discord.gg/abc123"}); assert r.get_json() == {"success": True, "support_url": "https://discord.gg/abc123"}
assert c.get("/api/owner/links").get_json()["support_url"] == "https://discord.gg/abc123"
r = c.post("/api/owner/links", json={"support_url": "https://evil.example/x"}); assert r.status_code == 400 and r.get_json()["success"] is False
assert c.get("/api/owner/links").get_json()["support_url"] == "https://discord.gg/abc123"
# the home page shows the button only when a link is set
html = c.get("/").get_data(as_text=True)
assert 'id="isl-support"' in html and 'href="https://discord.gg/abc123"' in html and 'rel="noopener"' in html
c.post("/api/owner/links", json={"support_url": ""})
assert 'id="isl-support"' not in c.get("/").get_data(as_text=True)
print("routes ok")
print("SITELINKS TESTS PASSED")

import os, sys, pathlib, time
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL", "LOGO"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock
import sitelogo as SL

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
LINK = "https://cdn.discordapp.com/attachments/1567477656822489108/1588754681457541151/IMG_5400.png?ex=6b39ba99&is=6b386919&hm=cf5d254bcfb3338719a4872bbc154c5fc977f1b9410882edcc249ef5405b9be7&"
RESIGNED = "https://cdn.discordapp.com/attachments/1567477656822489108/1588754681457541151/IMG_5400.png?ex=7c000000&is=7b000000&hm=ffff&"
OTHER = "https://cdn.discordapp.com/attachments/1567477656822489108/999/other.png?ex=1&is=1&hm=2&"

# ---- which links are accepted: the user's own link, and nothing that points anywhere else ----
assert SL.clean_logo_url(LINK) == LINK and SL.clean_logo_url("  " + LINK + " ") == LINK and SL.clean_logo_url('"' + LINK + '"') == LINK
assert SL.clean_logo_url("https://media.discordapp.net/attachments/1/2/a.png?ex=1") != ""
for bad in ("", None, "   ", "http://cdn.discordapp.com/attachments/1/2/a.png", "https://evil.example/attachments/1/2/a.png",
            "https://cdn.discordapp.com.evil.example/attachments/1/2/a.png", "https://cdn.discordapp.com@evil.example/attachments/1/2/a.png",
            "https://user:pw@cdn.discordapp.com/attachments/1/2/a.png", "https://cdn.discordapp.com:8443/attachments/1/2/a.png",
            "https://cdn.discordapp.com/avatars/1/a.png", "javascript:alert(1)", "//cdn.discordapp.com/attachments/1/2/a.png",
            "https://cdn.discordapp.com/attachments/1/2/" + "a" * 2100):
    assert SL.clean_logo_url(bad) == "", bad
print("links OK")

# ---- the same picture keeps the same fingerprint when Discord signs the link again ----
assert SL.fingerprint(LINK) == SL.fingerprint(RESIGNED) != SL.fingerprint(OTHER)

# ---- real picture bytes only (an SVG can carry a script) ----
assert SL.sniff(PNG) == "image/png" and SL.sniff(b"\xff\xd8\xff\xe0" + b"0" * 9) == "image/jpeg"
assert SL.sniff(b"GIF89a" + b"0" * 9) == "image/gif" and SL.sniff(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
for bad in (b"", b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", b"<html></html>", b"\x00" * 20):
    assert SL.sniff(bad) == "", bad
print("picture check OK")

# ---- fetch: only a 200, small answer is taken; a redirect is never followed ----
import requests
class Resp:
    def __init__(s, code=200, parts=(PNG,)): s.status_code = code; s.parts = parts; s.closed = False
    def iter_content(s, n):
        for p in s.parts: yield p
    def close(s): s.closed = True
seen = {}
def fake_get(url, **kw):
    seen.update(kw, url=url); return seen["resp"]
requests.get = fake_get
seen["resp"] = Resp(); assert SL.fetch(LINK) == PNG and seen["allow_redirects"] is False and seen["timeout"] <= 6 and seen["resp"].closed
for code in (302, 403, 404):
    seen["resp"] = Resp(code)
    try: SL.fetch(LINK); raise AssertionError("should refuse")
    except ValueError as e: assert str(code) in str(e)
seen["resp"] = Resp(200, (b"x" * 1_000_000, b"x" * 600_000))
try: SL.fetch(LINK); raise AssertionError("should refuse")
except ValueError as e: assert "1.5 MB" in str(e)
assert seen["resp"].closed
print("fetch OK")

# ---- one fetch, then a saved copy: the picture survives the link running out ----
db = mongomock.MongoClient().db["settings"]
calls = []
def good(url): calls.append(url); return PNG
clock = [1000.0]; now = lambda: clock[0]
SL.reset_cache()
data, kind, fp = SL.get_logo(db, LINK, good, now); assert data == PNG and kind == "image/png" and len(calls) == 1
assert db.find_one({"_id": "site_logo"})["fp"] == fp
SL.get_logo(db, LINK, good, now); assert len(calls) == 1                       # from memory
SL.reset_cache()                                                                 # a new server process
def dead(url): raise AssertionError("Discord must not be asked again")
assert SL.get_logo(db, RESIGNED, dead, now)[0] == PNG                            # copy from the database, expired or re-signed link alike
SL.reset_cache(); assert SL.get_logo(db, LINK, dead, now)[0] == PNG
print("saved copy OK")

# ---- a different picture is fetched; a failure is not hammered; junk is refused ----
SL.reset_cache(); calls.clear()
assert SL.get_logo(db, OTHER, good, now)[2] == SL.fingerprint(OTHER) and len(calls) == 1
db2 = mongomock.MongoClient().db["settings"]; SL.reset_cache(); n = []
def down(url): n.append(1); raise ValueError("Discord answered 403")
assert SL.get_logo(db2, LINK, down, now) is None and len(n) == 1
assert SL.get_logo(db2, LINK, down, now) is None and len(n) == 1                 # not again straight away
clock[0] += SL.RETRY_AFTER + 1
assert SL.get_logo(db2, LINK, good, now)[0] == PNG                               # later it works
db3 = mongomock.MongoClient().db["settings"]; SL.reset_cache()
assert SL.get_logo(db3, LINK, lambda u: b"<svg><script>alert(1)</script></svg>", now) is None and db3.find_one({"_id": "site_logo"}) is None
assert SL.get_logo(db3, "https://evil.example/a.png", good, now) is None and SL.get_logo(None, "", good, now) is None
print("failures OK")

# ---- the website: route, caching, lock screen, the island and the tab icon ----
import keep_alive as K
K.db_settings = mongomock.MongoClient().db["settings"]; SL.reset_cache()
fetched = []
SL.fetch = lambda url: (fetched.append(url), PNG)[1]
app = K.app; app.config["TESTING"] = True
def home(c): return c.get("/").get_data(as_text=True)

c = app.test_client()
assert c.get("/brand/logo").status_code == 404                                   # LOGO not set
h = home(c); assert '<img src="/brand/logo' not in h and 'rel="icon"' not in h and 'class="shell-logo">' in h

os.environ["LOGO"] = LINK; SL.reset_cache()
h = home(c)
assert 'class="shell-logo has-img"><img src="/brand/logo?v=' + SL.fingerprint(LINK) in h, h[h.find("shell-logo") - 60: h.find("shell-logo") + 400]
assert '<link rel="icon" href="/brand/logo?v=' in h and 'apple-touch-icon' in h
assert "onerror=" in h and "p.textContent=" in h                                 # falls back to the text mark if the picture cannot load
r = c.get("/brand/logo?v=x"); assert r.status_code == 200 and r.mimetype == "image/png" and r.data == PNG
assert r.headers["ETag"] == '"' + SL.fingerprint(LINK) + '"' and "max-age=86400" in r.headers["Cache-Control"]
assert r.headers["X-Content-Type-Options"] == "nosniff" and "default-src 'none'" in r.headers["Content-Security-Policy"]
assert c.get("/brand/logo", headers={"If-None-Match": r.headers["ETag"]}).status_code == 304
assert len(fetched) == 1, fetched                                                # Discord was asked once for all of that

# the lock screen must still show the logo
K.db_settings.update_one({"_id": "maintenance"}, {"$set": {"on": True, "message": "Back soon"}}, upsert=True); K._MAINT["at"] = 0
assert c.get("/").status_code == 503 and c.get("/brand/logo").status_code == 200
K.db_settings.update_one({"_id": "maintenance"}, {"$set": {"on": False}}); K._MAINT["at"] = 0

# a link that is not Discord's is ignored completely
os.environ["LOGO"] = "https://evil.example/attachments/1/2/a.png"; SL.reset_cache()
assert c.get("/brand/logo").status_code == 404 and '<img src="/brand/logo' not in home(c)
os.environ["LOGO"] = LINK; SL.reset_cache(); K.db_settings.delete_many({"_id": "site_logo"})
SL.fetch = lambda url: (_ for _ in ()).throw(ValueError("Discord answered 403"))
assert c.get("/brand/logo").status_code == 404                                   # unreadable now, and no copy: the page falls back to the text mark
print("website OK")
print("SITE LOGO TESTS PASSED")

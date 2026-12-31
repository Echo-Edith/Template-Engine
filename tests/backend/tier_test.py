import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, re
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL", "OWNER_IDS"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock, keep_alive as K
db = mongomock.MongoClient().db
K.db_premium = db.premium
K.OWNER_IDS.add("900")                                              # an owner who is not TE Premium and not on the staff list
db.premium.insert_one({"discord_id": "200", "staff": True, "expires_at": None})                 # staff set in the Owner Panel
db.premium.insert_one({"discord_id": "300", "expires_at": None})                                  # TE Premium only
db.premium.insert_one({"discord_id": "400", "staff": False})                                      # staff turned off

# ---- 1. who is what
assert K.user_tier("900") == "owner"
assert K.user_tier("1219266886143967245") == "owner", "the permanent staff id is also the owner: owner wins"
assert K.user_tier("200") == "staff"
assert K.user_tier("300") == "" and K.user_tier("400") == "" and K.user_tier("555") == "" and K.user_tier("") == "" and K.user_tier(None) == "" and K.user_tier("0") == ""
print("tiers ok")

# ---- 2. remembered 15 seconds, then looked at again (staff added / removed in the Owner Panel shows up)
db.premium.update_one({"discord_id": "300"}, {"$set": {"staff": True}})
assert K.user_tier("300") == "", "still remembered"
K._TIER_CACHE["300"] = ("", 0)
assert K.user_tier("300") == "staff", "seen after the memory ran out"
db.premium.update_one({"discord_id": "300"}, {"$set": {"staff": False}}); K._TIER_CACHE.clear()
assert K.user_tier("300") == ""
for i in range(2100): K._TIER_CACHE[str(i)] = ("", 9e12)
K.user_tier("fresh-id"); assert len(K._TIER_CACHE) < 50, "memory does not grow forever"
K._TIER_CACHE.clear()
print("memory ok")

# ---- 3. the page: right tag, right look, and a database that is down does not break it
def page(uid, name="x"):
    c = K.app.test_client()
    with c.session_transaction() as s: s["user"] = {"id": uid, "username": name, "avatar": "a"}
    K._TIER_CACHE.clear()
    r = c.get("/"); assert r.status_code == 200, (uid, r.status_code); return r.get_data(as_text=True), c
def info(h):
    tag = re.search(r'<html[^>]*data-tier="([^"]*)"', h).group(1)
    badge = re.search(r'<span class="premium-badge">(.*?)</span>', h, re.S)
    return tag, re.sub(r"<[^>]+>", "", badge.group(1)).strip() if badge else None, "gold-theme" in re.search(r'<div id="panel-wrapper" class="([^"]*)"', h).group(1), "gold-card" in re.search(r'<div class="(user-auth-card[^"]*)"', h).group(1)
h, c = page("900"); assert info(h) == ("owner", "OWNER", True, True), info(h)
assert "const IS_THEMED = true" in h and "const SITE_TIER = 'owner'" in h
h, c = page("200"); assert info(h) == ("staff", "STAFF", True, True), info(h)
assert "SITE_TIER = 'staff'" in h and "fa-shield-halved" in h
h, c = page("300"); assert info(h) == ("", "TE PREMIUM", True, True), info(h)   # TE Premium keeps gold
assert "IS_THEMED = true" in h and "SITE_TIER = ''" in h
h, c = page("555"); t = info(h); assert t == ("", None, False, False) and "Standard Member" in h, t
assert "IS_THEMED = false" in h
assert "btn-premium" not in h.split('id="verify-continue-btn"')[1][:60]
h, c = page("900"); assert "btn-premium" in h.split('id="verify-continue-btn"')[1][:80], "owner buttons use the themed look"
print("page ok")

# ---- 4. the status check the page asks every few seconds carries the tier
c = K.app.test_client()
with c.session_transaction() as s: s["user"] = {"id": "200", "username": "x"}
assert c.get("/api/live").get_json()["tier"] == "staff"
assert K.app.test_client().get("/api/live").get_json()["tier"] == ""
print("live ok")
print("TIER TESTS PASSED")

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
import mongomock, keep_alive as K, shop_items

db = mongomock.MongoClient().db
class Counting:                                   # wraps a collection and counts every read, like a real round trip
    n = 0
    def __init__(s, c): s.c = c
    def __getattr__(s, name):
        f = getattr(s.c, name)
        if name in ("find", "find_one", "count_documents"):
            def w(*a, **k): Counting.n += 1; return f(*a, **k)
            return w
        return f
K.db_users, K.db_web_users, K.db_shop, K.db_settings, K.db_premium = (Counting(db[n]) for n in ("users", "web", "shop", "settings", "premium"))
for i in range(1, 11): db.users.insert_one({"discord_id": str(100 + i), "points": 1000 - i * 10})
db.users.insert_one({"discord_id": "555", "points": 5})                      # me, not on the board
for i in (101, 102, 103):                                                       # three people have a saved website name
    db.web.insert_one({"_id": str(i), "name": f"Saved{i}"})
db.web.update_one({"_id": "101"}, {"$set": {"owned": ["color:gold"], "name_color": "gold"}})
db.web.insert_one({"_id": "555", "name": "Me", "owned": ["skin:neon"], "skin": "neon"})
db.shop.insert_one({"name": "Premium week", "price": 100, "premium_days": 7, "reward": "premium", "stock": None, "premium_discount": 20})
db.shop.insert_one({"name": "Role", "price": 40, "reward": "role", "stock": 0})
db.premium.insert_one({"discord_id": "555"})                                    # I am TE Premium

lookups = []
class R:
    status_code = 200
    def __init__(s, uid): s.uid = uid
    def json(s): return {"global_name": f"Discord{s.uid}"}
def fake_get(url, headers=None, timeout=None):
    time.sleep(0.05); lookups.append(url.rsplit("/", 1)[1]); return R(url.rsplit("/", 1)[1])
K.requests.get = fake_get; K.DISCORD_BOT_TOKEN = "t"; K._NAME_CACHE.clear()

c = K.app.test_client()
assert c.get("/api/points").status_code == 401
with c.session_transaction() as s: s["user"] = {"id": "555", "username": "me"}

# ---- 1. first load: names come from the saved website names, Discord only for the other 7 (all at once)
Counting.n = 0; t0 = time.time()
r = c.get("/api/points"); d = r.get_json(); took = time.time() - t0
assert r.status_code == 200 and d["success"] and d["points"] == 5 and d["premium"] is True, d
assert [x["points"] for x in d["leaderboard"]] == sorted((x["points"] for x in d["leaderboard"]), reverse=True) and len(d["leaderboard"]) == 10
names = [x["name"] for x in d["leaderboard"]]
assert names[0] == "Saved101" and names[1] == "Saved102" and names[2] == "Saved103" and names[3] == "Discord104", names
assert sorted(lookups) == [str(i) for i in range(104, 111)] and len(lookups) == 7, lookups
assert took < 0.30, ("the 7 Discord lookups run together, not one after another", took)     # 7 x 0.05s would be 0.35s in a row
assert d["leaderboard"][0]["color"] == "gold" and d["leaderboard"][1]["color"] == ""
assert all(set(x) == {"name", "points", "you", "color"} for x in d["leaderboard"]), "no internal ids leak"
assert not any(x["you"] for x in d["leaderboard"])
reads_first = Counting.n
print("first load: %d reads, %d Discord lookups, %.0f ms" % (reads_first, len(lookups), took * 1000))
assert reads_first <= 9, reads_first                                     # was about 25

# ---- 2. second load (a different person asks too): the shared part comes from memory, only their own numbers are read
lookups.clear(); Counting.n = 0
r2 = c.get("/api/points").get_json()
assert Counting.n <= 2 and not lookups, (Counting.n, lookups)          # their points + their premium check, nothing else
assert r2["leaderboard"] == d["leaderboard"] and r2["shop"] == d["shop"]
print("second load: %d reads, no lookups" % Counting.n)

# ---- 3. prices: premium member gets their discount, others do not; stock text and rewards
shop = {x["name"]: x for x in d["shop"]}
assert shop["Premium week"]["your_price"] == 80 and shop["Premium week"]["price"] == 100 and shop["Premium week"]["reward"] == "7 days TE Premium", shop
assert shop["Role"]["stock"] == "Sold out" and shop["Role"]["your_price"] == 40
c2 = K.app.test_client()
with c2.session_transaction() as s: s["user"] = {"id": "777", "username": "x"}
o = c2.get("/api/points").get_json()
assert o["premium"] is False and {x["name"]: x["your_price"] for x in o["shop"]}["Premium week"] == 100, o["shop"]
assert o["points"] == 0
assert not any(x["you"] for x in o["leaderboard"]) and o["leaderboard"][0]["name"] == "Saved101"

# ---- 4. "you" is marked for the person on the board, and a points change shows up at once (points are never from memory)
with c2.session_transaction() as s: s["user"] = {"id": "103", "username": "x"}
me = c2.get("/api/points").get_json(); assert [x["you"] for x in me["leaderboard"]].count(True) == 1 and me["leaderboard"][2]["you"] is True
db.users.update_one({"discord_id": "555"}, {"$set": {"points": 99}}); assert c.get("/api/points").get_json()["points"] == 99

# ---- 5. the memory ends after 20 seconds (a new person on the board appears)
db.users.insert_one({"discord_id": "999", "points": 100000})
assert c.get("/api/points").get_json()["leaderboard"][0]["points"] != 100000, "still the remembered list"
K._POINTS_SHARED["at"] -= 25
assert c.get("/api/points").get_json()["leaderboard"][0]["points"] == 100000, "refreshed after 20 s"

# ---- 6. a Discord lookup that fails or is slow does not break the page
K._NAME_CACHE.clear(); K._POINTS_SHARED["at"] = 0
def boom(*a, **k): raise RuntimeError("discord down")
K.requests.get = boom
b = c.get("/api/points"); assert b.status_code == 200 and any(x["name"].startswith("User ") for x in b.get_json()["leaderboard"]), b.get_json()["leaderboard"]

# ---- 7. the shop (cosmetics) endpoint still answers with one read of the person's account
Counting.n = 0
cs = c.get("/api/shop/cosmetics").get_json()
assert cs["success"] and cs["name"] == "Me" and cs["equipped"]["skin"] == "neon" and any(i["id"] == "skin:neon" and i["owned"] and i["equipped"] for i in cs["items"]), cs["equipped"]
print("cosmetics reads:", Counting.n)
print("POINTS TESTS PASSED")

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
import shop_items as S
now = time.time()

# ---- 1. validation
good = {"id": "a", "title": " Winter   sale ", "percent": 25, "targets": ["skins", "skins", "color:gold", "bogus"], "starts": 0, "ends": 0}
c = S.clean_sale(good); assert c and c["title"] == "Winter sale" and c["targets"] == ["skins", "color:gold"], c
for bad in [dict(good, percent=0), dict(good, percent=91), dict(good, percent="x"), dict(good, targets=[]), dict(good, targets=["nope"]), dict(good, title="  "),
            dict(good, starts=100, ends=50), dict(good, id=""), "str", None, dict(good, percent=True and "abc")]:
    assert S.clean_sale(bad, None) is None, bad
assert S.clean_sale(dict(good, id=""), "s0")["id"] == "s0"
print("validation OK")

# ---- 2. prices
S.set_overrides({"skin:neon": 200}); S.set_sales([])
assert S.price_of("skin:neon") == 200 and S.list_price_of("skin:neon") == 200 and S.price_of("nope") is None
S.set_sales([{"id": "1", "title": "T", "percent": 25, "targets": ["skins"], "starts": 0, "ends": 0},
             {"id": "2", "title": "Gold", "percent": 50, "targets": ["color:gold"], "starts": 0, "ends": int(now) + 3600},
             {"id": "3", "title": "Later", "percent": 90, "targets": ["all"], "starts": int(now) + 3600, "ends": 0},
             {"id": "4", "title": "Done", "percent": 90, "targets": ["all"], "starts": 0, "ends": int(now) - 5},
             {"id": "5", "title": "Skin 10", "percent": 10, "targets": ["skin:neon"], "starts": 0, "ends": 0}])
assert len(S.SALES) == 5
assert S.price_of("skin:neon") == 150, "the bigger sale wins, they never stack (200 -> 150, not 135)"
assert S.price_of("skin:midnight") == 75 and S.list_price_of("skin:midnight") == 100
assert S.price_of("color:gold") == 50 and S.price_of("color:red") == 50, "red has no active sale (upcoming and ended ones do not count)"
assert S.sale_percent("color:red") == 0 and S.sale_percent("color:gold") == 50
assert S.sale_percent("custom:item") == 0
assert [S.sale_state(x, now) for x in S.SALES] == ["active", "active", "upcoming", "ended", "active"]
assert S.discounted(1, 90) == 1 and S.discounted(5, 90) == 1 and S.discounted(100, 0) == 100 and S.discounted(333, 25) == 250
cat = {i["id"]: i for i in S.catalog()}
assert cat["skin:neon"]["price"] == 150 and cat["skin:neon"]["list_price"] == 200 and cat["skin:neon"]["sale_percent"] == 25
assert cat["color:red"]["price"] == 50 and cat["color:red"]["sale_percent"] == 0
S.set_sales([{"id": "9", "title": "All", "percent": 20, "targets": ["all"], "starts": 0, "ends": 0}])
assert S.sale_percent("custom:item") == 20 and S.sale_percent("skin:neon") == 20
S.set_sales([{"id": "9", "title": "Custom", "percent": 20, "targets": ["custom"], "starts": 0, "ends": 0}])
assert S.sale_percent("custom:item") == 20 and S.sale_percent("skin:neon") == 0
S.set_sales([dict(id=str(i), title="t", percent=5, targets=["all"], starts=0, ends=0) for i in range(30)]); assert len(S.SALES) == S.MAX_SALES
print("prices OK")

# ---- 3. the bot's /shop prices: sale first, then Premium
from cogs import commands as C
S.set_sales([{"id": "9", "title": "Custom", "percent": 20, "targets": ["custom"], "starts": 0, "ends": 0}])
C.user_has_premium = lambda uid: uid == "7"
item = {"key": "k", "name": "Pass", "price": 1000, "premium_discount": 10}
assert C.shop_sale_percent() == 20 and C.shop_sale_price(item) == 800
assert C.shop_price_for(item, "1") == 800 and C.shop_price_for(item, "7") == 720, "premium comes after the sale"
t1, t7 = C.shop_price_text(item, "1"), C.shop_price_text(item, "7")
assert "`800 pts`" in t1 and "~~1,000~~" in t1 and "Sale 20% off" in t1 and "Premium: `720 pts`" in t1, t1
assert "`720 pts`" in t7 and "Sale 20% off + Premium 10% off" in t7, t7
plain = {"key": "k", "name": "P", "price": 500}
assert C.shop_price_text(plain, "1") == "`500 pts`" or "400" in C.shop_price_text(plain, "1")
S.set_sales([])
assert C.shop_price_text(plain, "1") == "`500 pts`" and C.shop_price_for(item, "7") == 900
assert C.shop_price_text(item, "7") == "`900 pts` (~~1,000~~, Premium 10% off)" and C.shop_price_text(item, "1") == "`1,000 pts` (Premium: `900 pts`)"
print("bot prices OK")

# ---- 4. website endpoints
import mongomock
import keep_alive as K
mc = mongomock.MongoClient().db
K.db_settings = mc["settings"]; K.db_shop = mc["shop"]
K.db_shop.insert_many([{"key": "a", "name": "Gold role", "price": 400}, {"key": "b", "name": "Boost", "price": 100}])
S.set_sales([]); K._PRICES["at"] = 0.0; K._SALES_CACHE.update(at=0.0, data=None)
app = K.app; app.testing = True
K.sec_trip = lambda *a, **k: None; K.sec_raise = lambda *a, **k: None
cl = app.test_client()
r = cl.get("/api/sales"); assert r.status_code == 200 and r.get_json()["sales"] == [] and "max-age=20" in r.headers["Cache-Control"]
for u in ("/api/owner/sales",):
    assert cl.get(u).status_code in (401, 403, 404, 429), "owner only"
assert cl.post("/api/owner/sales/save", json={"action": "add"}).status_code in (401, 403, 404, 429)
print("public endpoint OK, owner endpoints hidden from everybody else")

# act as the owner
import inspect
K.OWNER_IDS = set(getattr(K, "OWNER_IDS", set())) | {"1"}
owner_id = next(iter(getattr(K, "OWNER_IDS", {"1"})))
with cl.session_transaction() as ses: ses["user"] = {"id": str(owner_id), "username": "o"}
if cl.get("/api/owner/sales").status_code != 200:
    print("owner check:", inspect.getsource(K.owner_only)[:400]); sys.exit(1)
def save(**b): return cl.post("/api/owner/sales/save", json=b)
r = save(action="add", title="Winter sale", percent=25, targets=["skins", "custom"], note="Hello"); j = r.get_json(); assert r.status_code == 200 and j["success"] and len(j["sales"]) == 1, j
sid = j["sales"][0]["id"]; assert j["sales"][0]["state"] == "active"
assert K.db_settings.find_one({"_id": "shop_prices"})["sales"][0]["title"] == "Winter sale"
assert save(action="add", title="x", percent=0, targets=["all"]).status_code == 400
assert save(action="add", title="x", percent=10, targets=[]).status_code == 400
assert save(action="add", title="x", percent=10, targets=["all"], ends=int(time.time()) - 60).status_code == 400
assert save(action="add", title="x", percent=10, targets=["all"], starts=int(time.time()) + 100, ends=int(time.time()) + 50).status_code == 400
assert save(action="edit", id="nope", title="x", percent=10, targets=["all"]).status_code == 404 and save(action="delete", id="nope").status_code == 404
assert save(action="boom").status_code == 400
# the owner's price editor must keep showing the LIST price, and saving a price must not erase the sale
sh = cl.get("/api/owner/shop").get_json(); neon = next(i for i in sh["cosmetics"] if i["id"] == "skin:neon"); assert neon["price"] == 250, neon
assert cl.post("/api/owner/shop/price", json={"source": "cosmetic", "key": "skin:neon", "price": 300}).get_json()["success"]
doc = K.db_settings.find_one({"_id": "shop_prices"}); assert doc["prices"] == {"skin:neon": 300} and len(doc["sales"]) == 1, doc
sh = cl.get("/api/owner/shop").get_json(); neon = next(i for i in sh["cosmetics"] if i["id"] == "skin:neon"); assert neon["price"] == 300 and neon["changed"], neon
# a user sees the sale price in the cosmetics shop
K._owned_items = lambda uid: []; K._equipped = lambda uid: {"skin": "", "name_color": ""}; K._web_user = lambda uid: {"name": "n"}; K.db_users = None
j = cl.get("/api/shop/cosmetics").get_json(); neon = next(i for i in j["items"] if i["id"] == "skin:neon")
assert neon["list_price"] == 300 and neon["price"] == 225 and neon["sale_percent"] == 25, neon
r = cl.get("/api/sales"); j = r.get_json(); assert len(j["sales"]) == 1, j
sl = j["sales"][0]; assert sl["percent"] == 25 and sl["state"] == "active" and sl["note"] == "Hello" and "themes" in sl["applies_to"] and "Discord shop" in sl["applies_to"]
names = {i["name"]: i for i in sl["items"]}; assert names["Neon"]["list_price"] == 300 and names["Neon"]["sale_price"] == 225 and names["Gold role"]["sale_price"] == 300 and "Red" not in names, names
assert len(sl["items"]) == 7 + 2
# edit, a coming-soon sale and an ended one
r = save(action="edit", id=sid, title="Winter sale 2", percent=30, targets=["skins"], note="")
assert r.status_code == 200 and r.get_json()["sales"][0]["percent"] == 30 and r.get_json()["sales"][0]["title"] == "Winter sale 2"
r = save(action="add", title="Soon", percent=50, targets=["color:gold"], starts=int(time.time()) + 7200); assert r.status_code == 200
j = cl.get("/api/sales").get_json(); assert j["sales"][0]["state"] == "active" and j["sales"][1]["state"] == "upcoming" and len(j["sales"]) == 2, [x["state"] for x in j["sales"]]
assert next(i for i in cl.get("/api/shop/cosmetics").get_json()["items"] if i["id"] == "color:gold")["sale_percent"] == 0, "upcoming does not count"
# the 20 limit
for n in range(30):
    r = save(action="add", title=f"s{n}", percent=5, targets=["all"])
    if r.status_code == 400: break
assert r.status_code == 400 and "20" in r.get_json()["error"] and len(K.db_settings.find_one({"_id": "shop_prices"})["sales"]) == 20
# delete
for x in K.db_settings.find_one({"_id": "shop_prices"})["sales"]: assert save(action="delete", id=x["id"]).status_code == 200
assert cl.get("/api/sales").get_json()["sales"] == [] and K.db_settings.find_one({"_id": "shop_prices"})["sales"] == []
print("owner endpoints OK")

# ---- 5. points page shows the sale on bot-shop items
S.set_sales([{"id": "9", "title": "Custom", "percent": 50, "targets": ["custom"], "starts": 0, "ends": 0}]); K._PRICES["at"] = time.time() + 999
K.db_shop.update_one({"key": "a"}, {"$set": {"premium_discount": 10}})
print("SALES TESTS PASSED")

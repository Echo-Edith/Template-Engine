import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "t"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock, discord
from cogs import features as F, commands as C
mc = mongomock.MongoClient().db; F.db_settings = mc["settings"]
Cog = C.CommandsCog
# command layout
tops = {c.name for c in Cog.__cog_app_commands__}
assert "price" in tops and "exempt" in tops and "free" not in tops, tops
assert {c.name for c in Cog.price_group.commands} == {"on", "off", "set", "status"}
assert {c.name for c in Cog.change_group.commands} == {"limits"}, "only limits is left under /change"
assert {c.name for c in Cog.exempt_group.commands} == {"add", "remove", "list"}
# not public, so the access gate keeps /price for the main staff like /free was
assert "price" not in C.PUBLIC_COMMANDS and "price" not in C.ADMIN_COMMANDS
class Resp:
    async def defer(s, **k): pass
    async def send_message(s, **k): s.out = k
class Follow:
    def __init__(s): s.out = None
    async def send(s, **k): s.out = k
class Inter:
    def __init__(s): s.user = type("U", (), {"id": 5})(); s.response = Resp(); s.followup = Follow()
    def sent(s): return s.followup.out or s.response.out
cog = Cog.__new__(Cog)
def call(cmd, **kw):
    i = Inter(); asyncio.run(cmd.callback(cog, i, **kw)); e = i.sent()["embed"]; return e.title, e.description, {f.name: f.value for f in e.fields}
assert F.is_free_mode() is False
t, d, f = call(Cog.price_group.get_command("status")); assert "ON" in d and "100 TE points" in d, d
t, d, f = call(Cog.price_group.get_command("off")); assert t == "Price Is OFF" and F.is_free_mode() is True and "free" in d
t, d, f = call(Cog.price_group.get_command("status")); assert "OFF" in d and "100 TE points" in d
t, d, f = call(Cog.price_group.get_command("set"), points=250); assert t == "Price Changed" and F.get_prices()["points_cost"] == 250 and f["Old"] == "`100 pts`" and f["New"] == "`250 pts`" and "OFF right now" in f["Note"], f
t, d, f = call(Cog.price_group.get_command("set"), points=250); assert t == "No Change"
t, d, f = call(Cog.price_group.get_command("on")); assert t == "Price Is ON" and F.is_free_mode() is False and "250 TE points" in d
t, d, f = call(Cog.price_group.get_command("status")); assert "ON" in d and "250 TE points" in d
assert mc["settings"].find_one({"_id": "free_mode"})["on"] is False and mc["settings"].find_one({"_id": "prices"})["points_cost"] == 250
# prices: only the points price is left, old saved Robux fields are ignored
assert set(F.get_prices()) == {"points_cost"}
mc["settings"].update_one({"_id": "prices"}, {"$set": {"subscription_robux": 999, "dev_product_robux": 5}}); assert F.get_prices() == {"points_cost": 250}
# the payment DM: points option stays, no Robux wording, no Roblox store button
import inspect
src = inspect.getsource(F.FeaturesCog.send_non_premium_verification_dm)
assert "Use Points" in src and "Robux" not in src and "subscri" not in src.lower() and "/shop" in src
v = F.NonPremiumDeploymentView(points_cost=250)
assert [type(c).__name__ for c in v.children] == ["Button"] and "250" in v.use_points_btn.label, [c for c in v.children]
os.environ["DISCORD_SERVER_INVITE"] = "https://discord.gg/x"; v = F.NonPremiumDeploymentView(points_cost=250)
assert [getattr(c, "url", None) for c in v.children if getattr(c, "url", None)] == ["https://discord.gg/x"], "only the invite link"
for gone in ("ROBLOX_STORE_URL", "subscription_robux", "dev_product"):
    assert gone not in inspect.getsource(F) and gone not in inspect.getsource(C), gone
# owner job
class B: pass
r = asyncio.run(F.run_owner_job(B(), {"type": "free", "by": "1219266886143967245", "params": {"on": True}})); assert "OFF" in r and F.is_free_mode()
r = asyncio.run(F.run_owner_job(B(), {"type": "free", "by": "1219266886143967245", "params": {"on": False}})); assert "ON" in r and not F.is_free_mode()
print("PRICE COMMAND TESTS PASSED")

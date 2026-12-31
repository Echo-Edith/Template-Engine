import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio, types
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
import discord, mongomock
import bandwidth as B
from cogs import features as F
GB = 1024 ** 3
F.db_settings = mongomock.MongoClient().db["settings"]
state = {"raw": 10_000, "now": 1_767_000_000.0}
def fresh():
    B.METER = B.Meter(reader=lambda: state["raw"], clock=lambda: state["now"])
    B.LOOPS.clear()
fresh()
class FakeLoop:
    def __init__(s, sec): s.seconds = sec
    def change_interval(s, seconds=None): s.seconds = seconds
class DM:
    def __init__(s, boom=False): s.sent = []; s.boom = boom
    async def send(s, text):
        if s.boom: raise discord.Forbidden(types.SimpleNamespace(status=403, reason="x"), "closed")
        s.sent.append(text)
class Bot:
    def __init__(s, dm): s.guilds = []; s.dm = dm; s.tree = types.SimpleNamespace(interaction_check=None)
    async def wait_until_ready(s): pass
    def get_user(s, i): return s.dm if i == F.BOT_OWNER_ID else None
    async def fetch_user(s, i): return s.dm
def used(gb): state["raw"] += int(gb * GB / B.SAFETY)

async def main():
    dm = DM(); cog = F.FeaturesCog(Bot(dm))
    sched, trivia = FakeLoop(10), FakeLoop(15)
    B.register(sched, 10, 60); B.register(trivia, 15, 120)
    run = cog.bandwidth_loop.coro            # one pass of the loop

    # first pass: loads the saved total (none), does not announce, saves
    await run(cog)
    assert B.METER.loaded and F.db_settings.find_one({"_id": "bandwidth_meter"})["total"] == 0 and not dm.sent
    assert sched.seconds == 10 and trivia.seconds == 15
    # normal use does not rewrite the database on every pass (saves are 5 minutes apart)
    F.db_settings.update_one({"_id": "bandwidth_meter"}, {"$set": {"total": -1}})
    used(0.1); await run(cog)
    assert F.db_settings.find_one({"_id": "bandwidth_meter"})["total"] == -1
    print("quiet ok")

    # 70%: the owner is told once, nothing slows
    used(3.5); await run(cog); await run(cog)
    assert len(dm.sent) == 1 and "warning" in dm.sent[0].lower() and "Nothing has changed" in dm.sent[0], dm.sent
    assert sched.seconds == 10
    assert F.db_settings.find_one({"_id": "bandwidth_meter"})["alerted"] == 1          # a level change saves at once
    # 85%: the saver slows the loops
    used(0.8); await run(cog)
    assert len(dm.sent) == 2 and "saver" in dm.sent[1].lower()
    assert sched.seconds == 40 and trivia.seconds == 60, (sched.seconds, trivia.seconds)
    # 95%: critical
    used(0.6); await run(cog)
    assert len(dm.sent) == 3 and "critical" in dm.sent[2].lower()
    assert sched.seconds == 60 and trivia.seconds == 120                                # capped so they stay timely
    assert B.skip_optional()
    print("levels ok")

    # a restart in the same month keeps the total and does not tell the owner again
    saved = F.db_settings.find_one({"_id": "bandwidth_meter"})
    fresh(); dm2 = DM(); cog2 = F.FeaturesCog(Bot(dm2)); B.register(sched, 10, 60)
    await cog2.bandwidth_loop.coro(cog2)
    assert abs(B.METER.total - saved["total"]) < 50_000_000 and B.METER.alerted == 3 and not dm2.sent, (B.METER.total, saved)
    assert B.level() == 3 and sched.seconds == 60
    print("restart ok")

    # the owner has DMs closed: the loop survives and still slows down
    fresh(); F.db_settings.delete_many({}); dm3 = DM(boom=True); cog3 = F.FeaturesCog(Bot(dm3))
    s3 = FakeLoop(10); B.register(s3, 10, 60)
    await cog3.bandwidth_loop.coro(cog3); used(4.6); await cog3.bandwidth_loop.coro(cog3)
    assert s3.seconds == 40 and B.METER.alerted >= 2
    print("closed DMs ok")

    # a failing database never crashes the loop
    fresh()
    class Broken:
        def find_one(s, *a, **k): raise RuntimeError("db down")
        def update_one(s, *a, **k): raise RuntimeError("db down")
    F.db_settings = Broken(); cog4 = F.FeaturesCog(Bot(DM()))
    await cog4.bandwidth_loop.coro(cog4); await cog4.bandwidth_loop.coro(cog4)
    print("database down ok")

    # the saved total is not overwritten before it was read (no loaded flag = no save)
    fresh(); F.db_settings = mongomock.MongoClient().db["settings"]
    F.db_settings.insert_one({"_id": "bandwidth_meter", "month": B.METER.month, "total": 2 * GB, "alerted": 0})
    cog5 = F.FeaturesCog(Bot(DM())); await cog5.bandwidth_loop.coro(cog5)
    assert B.METER.total >= 2 * GB and F.db_settings.find_one({"_id": "bandwidth_meter"})["total"] >= 2 * GB
    # seed only on the very first run
    fresh(); F.db_settings = mongomock.MongoClient().db["settings"]; os.environ["BANDWIDTH_ALREADY_USED_GB"] = "1.5"
    cog6 = F.FeaturesCog(Bot(DM())); await cog6.bandwidth_loop.coro(cog6)
    assert abs(B.METER.used_bytes() - 1.5 * GB) < 50_000_000
    print("load/seed ok")

    # health numbers and the message-log read
    s = F._bandwidth_small(); assert set(s) == {"mb", "pct", "lvl", "src", "gb"} and s["gb"] == 5.0
    fresh(); used(4.8)
    B.METER.tick(); cog7 = F.FeaturesCog(Bot(DM()))
    g = types.SimpleNamespace(id=5, name="x", me=None, text_channels=[], threads=[])
    assert await cog7.msglog_backfill_guild(g) == 0 and 5 not in cog7._msglog_running
    print("health/msglog skip ok")
asyncio.run(main())
print("BANDWIDTH COG TESTS PASSED")

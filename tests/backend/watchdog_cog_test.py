import os, sys, io, pathlib, asyncio, types, contextlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
import discord, mongomock
from discord.ext import tasks, commands
from cogs import features as F
import bandwidth as B
F.db_settings = mongomock.MongoClient().db["settings"]

class Other(commands.Cog):
    def __init__(self): self.n = 0
    @tasks.loop(seconds=0.02)
    async def fragile(self):
        self.n += 1
        if self.n == 1: raise RuntimeError("db hiccup")

class Bot:
    def __init__(s): s.cogs = {}; s.guilds = []; s.tree = types.SimpleNamespace(interaction_check=None)
    async def wait_until_ready(s): pass
    def get_user(s, i): return None
    async def fetch_user(s, i): raise RuntimeError("no dm")

async def main():
    bot = Bot(); cog = F.FeaturesCog(bot); other = Other(); bot.cogs = {"FeaturesCog": cog, "Other": other}
    errbuf = io.StringIO(); out = io.StringIO()
    with contextlib.redirect_stderr(errbuf), contextlib.redirect_stdout(out):
        other.fragile.start(); await asyncio.sleep(0.1)
        assert other.fragile.failed() and not other.fragile.is_running()
        await cog.watchdog_loop.coro(cog)                      # one pass of the loop
        await asyncio.sleep(0.1)
        assert other.fragile.is_running() and other.n > 1
        other.fragile.cancel()
        # the watchdog's pass never raises, even when looking at the tasks goes wrong
        cog.watch.check = lambda loops: (_ for _ in ()).throw(RuntimeError("odd"))
        await cog.watchdog_loop.coro(cog)
    text = out.getvalue()
    assert "[Watchdog] fragile had stopped after RuntimeError: db hiccup. Started it again (1 of 5 this hour)." in text, text
    assert "[Watchdog Error] RuntimeError('odd')" in text
    print("watchdog pass ok")

    # the bandwidth loop keeps an eye on the watchdog loop
    cog2 = F.FeaturesCog(Bot()); seen = []
    cog2.watch.check = lambda loops: seen.append(sorted(loops)) or []
    B.METER = B.Meter(reader=lambda: 1000, clock=lambda: 1_767_000_000.0); B.LOOPS.clear()
    with contextlib.redirect_stdout(io.StringIO()): await cog2.bandwidth_loop.coro(cog2)
    assert seen == [["watchdog_loop"]], seen
    print("mutual watch ok")
    # both loops are started and stopped together with the cog
    src = open("cogs/features.py", encoding="utf-8").read()
    assert "self.watchdog_loop.start()" in src and "self.watchdog_loop.cancel()" in src
asyncio.run(main())
print("WATCHDOG COG TESTS PASSED")

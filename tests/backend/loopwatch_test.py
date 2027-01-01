import os, sys, io, pathlib, asyncio, types, contextlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
from discord.ext import tasks, commands
import loopwatch as W

class Cog:
    def __init__(self):
        self.runs = {"flaky": 0, "ok": 0, "broken": 0}
    @tasks.loop(seconds=0.02)
    async def flaky(self):                      # crashes once, then works
        self.runs["flaky"] += 1
        if self.runs["flaky"] == 1:
            raise RuntimeError("database down")
    @tasks.loop(seconds=0.02)
    async def ok(self):
        self.runs["ok"] += 1
    @tasks.loop(seconds=0.02)
    async def broken(self):                     # crashes every time
        self.runs["broken"] += 1
        raise ValueError("always")
    @tasks.loop(seconds=0.02)
    async def stopped(self):                    # stopped on purpose
        pass

async def main():
    cog = Cog()
    now = {"t": 1000.0}
    dog = W.Watchdog(clock=lambda: now["t"])
    errbuf = io.StringIO()
    with contextlib.redirect_stderr(errbuf):               # discord.py prints the crash of a task to stderr
        for l in (cog.flaky, cog.ok, cog.broken, cog.stopped): l.start()
        await asyncio.sleep(0.15)
        cog.stopped.cancel(); await asyncio.sleep(0.05)
        loops = {"flaky": cog.flaky, "ok": cog.ok, "broken": cog.broken, "stopped": cog.stopped}
        assert not cog.flaky.is_running() and cog.flaky.failed() and cog.ok.is_running()
        assert not cog.stopped.is_running() and not cog.stopped.failed()

        notes = dog.check(loops)
        text = "\n".join(notes)
        assert "flaky had stopped after RuntimeError: database down. Started it again (1 of 5 this hour)." in text, text
        assert "broken had stopped after ValueError: always" in text and "stopped " not in text.replace("had stopped", "")  # nothing about the one stopped on purpose or the healthy one
        assert not any(n.startswith("ok") or n.startswith("stopped") for n in notes)
        await asyncio.sleep(0.15)
        assert cog.flaky.is_running() and cog.runs["flaky"] > 2                # it works again after the restart
        print("restart ok")

        # a task that keeps crashing is restarted 5 times, then left alone and reported once
        gave = []
        for round_no in range(8):
            now["t"] += 60
            await asyncio.sleep(0.08)
            gave += [n for n in dog.check(loops) if n.startswith("broken")]
        restarts = [n for n in gave if "Started it again" in n]; giveups = [n for n in gave if "stays stopped" in n]
        assert len(restarts) == 4 and len(giveups) == 1, (len(restarts), len(giveups), gave)        # the first restart happened above
        assert not cog.broken.is_running() and "crashed 5 times in an hour" in giveups[0]
        print("give up ok")

        # an hour later it gets a fresh start
        now["t"] += 4000; await asyncio.sleep(0.05)
        assert any("Started it again (1 of 5" in n for n in dog.check(loops) if n.startswith("broken"))
        assert "broken" not in dog.gave_up
        print("window ok")

        # a task that cannot be inspected never stops the watchdog
        class Weird:
            def is_running(self): raise RuntimeError("odd")
        notes = dog.check({"weird": Weird(), "flaky": cog.flaky})
        assert any(n.startswith("Could not check weird") for n in notes)
        for l in (cog.flaky, cog.ok, cog.broken): l.cancel()
    print("robust ok")

    # loops_of finds the tasks of every cog by their names
    class RealCog(commands.Cog):
        @tasks.loop(seconds=5)
        async def one(self): pass
        @tasks.loop(seconds=5)
        async def two(self): pass
    rc = RealCog()
    found = W.loops_of(types.SimpleNamespace(cogs={"RealCog": rc}))
    assert set(found) == {"one", "two"} and found["one"] is rc.one
    print("loops_of ok")
asyncio.run(main())
print("LOOPWATCH TESTS PASSED")

import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, tempfile, time, asyncio
sys.path.insert(0, str(ROOT))
import bandwidth as B

GB = 1024 ** 3
# ---- parsing /proc/net/dev
sample = """Inter-|   Receive                                                |  Transmit
 face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed
    lo: 9999999   10    0    0    0     0          0         0  7777777   10    0    0    0     0       0          0
  eth0: 1000      10    0    0    0     0          0         0  4000      10    0    0    0     0       0          0
  eth1: 2000      10    0    0    0     0          0         0  1000      10    0    0    0     0       0          0
"""
with tempfile.NamedTemporaryFile("w", delete=False) as f:
    f.write(sample)
assert B.read_tx_bytes(f.name) == 5000, B.read_tx_bytes(f.name)      # loopback is skipped, interfaces are added
assert B.read_tx_bytes("/nonexistent/file") is None
with tempfile.NamedTemporaryFile("w", delete=False) as g:
    g.write("garbage\nmore garbage\nnot a line\n")
assert B.read_tx_bytes(g.name) is None
print("parse ok")

# ---- the meter with a fake counter and clock
state = {"raw": 1000, "now": 1_767_000_000.0}          # 2025-12-29 UTC
def mk():
    return B.Meter(reader=lambda: state["raw"], clock=lambda: state["now"])
m = mk()
assert m.source == "counter" and m.total == 0 and m.level() == 0
state["raw"] += 500; m.tick(); assert m.total == 500
state["raw"] = 100; m.tick(); assert m.total == 600, m.total              # counter restart: counts the new value, never negative
state["raw"] += int(3.4 * GB / B.SAFETY); m.tick()
assert m.level() == 0 and 66 < m.status()["pct"] < 70, m.status()           # under 70%
state["raw"] += int(0.2 * GB / B.SAFETY); m.tick()
assert m.level() == 1                                                       # 70% warning
assert m.factor() == 1.0
state["raw"] += int(0.8 * GB / B.SAFETY); m.tick(); assert m.level() == 2 and m.factor() == 4.0     # 86%
state["raw"] += int(0.7 * GB / B.SAFETY); m.tick(); assert m.level() == 3 and m.factor() == 12.0    # ~100%
print("levels ok", m.status()["pct"])

# ---- the owner is told once per level
m = mk()
state["raw"] += int(3.6 * GB / B.SAFETY); m.tick()
assert m.level_to_announce() == 1 and m.level_to_announce() == 0
state["raw"] += int(0.8 * GB / B.SAFETY); m.tick()
assert m.level_to_announce() == 2 and m.level_to_announce() == 0
print("announce ok")

# ---- save and load
m2 = mk(); doc = m.dump()
assert doc["month"] == m.month and doc["total"] == round(m.total)
m2.total = 777.0
m2.load(doc)
assert m2.total == 777.0 + doc["total"] and m2.alerted == 2 and m2.loaded
m2.load(doc); assert m2.total == 777.0 + doc["total"]                       # loading twice adds nothing
old = dict(doc, month="2020-01"); m3 = mk(); m3.load(old); assert m3.total == 0     # another month is ignored
m4 = mk(); m4.load(None); assert m4.loaded and m4.total == 0
m4.load({"total": "x", "month": m4.month}); assert m4.total == 0
print("save/load ok")

# ---- a new month starts again
m = mk(); state["raw"] += 5000; m.tick(); assert m.total == 5000
m.alerted = 3
state["now"] += 40 * 86400; m.tick()
assert m.total == 0 and m.alerted == 0 and m.month != "2025-12"
state["now"] = 1_767_000_000.0
print("month ok")

# ---- seed and estimate
m = mk(); m.seed(2.0); assert abs(m.used_bytes() - 2 * GB) < 10 and m.level() == 0
m.seed(2.0); assert m.level() == 1 and 79 < m.status()["pct"] < 81      # 4 GB of 5 GB
m = B.Meter(reader=lambda: None, clock=lambda: state["now"])
assert m.source == "unavailable"
m.add_estimate(1234); assert m.total == 1234
m5 = mk(); m5.add_estimate(1234); assert m5.total == 0                         # a working counter is never double counted
print("seed/estimate ok")

# ---- timing of saves
m = mk(); assert m.due_for_save()
m.mark_saved(); assert not m.due_for_save()
state["now"] += B.SAVE_EVERY + 1; assert m.due_for_save()
state["now"] = 1_767_000_000.0

# ---- scaled() and skip_optional() on the global meter
B.METER = mk()
assert B.scaled(10) == 10 and B.scaled(10, 60) == 10 and not B.skip_optional()
state["raw"] += int(4.5 * GB / B.SAFETY); B.METER.tick()
assert B.level() == 2 and B.scaled(10) == 40 and B.scaled(10, 30) == 30 and not B.skip_optional()
state["raw"] += int(0.6 * GB / B.SAFETY); B.METER.tick()
assert B.level() == 3 and B.scaled(10) == 120 and B.scaled(15, 120) == 120 and B.skip_optional()
print("scaled ok")

# ---- loops registry
class FakeLoop:
    def __init__(s, sec): s.seconds = sec; s.calls = 0
    def change_interval(s, seconds=None): s.seconds = seconds; s.calls += 1
class BrokenLoop(FakeLoop):
    def change_interval(s, seconds=None): raise RuntimeError("stopping")
a, b, c = FakeLoop(10), FakeLoop(15), BrokenLoop(5)
B.LOOPS.clear()
B.register(a, 10, 60); B.register(b, 15, 120); B.register(c, 5); B.register(a, 10, 60)
assert len(B.LOOPS) == 3
n = B.apply_to_loops()
assert a.seconds == 60 and b.seconds == 120 and n == 2, (a.seconds, b.seconds, n)       # critical level, capped; the broken one is skipped
assert B.apply_to_loops() == 0 and a.calls == 1                                         # nothing changes twice
B.METER = mk()                                                                          # back to normal
assert B.apply_to_loops() == 2 and a.seconds == 10 and b.seconds == 15
print("loops ok")
print("BANDWIDTH TESTS PASSED")

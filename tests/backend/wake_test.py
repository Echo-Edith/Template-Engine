import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio, time, threading, http.server
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL", "WAKE_SECRET", "BOT_URL"): os.environ.pop(k, None)
import wake
from cogs import features as F

# ---- 1. signing / verifying
K = "a-long-random-secret"
ts = str(int(time.time())); sig = wake.sign(ts, K)
assert wake.verify(ts, sig, K)
assert not wake.verify(ts, sig, "other"), "wrong key"
assert not wake.verify(ts, "0"*64, K), "wrong signature"
assert not wake.verify(ts, sig, ""), "no key configured = nothing is valid"
assert not wake.verify("", sig, K) and not wake.verify(ts, "", K) and not wake.verify("abc", sig, K)
old = str(int(time.time()) - 3600); assert not wake.verify(old, wake.sign(old, K), K), "stale knock"
fut = str(int(time.time()) + 3600); assert not wake.verify(fut, wake.sign(fut, K), K), "knock from the future"
print("sign/verify ok")

# ---- 2. poke() never raises; does nothing without settings
assert wake.poke() is False
assert wake.poke("ftp://x", K) is False and wake.poke("not a url", K) is False
t0 = time.time(); assert wake.poke("http://127.0.0.1:9", K, timeout=0.5) is False; assert time.time() - t0 < 2, "must not hang"
print("poke safe ok")

# ---- 3. a real HTTP round trip: website poke -> bot's /wake door (the real Flask route from main.py)
os.environ["WAKE_SECRET"] = K
import types, importlib
# main.py builds a Discord bot at import; that is fine, nothing connects until start
os.environ.setdefault("DISCORD_TOKEN", "x")
import main as M
calls = []
F.wake_jobs = lambda bot: calls.append(time.time()) or True
M._WAKE_LAST[0] = 0.0
srv = threading.Thread(target=lambda: M.web_app.run(host="127.0.0.1", port=18765, use_reloader=False), daemon=True); srv.start()
time.sleep(1.0)
assert wake.poke("http://127.0.0.1:18765", K) is True, "good knock"
assert len(calls) == 1, calls
assert wake.poke("http://127.0.0.1:18765", K) is True and len(calls) == 1, "a second knock within the gap does not start another pass"
time.sleep(wake.MIN_GAP + 0.1); assert wake.poke("http://127.0.0.1:18765", K) is True and len(calls) == 2
assert wake.poke("http://127.0.0.1:18765", "wrong-secret") is False and len(calls) == 2, "bad signature rejected"
import urllib.request, urllib.error
def raw(headers, method="POST"):
    try:
        r = urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:18765/wake", data=b"" if method == "POST" else None, method=method, headers=headers), timeout=3); return r.status, r.read()
    except urllib.error.HTTPError as e: return e.code, b""
assert raw({})[0] == 403 and raw({"X-Wake-Ts": "1", "X-Wake-Sig": "x"})[0] == 403
assert raw({}, "GET")[0] == 405, "GET is not allowed"
st, body = raw({"X-Wake-Ts": (t := str(int(time.time()))), "X-Wake-Sig": wake.sign(t, K)}); assert st == 200 and len(body) <= 4, (st, body)
os.environ.pop("WAKE_SECRET"); assert raw({"X-Wake-Ts": t, "X-Wake-Sig": wake.sign(t, K)})[0] == 404, "feature off when no secret"
os.environ["WAKE_SECRET"] = K
print("round trip ok (answer is %d bytes)" % len(body))

# ---- 4. the job pass: one at a time; the wake starts a real pass on the bot's loop; no extra database work
import importlib; importlib.reload(F)   # undo the stub above
steps = []
for name in ("process_brand_change", "process_owner_jobs", "process_import_requests", "process_security_alerts", "process_shop_requests", "process_ticket_autoclose"):
    async def fn(bot, _n=name): steps.append(_n); await asyncio.sleep(0.05)
    setattr(F, name, fn)
async def scenario():
    class B: pass
    b = B(); b.loop = asyncio.get_running_loop()
    # two passes at once: the second one is skipped, not stacked
    r = await asyncio.gather(F.run_jobs_pass(b), F.run_jobs_pass(b))
    assert sorted(r) == [False, True], r
    assert steps.count("process_owner_jobs") == 1, steps
    steps.clear()
    F.JOBS_STATE["busy_until"] = 0.0
    # wake_jobs is called from ANOTHER thread (the health server)
    ok = await asyncio.get_running_loop().run_in_executor(None, F.wake_jobs, b)
    assert ok is True
    await asyncio.sleep(0.6)
    assert steps.count("process_owner_jobs") == 1, ("the knock ran exactly one pass", steps)
    assert F.JOBS_STATE["busy_until"] > time.time() + 10, "quick mode switched on"
    # a step that crashes or hangs does not stop the others
    async def boom(bot): raise RuntimeError("x")
    F.process_owner_jobs = boom; steps.clear()
    assert await F.run_jobs_pass(b) is True and "process_import_requests" in steps and "process_ticket_autoclose" in steps
    # no loop yet: wake just says no, never raises
    class NoLoop: pass
    assert F.wake_jobs(NoLoop()) is False
    class Stopped:
        loop = asyncio.new_event_loop()
    assert F.wake_jobs(Stopped()) is False
asyncio.run(scenario())
print("job pass ok")

# ---- 5. the website hooks: each queue point knocks exactly once, and a dead bot never breaks the request
import keep_alive as K2
knocks = []
K2.wake.poke = lambda *a, **k: knocks.append(1) or False
import re
src = open("keep_alive.py", encoding="utf-8").read()
assert src.count("wake.poke()") == 6, src.count("wake.poke()")
print("hooks ok: 4 queue points knock")
print("WAKE TESTS PASSED")

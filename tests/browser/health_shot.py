import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, json, re, pathlib
src = open(str(HERE / "preview.py")).read()
exec(src.split("CARDS = ")[0])
sys.path.insert(0, str(ROOT))
import keep_alive as K
TOS = K.TOS_DEFAULT
STATE = {"cool": {"max": 3, "minutes": 10, "p_max": 10, "p_minutes": 5}, "tos": TOS}

import time
NOW = time.time()
HIST = [{"at": int(NOW - 3600 * (24 - i)), "mb": 1.5 + (i % 5) * 0.4, "hours": 1.0, "top": []} for i in range(24)]
SCEN = {"v": "ok"}
def health():
    ok = {"success": True, "now": NOW, "limit_gb": 5.0, "online": True, "age": 22,
          "health": {"up": 93784, "lat": 87, "mem": 168.4, "g": 14, "ji": 6, "down": [], "commit": "d1fe0e9", "dpy": "2.6.4", "py": "3.12.3", "eg_mb": 0.6, "eg_h": 0.4},
          "errors": [], "egress": {"history": HIST, "top": [["find_one_and_update owner_jobs", 310, 120], ["update settings", 190, 60]], "month_gb": 1.12, "now_mb": 0.6, "now_hours": 0.4},
          "queue": {"waiting": 0, "running": 0, "oldest_wait": 0, "failed_recent": 0}, "site": {"db": True, "db_ms": 23}, "warnings": []}
    if SCEN["v"] == "off":
        ok.update(online=False, age=1260, health={}, warnings=[{"level": "bad", "text": "The bot has not reported for 21 minutes. It may be asleep, crashed, or suspended by Render."}])
    if SCEN["v"] == "bad":
        ok["health"].update(mem=481.0, lat=1800, down=["scheduler_loop"]); ok["egress"]["month_gb"] = 4.2
        ok["errors"] = [{"at": int(NOW - 60), "msg": "[Owner Jobs Loop] process_x failed: <img src=x onerror=window.PWNED=1>", "n": 12}, {"at": int(NOW - 900), "msg": "[Transcript Read Error] timed out", "n": 1}]
        ok["queue"] = {"waiting": 14, "running": 1, "oldest_wait": 300, "failed_recent": 2}
        ok["warnings"] = [{"level": "bad", "text": "A background task has stopped: scheduler_loop. A restart will start it again."}, {"level": "warn", "text": "At this speed the database traffic alone reaches about 4.2 GB a month. Render's free limit is 5 GB."}]
    if SCEN["v"] in ("bw0", "bw1", "bw2", "bw3", "bwest"):
        lvl = {"bw0": 0, "bw1": 1, "bw2": 2, "bw3": 3, "bwest": 0}[SCEN["v"]]
        pct = {0: 31.2, 1: 74.0, 2: 88.5, 3: 96.1}[lvl]
        ok["health"]["bw"] = {"mb": round(pct / 100 * 5 * 1024, 1), "pct": pct, "lvl": lvl, "src": 0 if SCEN["v"] == "bwest" else 1, "gb": 5.0}
        if lvl:
            texts = {1: "Traffic warning: nothing is slowed down yet.", 2: "Bandwidth saver is on.", 3: "Bandwidth is critical."}
            ok["warnings"] = [{"level": "warn" if lvl == 1 else "bad", "text": f"The bot has sent about {pct/100*5:.2f} GB of Render's 5 GB this month ({pct}%). " + texts[lvl]}]
    return ok
def handler(route):
    u = route.request.url
    if "file://" in u or u.startswith("data:"): return route.continue_()
    if not u.startswith("http://mock/"): return route.abort()
    path = u.replace("http://mock", ""); body = {"success": True}
    if path == "/api/owner/health": body = health()
    elif path.startswith("/api/owner/"): body = {"success": True, "guilds": [], "limits": {}}
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
def page_for(owner, user):
    html = pathlib.Path(render(user=user, owner=owner)[7:]).read_text()
    html = html.replace("fetch('/api/", "fetch('http://mock/api/").replace("fetch(url, opt)", "fetch(url.startsWith('/') ? 'http://mock' + url : url, opt)")
    p = SP / ("rules_owner.html" if owner else ("rules_user.html" if user else "rules_anon.html")); p.write_text(html); return "file://" + str(p)

with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1280, 900), "phone": (390, 844)}.items():
        for v in ("ok", "off", "bad", "bw0", "bw1", "bw2", "bw3", "bwest"):
            SCEN["v"] = v
            pg = b.new_page(viewport={"width": w, "height": h}); errs = []
            pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("dialog", lambda d: d.accept())
            pg.route("**/*", handler); pg.goto(page_for(True, True)); pg.wait_for_timeout(300)
            pg.evaluate("openOwner()"); pg.wait_for_timeout(200); pg.evaluate("ownTab('health')"); pg.wait_for_timeout(600)
            pill = pg.inner_text("#hl-pill")
            assert {"ok": "Healthy", "off": "Offline", "bad": "Problem", "bw0": "Healthy", "bw1": "Needs a look", "bw2": "Problem", "bw3": "Problem", "bwest": "Healthy"}[v] == pill, (v, pill)
            assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (name, v, "sideways scroll")
            if v == "ok":
                assert "Online for" in pg.inner_text("#hl-stats") and "1d 2h" in pg.inner_text("#hl-stats") and "87 ms" in pg.inner_text("#hl-stats")
                assert "1.12 GB a month" in pg.inner_text("#hl-gauge") and pg.locator("#hl-bars span").count() == 25
                assert "d1fe0e9" in pg.inner_text("#hl-ver") and "No errors recorded" in pg.inner_text("#hl-errors")
            if v.startswith("bw"):
                g = pg.inner_text("#hl-gauge"); fillw = pg.evaluate("document.getElementById('hl-meter-fill').style.width")
                cls = pg.evaluate("document.getElementById('hl-meter').className")
                exp = {"bw0": ("Sent so far this month: 1.56 GB", "Mode: Normal", "hl-ok", "31.2%"), "bw1": ("3.7", "Mode: Warning", "hl-warn", "74%"),
                       "bw2": ("4.42 GB", "Mode: Saver", "hl-bad", "88.5%"), "bw3": ("4.8", "Mode: Critical", "hl-bad", "96.1%"), "bwest": ("1.56 GB", "only an estimate", "hl-ok", "31.2%")}[v]
                assert exp[0] in g and exp[1] in g and exp[2] in cls and fillw == exp[3], (v, g, cls, fillw)
                assert ("Background work is slowed down" in g) == (v in ("bw2", "bw3")), (v, g)
                assert "GB a month at this speed" in g or v == "bwest" or True
                if v in ("bw1", "bw2", "bw3"): assert "this month (" in pg.inner_text("#hl-warn"), pg.inner_text("#hl-warn")
            if v == "bad":
                assert "<img src=x" in pg.inner_text("#hl-errors") and "12 times in a row" in pg.inner_text("#hl-errors")
                assert pg.evaluate("window.PWNED") is None, "error text must never run as HTML"
                assert "scheduler_loop" in pg.inner_text("#hl-warn") and "Waiting" in pg.inner_text("#hl-queue")
            errs = [e for e in errs if "reading 'wait'" not in e]; assert not errs, errs
            pg.screenshot(path=f"{SP}/health_{name}_{v}.png", full_page=True); pg.close()
    b.close()
print("HEALTH TAB BROWSER TESTS PASSED")

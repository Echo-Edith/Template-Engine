import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, json, re, pathlib
src = open(str(HERE / "rules_shot.py")).read().split("res = {}")[0]
exec(src)
reqs = []; MODE = {"usage403": False}
def gh(route):
    u = route.request.url
    if "file://" in u or u.startswith("data:"): return route.continue_()
    if not u.startswith("http://mock/"): return route.abort()
    path = u.replace("http://mock", ""); reqs.append((route.request.method, path, route.request.post_data))
    if path == "/api/tos": return route.fulfill(status=200, content_type="application/json", body=json.dumps({"success": True, "text": STATE["tos"], "version": 4}))
    if path == "/api/tos/accept": return route.fulfill(status=200, content_type="application/json", body=json.dumps({"success": True, "version": 4}))
    if path == "/api/usage" and MODE["usage403"]: return route.fulfill(status=403, content_type="application/json", body=json.dumps({"success": False, "tos_required": True, "error": "x"}))
    return handler(route)
def gate_page(logged, open_):
    html = pathlib.Path(page_for(False, logged)[7:]).read_text()
    if open_: html = html.replace('class="tos-gate"', 'class="tos-gate open"')
    p = SP / "gate.html"; p.write_text(html); return "file://" + str(p)
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1280, 900), "phone": (390, 844), "small": (320, 568)}.items():
        # 1. page loads with the pop-up open (server said the visitor has not agreed)
        pg = b.new_page(viewport={"width": w, "height": h}); errs = []; loads = []
        pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("load", lambda: loads.append(1)); pg.route("**/*", gh)
        pg.goto(gate_page(True, True)); pg.wait_for_timeout(600)
        assert pg.is_visible("#tos-gate") and pg.is_visible("#tos-gate-agree")
        assert pg.evaluate("document.getElementById('panel-wrapper').inert && (document.getElementById('shell-nav')||{inert:true}).inert")
        assert pg.locator("#tos-gate-body h2").count() >= 6
        box = pg.evaluate("(() => { const c = document.querySelector('.tos-gate-card').getBoundingClientRect(); return [c.top, c.bottom, c.left, c.right, innerHeight, innerWidth]; })()")
        assert box[0] >= 0 and box[1] <= box[4] and box[2] >= 0 and box[3] <= box[5], box          # card fits the screen
        assert pg.evaluate("(() => { const b = document.getElementById('tos-gate-body'); return b.scrollHeight > b.clientHeight || b.clientHeight > 100; })()")
        pg.keyboard.press("Escape"); pg.wait_for_timeout(100); assert pg.is_visible("#tos-gate"), "Esc must not close it"
        pg.mouse.click(2, 2); pg.wait_for_timeout(100); assert pg.is_visible("#tos-gate"), "clicking outside must not close it"
        pg.screenshot(path=str(SP / f"gate_{name}.png"))
        n = len(loads); pg.click("#tos-gate-agree"); pg.wait_for_timeout(700)
        acc = [r for r in reqs if r[1] == "/api/tos/accept"][-1]; assert acc[0] == "POST" and json.loads(acc[2]) == {"version": 4}, acc
        assert len(loads) > n, "page should reload after agreeing"
        assert not errs or all("wait" in e for e in errs), errs
        # 2. page loaded fine, then an API says the terms changed -> pop-up opens by itself
        pg = b.new_page(viewport={"width": w, "height": h}); pg.route("**/*", gh)
        pg.goto(gate_page(True, False)); pg.wait_for_timeout(400); assert not pg.is_visible("#tos-gate")
        MODE["usage403"] = True; pg.evaluate("fetch('http://mock/api/usage').catch(() => 0)"); pg.wait_for_timeout(700); MODE["usage403"] = False
        assert pg.is_visible("#tos-gate") and pg.evaluate("document.getElementById('panel-wrapper').inert")
        # 3. a normal page (already agreed) has no pop-up and the footer link still opens the in-site page
        pg = b.new_page(viewport={"width": w, "height": h}); pg.route("**/*", gh); pg.goto(gate_page(False, False)); pg.wait_for_timeout(300)
        assert not pg.is_visible("#tos-gate") and not pg.evaluate("document.body.classList.contains('tos-locked')")
        print(name, "OK")

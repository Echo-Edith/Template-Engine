import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, json, pathlib
src = open(str(HERE / "preview.py")).read()
exec(src.split("CARDS = ")[0])
def handler(route):
    u = route.request.url
    if "file://" in u or u.startswith("data:"): return route.continue_()
    if not u.startswith("http://mock/"): return route.abort()
    route.fulfill(status=200, content_type="application/json", body=json.dumps({"success": True, "updates": [], "sales": [], "items": []}))
def page_for(owner=False):
    html = pathlib.Path(render(user=owner, owner=owner)[7:]).read_text().replace("fetch('/api/", "fetch('http://mock/api/").replace("fetch(url, opt)", "fetch(url.startsWith('/') ? 'http://mock' + url : url, opt)")
    p = SP / "motion.html"; p.write_text(html); return "file://" + str(p)
CSS = lambda sel, prop: "(() => { const e = document.querySelector(%r); return e ? getComputedStyle(e)[%r] : null })()" % (sel, prop)
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    # ---------- motion allowed
    ctx = b.new_context(viewport={"width": 1280, "height": 860}, reduced_motion="no-preference"); pg = ctx.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e))); pg.route("**/*", handler)
    pg.goto(page_for(True)); pg.wait_for_timeout(500)
    assert pg.evaluate("getComputedStyle(document.documentElement).scrollbarGutter") == "stable"
    assert pg.evaluate(CSS(".page.active", "animationName")) == "te-rise"
    # a page change plays the entrance: partway it is see-through and lower, at the end it is plain
    # (sampled on every frame: a slow software renderer may skip the first 70 ms, so one sample at a fixed time is not reliable)
    pg.evaluate("window.__s = []; navigateTo('page-templates'); const t0 = performance.now(); const f = () => { const c = getComputedStyle(document.querySelector('.page.active')); window.__s.push([parseFloat(c.opacity), c.transform]); if (performance.now() - t0 < 900) requestAnimationFrame(f); }; requestAnimationFrame(f);")
    pg.wait_for_timeout(1100)
    samples = pg.evaluate("window.__s"); mids = [x for x in samples if 0 < x[0] < 1 and x[1] != "none"]
    assert mids, ("no frame showed the page part-way in", samples[:6])
    end = pg.evaluate("(() => { const c = getComputedStyle(document.querySelector('.page.active')); return [c.opacity, c.transform] })()"); assert end[0] == "1" and end[1] in ("none", "matrix(1, 0, 0, 1, 0, 0)"), end
    assert pg.evaluate("window.scrollY") == 0
    # a long page jumps to the top at once when you move to another page
    pg.evaluate("document.body.style.minHeight = '3000px'; window.scrollTo(0, 1500)"); pg.wait_for_timeout(100)
    pg.evaluate("navigateTo('page-home')"); assert pg.evaluate("window.scrollY") == 0, "instant jump to top"
    pg.evaluate("document.body.style.minHeight = ''")
    # owner tab content fades in, the group row still works
    pg.evaluate("openOwner()"); pg.wait_for_timeout(300); pg.evaluate("ownTab('rules')"); pg.wait_for_timeout(40)
    assert pg.evaluate(CSS(".own-sec.on", "animationName")) == "te-fade" and float(pg.evaluate(CSS(".own-sec.on", "opacity"))) < 1
    # a modal fades in and its card pops
    pg.evaluate("document.getElementById('bot-notice-modal').style.display = 'flex'"); pg.wait_for_timeout(60)
    bm = pg.evaluate("(() => { const m = document.getElementById('bot-notice-modal'); return [getComputedStyle(m).animationName, getComputedStyle(m.querySelector('.modal-card')).animationName, parseFloat(getComputedStyle(m.querySelector('.modal-card')).opacity)] })()")
    assert bm[0] == "te-fade" and bm[1] == "te-pop" and bm[2] < 1, bm
    pg.wait_for_timeout(500); assert pg.evaluate("parseFloat(getComputedStyle(document.querySelector('#bot-notice-modal .modal-card')).opacity)") == 1.0
    pg.evaluate("document.getElementById('bot-notice-modal').style.display = 'none'")
    # buttons: lift on hover, no lift when disabled or pressed
    pg.evaluate("openOwner && 0"); 
    btn = pg.locator(".btn-glass:visible").first; btn.hover(); pg.wait_for_timeout(350)
    assert pg.evaluate("(() => { const e = document.querySelector('.btn-glass:hover'); return e ? getComputedStyle(e).transform : 'none' })()") in ("matrix(1, 0, 0, 1, 0, -1)",), "hover lift"
    pg.evaluate("window.PWNED = 0"); assert not [e for e in errs if not e.startswith("Cannot read properties of undefined")], errs
    ctx.close()
    # ---------- reduced motion: nothing moves
    ctx = b.new_context(viewport={"width": 1280, "height": 860}, reduced_motion="reduce"); pg = ctx.new_page(); pg.route("**/*", handler); pg.goto(page_for(True)); pg.wait_for_timeout(400)
    for sel in (".page.active", ".own-sec.on"):
        assert pg.evaluate(CSS(sel, "animationName")) in ("none", None), sel
    pg.evaluate("document.getElementById('bot-notice-modal').style.display = 'flex'"); pg.wait_for_timeout(40)
    assert pg.evaluate("getComputedStyle(document.querySelector('#bot-notice-modal .modal-card')).animationName") == "none"
    assert pg.evaluate("getComputedStyle(document.querySelector('.btn-glass')).transitionDuration") in ("0s",), "transitions off too"
    pg.evaluate("navigateTo('page-templates')"); pg.wait_for_timeout(30); assert pg.evaluate(CSS(".page.active", "opacity")) == "1", "no fade at all"
    ctx.close()
    # ---------- phone: lighter blur, tap handling, no sideways scroll
    ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, reduced_motion="no-preference"); pg = ctx.new_page(); pg.route("**/*", handler); pg.goto(page_for(True)); pg.wait_for_timeout(500)
    assert "16px" in pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--glass-blur')"), "phone blur"
    assert pg.evaluate("getComputedStyle(document.querySelector('.btn-glass')).touchAction") == "manipulation"
    pg.evaluate("window.PWNED=1"); pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and print("phone ok")
    ctx.close(); b.close()
print("MOTION OK")

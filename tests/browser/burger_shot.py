import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, json, pathlib
src = open(str(HERE / "preview.py")).read()
exec(src.split("CARDS = ")[0])
sys.path.insert(0, str(ROOT))
SIZES = {"phone-320": (320, 640), "phone-390": (390, 844), "tablet-768": (768, 1024), "landscape": (844, 390), "laptop-1024": (1024, 700), "desktop-1440": (1440, 900), "wide-1920": (1920, 1080)}
OWNER = dict(premium=True, tier="owner", owner=True)
def rect(pg, sel): return pg.evaluate("s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; }", sel)
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for name, (w, h) in SIZES.items():
        ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, has_touch=(w < 500), is_mobile=(w < 500)); pg = ctx.new_page()
        errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("file://", "data:")) else r.abort())
        pg.goto(render(user=True, **OWNER)); pg.wait_for_timeout(600)
        # closed: only the button shows; no bar anywhere; the card is centered
        assert pg.locator("#shell-burger").is_visible(), name
        assert not pg.locator("#shell-nav").is_visible(), (name, "drawer should be hidden")
        assert pg.evaluate("getComputedStyle(document.getElementById('shell-nav')).visibility") == "hidden"
        nav = rect(pg, "#shell-nav"); assert nav["l"] >= pg.evaluate("document.body.clientWidth") - 1, (name, "drawer parked off-screen, on the right", nav)
        card = rect(pg, "#panel-wrapper"); sw = pg.evaluate("document.body.getBoundingClientRect().right")
        left, right = card["l"], sw - card["r"]; assert abs(left - right) <= 2, (name, "card not centered", left, right)
        bur = rect(pg, "#shell-burger"); isl = rect(pg, "#site-island")
        assert bur["t"] >= isl["t"] and bur["b"] <= isl["b"] and bur["r"] <= isl["r"] and bur["l"] > isl["l"] + isl["w"] / 2, (name, "the menu button belongs at the right end of the island", bur, isl)
        assert rect(pg, ".lp-copy")["t"] >= isl["b"], (name, "the island covers the page", isl)
        foot = rect(pg, ".site-foot"); assert foot is None or foot["t"] >= card["b"] - 1 or foot["b"] <= card["t"], (name, "footer overlaps the card", foot, card)
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (name, "sideways")
        assert pg.get_attribute("#shell-burger", "aria-expanded") == "false"
        # open
        pg.click("#shell-burger"); pg.wait_for_timeout(450)
        assert pg.evaluate("document.documentElement.classList.contains('nav-open')") and pg.get_attribute("#shell-burger", "aria-expanded") == "true"
        assert pg.locator("#shell-nav").is_visible() and pg.locator("#shell-scrim").is_visible()
        items = pg.locator("#shell-nav [data-go]"); assert items.count() == 10, items.count()
        nr = rect(pg, "#shell-nav"); assert nr["l"] >= -1 and nr["r"] <= w + 1 and nr["w"] <= 301, (name, nr)
        for k in range(items.count()):
            r = items.nth(k).bounding_box(); assert r and r["x"] >= 0 and r["x"] + r["width"] <= nr["r"] + 1, (name, k, r)
        icons = pg.evaluate("[...document.querySelectorAll('#shell-nav [data-go] i')].map(i => i.className.replace('fa-solid ', ''))")
        assert icons[:2] == ["fa-house", "fa-table-cells-large"] and "fa-server" in icons and "fa-sliders" not in icons, icons
        assert pg.evaluate("document.activeElement && document.activeElement.closest('#shell-nav') !== null"), (name, "focus moves into the menu")
        pg.screenshot(path=f"{SP}/burger_{name}_open.png")
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (name, "sideways when open")
        # pick a page: menu closes, page changes
        pg.click('#shell-nav [data-go="page-templates"]'); pg.wait_for_function("getComputedStyle(document.getElementById('shell-nav')).visibility === 'hidden'", timeout=4000)   # a slow software renderer may need longer than the 0.3 s slide
        assert not pg.evaluate("document.documentElement.classList.contains('nav-open')") and not pg.locator("#shell-nav").is_visible()
        assert pg.evaluate("document.body.dataset.page") == "page-templates", pg.evaluate("document.body.dataset.page")
        pg.screenshot(path=f"{SP}/burger_{name}_closed.png")
        # Escape, the dark area and the button all close it, and focus goes back to the button
        pg.click("#shell-burger"); pg.wait_for_timeout(400); pg.keyboard.press("Escape"); pg.wait_for_timeout(400)
        assert not pg.evaluate("document.documentElement.classList.contains('nav-open')") and pg.evaluate("document.activeElement.id") == "shell-burger", (name, "escape")
        pg.click("#shell-burger"); pg.wait_for_timeout(400); pg.mouse.click(20, h // 2); pg.wait_for_timeout(400)
        assert not pg.evaluate("document.documentElement.classList.contains('nav-open')"), (name, "scrim click")
        pg.click("#shell-burger"); pg.wait_for_timeout(400); pg.click("#shell-burger"); pg.wait_for_timeout(400)
        assert not pg.evaluate("document.documentElement.classList.contains('nav-open')"), (name, "second click")
        # keyboard: Tab stays inside the open menu
        pg.click("#shell-burger"); pg.wait_for_timeout(400)
        for _ in range(14): pg.keyboard.press("Tab")
        assert pg.evaluate("(() => { const a = document.activeElement; return a.id === 'shell-burger' || !!a.closest('#shell-nav'); })()"), (name, "focus escaped the menu")
        assert not [e for e in errs if "ai_per_day" in e or "is not defined" in e], errs
        print(name, "ok", "| card gaps", round(left), round(right), "| button", round(bur["w"]), "x", round(bur["h"]))
        ctx.close()
    # a staff member and a standard member get fewer items; a visitor who is not logged in gets no button
    for label, kw, count in (("staff", dict(premium=True, tier="staff"), 9), ("standard", dict(premium=False, tier=""), 8)):
        ctx = b.new_context(viewport={"width": 390, "height": 844}); pg = ctx.new_page()
        pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("file://", "data:")) else r.abort())
        pg.goto(render(user=True, **kw)); pg.wait_for_timeout(400); pg.click("#shell-burger"); pg.wait_for_timeout(400)
        assert pg.locator("#shell-nav [data-go]").count() == count, (label, pg.locator("#shell-nav [data-go]").count()); ctx.close()
    ctx = b.new_context(viewport={"width": 390, "height": 844}); pg = ctx.new_page()
    pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("file://", "data:")) else r.abort())
    pg.goto(render(user=False)); pg.wait_for_timeout(400)
    assert pg.locator("#shell-burger").is_visible() and pg.locator("#shell-nav a[href='/login']").count() == 1 and pg.locator("#shell-nav [data-go]").count() == 1, "visitors get a short menu with the login link"
    assert pg.locator("#shell-burger-dot").count() == 0, "no inbox dot for visitors"; ctx.close()
    b.close()
print("BURGER OK")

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
exec(open(str(SP / "wn_shot.py")).read().split("def vis(pg):")[0].split("import time")[1].join(["import time", ""]) if False else "")
import time
def handler(route):
    u = route.request.url
    if "file://" in u or u.startswith("data:"): return route.continue_()
    if not u.startswith("http://mock/"): return route.abort()
    path = u.replace("http://mock", ""); body = {"success": True, "sales": [], "items": [], "catalog": [], "limits": {}, "guilds": []}
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
def page_for():
    html = pathlib.Path(render(user=False, owner=True)[7:]).read_text()
    html = html.replace("fetch('/api/", "fetch('http://mock/api/").replace("fetch(url, opt)", "fetch(url.startsWith('/') ? 'http://mock' + url : url, opt)")
    p = SP / "date_owner.html"; p.write_text(html); return "file://" + str(p)
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1280, 860), "phone": (390, 844), "tiny": (320, 640)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h}, has_touch=(w < 500), is_mobile=(w < 500)); pg = ctx.new_page(); pg.route("**/*", handler)
        pg.goto(page_for()); pg.wait_for_timeout(600); pg.evaluate("openOwner()"); pg.wait_for_timeout(300); pg.evaluate("ownTab('shop')"); pg.wait_for_timeout(500)
        card = pg.locator("#sl-start").locator("xpath=ancestor::div[contains(@class,'editor-card')][1]").bounding_box()
        for i in ("sl-start", "sl-end"):
            bb = pg.locator("#" + i).bounding_box()
            assert bb["x"] >= card["x"] - 0.5 and bb["x"] + bb["width"] <= card["x"] + card["width"] + 0.5, (name, i, bb, card)
        s, e = pg.locator("#sl-start").bounding_box(), pg.locator("#sl-end").bounding_box()
        if w <= 560: assert e["y"] > s["y"] + s["height"] - 1, "stacked on phones"
        else: assert abs(e["y"] - s["y"]) < 2, "side by side on wide screens"
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (name, "sideways")
        pg.locator("#sl-start").scroll_into_view_if_needed(); pg.screenshot(path=f"{SP}/date_{name}.png"); ctx.close()
    b.close()
print("DATE BOXES OK")

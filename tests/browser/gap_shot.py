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
    ROW = '<div class="own-list-item"><span><b>Template Engine Logs</b><br><small>4 members | 1563522479324925962</small></span><span><button class="btn-glass" data-inv="1">Get invite</button> <button class="btn-glass" data-blk="1">Block</button></span></div>'
    for name, (w, h) in {"desktop": (1280, 860), "phone": (390, 844), "tiny": (320, 640)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, has_touch=(w < 500), is_mobile=(w < 500)); pg = ctx.new_page(); pg.route("**/*", handler)
        pg.goto(page_for()); pg.wait_for_timeout(600); pg.evaluate("openOwner()"); pg.wait_for_timeout(300); pg.evaluate("ownTab('servers')"); pg.wait_for_timeout(400)
        pg.evaluate("OWN.guilds = [{id: '1563522479324925962', name: 'Template Engine Logs', members: 4}]; ownRenderServers();")
        if __import__("os").environ.get("ORIG"):
            pg.add_style_tag(content='html[data-design="charcoal"] .own-list-item > span:last-child { display: revert !important; gap: 0 !important; } html[data-design="charcoal"] .own-list-item > span:last-child .btn-glass { margin: revert !important; }')
        pg.wait_for_timeout(200)
        a = pg.locator("[data-inv]").bounding_box(); k = pg.locator("[data-blk]").bounding_box()
        gap = (k["y"] - (a["y"] + a["height"])) if k["y"] > a["y"] + 2 else (k["x"] - (a["x"] + a["width"]))
        row = pg.locator("#own-server-list .own-list-item").bounding_box(); txt = pg.locator("#own-server-list .own-list-item b").bounding_box()
        print(name, "buttons right of the name:", a["x"] > txt["x"] + txt["width"], "row height", round(row["height"]))
        print(name, "gap px:", round(gap, 1), "stacked" if k["y"] > a["y"] + 2 else "side by side")
        if not __import__('os').environ.get('ORIG'): assert 4 <= gap <= 10, (name, gap)
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (name, "sideways")
        pg.locator("#own-server-list").scroll_into_view_if_needed(); pg.locator("#own-server-list").screenshot(path=f"{SP}/gap_{name}.png"); ctx.close()
    b.close()
print("GAP OK")

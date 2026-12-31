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
INIT = """
window.__calls = {points: 0, cos: 0}; window.__pointsDelay = 1200; window.__fail = false; window.__pts = 1234;
const realFetch = window.fetch.bind(window);
window.fetch = function (url, opt) {
  const u = String(url);
  const ok = body => new Response(JSON.stringify(body), {status: 200, headers: {'Content-Type': 'application/json'}});
  if (u.includes('/api/points')) {
    window.__calls.points++;
    return new Promise((res, rej) => setTimeout(() => window.__fail ? rej(new TypeError('Failed to fetch')) : res(ok({success: true, points: window.__pts, premium: false,
      leaderboard: [{name: 'Ada', points: 900, you: false, color: ''}, {name: 'Me', points: window.__pts, you: true, color: 'gold'}],
      shop: [{name: 'Premium week', price: 100, your_price: 100, sale_percent: 0, reward: '7 days TE Premium', stock: 'Unlimited'}]})), window.__pointsDelay));
  }
  if (u.includes('/api/shop/cosmetics')) { window.__calls.cos++; return Promise.resolve(ok({success: true, points: window.__pts, items: [], equipped: {skin: '', name_color: ''}, name: 'Me'})); }
  return Promise.resolve(ok({success: true, templates: [], designs: [], sales: [], items: []}));
};
window.alert = m => { window.__alerts = (window.__alerts || []).concat([String(m)]); };
"""
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    html = pathlib.Path(render(user=True, owner=False)[7:]).read_text(); p = SP / "points_page.html"; p.write_text(html)
    for name, (w, h) in {"desktop": (1280, 860), "phone": (390, 844)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h}, has_touch=(w < 500), is_mobile=(w < 500)); pg = ctx.new_page(); pg.add_init_script(INIT)
        pg.goto("file://" + str(p)); pg.wait_for_timeout(2600)                   # page ready: the quiet early fetch happens by itself
        c = pg.evaluate("window.__calls"); assert c["points"] == 1, ("one early fetch once the page is ready", c)
        # 1. hovering / touching the button gives a head start, but never a second request while one is on its way or fresh
        btn = pg.locator('#shell-burger')
        if w >= 500: btn.hover()
        else: btn.dispatch_event("touchstart")
        pg.wait_for_timeout(100); assert pg.evaluate("window.__calls.points") == 1, "fresh data: no new request"
        # 2. open: the data from the early fetch shows at once (no '...' and no waiting)
        t0 = pg.evaluate("performance.now()"); pg.evaluate("openPoints()"); pg.wait_for_timeout(60)
        bal = pg.locator("#points-balance").inner_text(); assert "1,234" in bal, ("balance at once", bal)
        assert "Ada" in pg.locator("#points-board").inner_text() and "Premium week" in pg.locator("#points-shop").inner_text()
        # 3. go home and come back later: still shows at once, refreshes quietly (slow server) and the new number appears afterwards
        pg.evaluate("navigateTo('page-landing')"); pg.evaluate("PTS.at = Date.now() - 60000; window.__pts = 4321")
        pg.evaluate("openPoints()"); pg.wait_for_timeout(80)
        bal = pg.locator("#points-balance").inner_text(); assert bal.endswith("pts") and "..." not in bal, ("a real balance at once, never the loading dots", bal)
        assert "Ada" in pg.locator("#points-board").inner_text(), "the remembered board is on screen while the new one loads"
        assert pg.evaluate("window.__calls.points") == 2
        pg.evaluate("openPoints(); openPoints()")                                  # clicking again and again does not pile requests up
        assert pg.evaluate("window.__calls.points") == 2, pg.evaluate("window.__calls")
        pg.wait_for_timeout(1500); assert "4,321" in pg.locator("#points-balance").inner_text(), "fresh numbers arrive"
        # 4. a failed refresh keeps the old numbers and shows no pop-up
        pg.evaluate("navigateTo('page-landing'); PTS.at = Date.now() - 60000; window.__fail = true"); pg.evaluate("openPoints()"); pg.wait_for_timeout(1600)
        assert "4,321" in pg.locator("#points-balance").inner_text() and not pg.evaluate("window.__alerts || []"), pg.evaluate("window.__alerts")
        # 5. but with nothing remembered, a failure still says so
        pg.evaluate("PTS.data = null; navigateTo('page-landing')"); pg.evaluate("openPoints()"); pg.wait_for_timeout(1600)
        assert pg.evaluate("(window.__alerts || []).length") == 1 and pg.locator("#points-balance").inner_text() == "-"
        # 6. buying in the shop updates the remembered balance too
        pg.evaluate("window.__fail = false; window.__pointsDelay = 10; PTS.data = null; PTS.at = 0"); pg.evaluate("openPoints()"); pg.wait_for_timeout(300)
        pg.evaluate("window.__pts = 77"); pg.evaluate("loadCosmetics()"); pg.wait_for_timeout(200); assert pg.evaluate("PTS.data.points") == 77
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (name, "sideways")
        print(name, "ok"); ctx.close()
    b.close()
print("POINTS PAGE OK")

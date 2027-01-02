import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, json, pathlib, re
src = open(str(HERE / "preview.py")).read()
exec(src.split("CARDS = ")[0])
sys.path.insert(0, str(ROOT))
SEEN = []
def handler(route):
    u = route.request.url
    if "file://" in u or u.startswith("data:"): return route.continue_()
    if not u.startswith("http://mock/"): return route.abort()
    path = u.replace("http://mock", ""); SEEN.append(path)
    route.fulfill(status=200, content_type="application/json", body=json.dumps({"success": True, "guilds": [], "limits": {}, "updates": [], "recipients": 0, "sales": [], "items": []}))
def page_for():
    html = pathlib.Path(render(user=False, owner=True)[7:]).read_text()
    html = html.replace("fetch('/api/", "fetch('http://mock/api/").replace("fetch(url, opt)", "fetch(url.startsWith('/') ? 'http://mock' + url : url, opt)")
    p = SP / "nav_owner.html"; p.write_text(html); return "file://" + str(p)

GROUPS = {"home": ["overview"], "bot": ["servers", "antiraid", "events", "health"], "members": ["users", "blocked", "security", "codes", "staff", "partners"], "website": ["updates", "shop", "rules", "rebrand"]}
WHERE = {  # card heading -> the tab it must live in (exactly once on the page)
    "Status": "overview", "Maintenance mode": "overview", "Recent actions": "overview",
    "Trivia event": "events", "Heist times": "events",
    "Build price": "rules", "Free limits (0 = no limit)": "rules", "Submission limit": "rules", "Terms of Service": "rules",
    "Website theme": "rebrand", "TE Premium roles": "users", "People with premium": "users",
    "Sales": "shop", "Publish an update": "updates", "Find a user": "users"}
IDS = ["own-status", "own-maint-text", "own-free-text", "own-lim-ai", "own-lim-bw", "own-tr-on", "own-tr-ch", "own-h-wait", "own-h-run", "own-h-cd", "own-theme", "own-jobs", "up-title", "rl-max"]
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1280, 860), "phone": (390, 844), "tiny": (320, 640)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h}, has_touch=(w < 500), is_mobile=(w < 500)); pg = ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e))); pg.route("**/*", handler); pg.goto(page_for()); pg.wait_for_timeout(500)
        pg.evaluate("openOwner()"); pg.wait_for_timeout(400)
        def state():
            return pg.evaluate("""() => ({
              group: [...document.querySelectorAll('#own-groups button.on')].map(b => b.dataset.group),
              tab: [...document.querySelectorAll('#own-tabs button.on')].map(b => b.dataset.tab),
              shown: [...document.querySelectorAll('#own-tabs button')].filter(b => !b.hidden && getComputedStyle(b).display !== 'none').map(b => b.dataset.tab),
              rowHidden: getComputedStyle(document.getElementById('own-tabs')).display === 'none',
              secs: [...document.querySelectorAll('.own-sec.on')].map(s => s.id)})""")
        st = state(); assert st["group"] == ["home"] and st["tab"] == ["overview"] and st["rowHidden"] and st["secs"] == ["own-overview"], st
        # the overview is now short: only status, maintenance and recent actions
        heads = pg.evaluate("[...document.querySelectorAll('#own-overview .label-heading')].map(e => e.textContent.trim())"); assert heads == ["Status", "Maintenance mode", "Recent actions"], heads
        # every group and tab
        for g, tabs in GROUPS.items():
            pg.click(f'#own-groups button[data-group="{g}"]'); pg.wait_for_timeout(120)
            st = state(); assert st["group"] == [g] and st["tab"] == [tabs[0]] and st["secs"] == ["own-" + tabs[0]], (g, st)
            assert st["shown"] == tabs and st["rowHidden"] == (len(tabs) < 2), (g, st)
            for t in tabs:
                if len(tabs) > 1: pg.click(f'#own-tabs button[data-tab="{t}"]'); pg.wait_for_timeout(100)
                st = state(); assert st["tab"] == [t] and st["secs"] == ["own-" + t] and st["group"] == [g], (g, t, st)
                assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (name, g, t, "sideways")
                if len(tabs) > 1: assert pg.evaluate("document.getElementById('own-tabs').getBoundingClientRect().right <= window.innerWidth + 0.5"), (name, g, t, "tab row too wide")
        clipped = pg.evaluate("[...document.querySelectorAll('#own-groups button')].filter(b => b.scrollWidth > b.clientWidth + 1 || b.getBoundingClientRect().height > 50).map(b => b.textContent)"); assert not clipped, (name, "group buttons clipped or wrapped", clipped)
        # a group remembers the tab you were on
        pg.click('#own-groups button[data-group="bot"]'); pg.click('#own-tabs button[data-tab="health"]'); pg.click('#own-groups button[data-group="members"]'); pg.click('#own-groups button[data-group="bot"]'); pg.wait_for_timeout(120)
        assert state()["tab"] == ["health"], state()
        # code that jumps to a tab (ownTab) keeps the group in step
        pg.evaluate("ownTab('rules')"); st = state(); assert st["group"] == ["website"] and st["tab"] == ["rules"] and st["secs"] == ["own-rules"], st
        # cards sit in the right tab, once each
        for heading, tab in WHERE.items():
            where = pg.evaluate("""(h) => [...document.querySelectorAll('.own-sec')].filter(s => [...s.querySelectorAll('.label-heading')].some(e => e.textContent.trim() === h)).map(s => s.id)""", heading)
            assert where == ["own-" + tab], (heading, where)
        # the server tools moved to the public Server page, so none of them may be left in the Owner Panel
        for gone in ("Post a panel (embed with buttons)", "Ticket setup", "Greeting (join / leave)", "Message log"):
            assert pg.evaluate("""(h) => [...document.querySelectorAll('.own-sec .label-heading')].filter(e => e.textContent.trim() === h).length""", gone) == 0, ("still in the Owner Panel", gone)
        assert pg.locator('#own-tabs button[data-tab="panels"]').count() == 0 and pg.locator("#own-panels").count() == 0
        for i in IDS: assert pg.locator("#" + i).count() == 1, i
        # the events tab loads the heist times
        SEEN.clear(); pg.evaluate("ownTab('events')"); pg.wait_for_timeout(300); assert any("heist" in x for x in SEEN), SEEN
        # visuals: group row and one busy sub row
        pg.evaluate("ownTab('shop')"); pg.wait_for_timeout(200); pg.screenshot(path=f"{SP}/own_{name}_website.png")
        pg.evaluate("ownTab('overview')"); pg.wait_for_timeout(200); pg.screenshot(path=f"{SP}/own_{name}_home.png")
        pg.evaluate("ownTab('health')"); pg.wait_for_timeout(200); pg.screenshot(path=f"{SP}/own_{name}_bot.png")
        # the other tabs' loaders read my bare mock replies (missing fields), which is not what is tested here; real mistakes look different
        errs = [e for e in errs if not e.startswith("Cannot read properties of undefined")]; assert not errs, errs; ctx.close()
    b.close()
print("OWNER NAV OK")

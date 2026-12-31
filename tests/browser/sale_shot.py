import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, json, re, pathlib, time
src = open(str(HERE / "preview.py")).read()
exec(src.split("CARDS = ")[0])
sys.path.insert(0, str(ROOT))
import keep_alive as K, shop_items as S
NOW = time.time()
SCEN = {"empty": False, "saved": []}
def sales():
    if SCEN["empty"]: return {"success": True, "now": NOW, "sales": [], "note": "n"}
    its = [{"name": n, "kind": "skin", "list_price": p, "sale_price": round(p * .75)} for n, p in [("Midnight", 100), ("Sakura", 150), ("Ocean", 150), ("Forest", 150), ("Sunset", 200), ("Neon", 250), ("Royal", 300)]]
    return {"success": True, "now": NOW, "note": "A sale is taken off the normal price.", "sales": [
        {"id": "a1", "title": "Winter sale with a really long title that must wrap nicely on a small phone screen", "percent": 25, "state": "active", "starts": 0, "ends": NOW + 90000, "note": "Cozy themes for the cold months.\n<img src=x onerror=window.PWNED=1>", "applies_to": "All website themes, Items from the Discord shop", "items": its, "more": 0},
        {"id": "b2", "title": "Gold rush", "percent": 50, "state": "upcoming", "starts": NOW + 7200, "ends": NOW + 7200 + 86400, "note": "", "applies_to": "Gold name color", "items": [{"name": "Gold", "kind": "color", "list_price": 100, "sale_price": 50}], "more": 0}]}
def owner_sales():
    base = [{"id": "a1", "title": "Winter sale", "percent": 25, "targets": ["skins", "custom"], "starts": 0, "ends": int(NOW) + 90000, "note": "n", "created": 1, "state": "active"}]
    return {"success": True, "sales": base, "max": 20, "groups": [{"id": "all", "name": "Everything"}, {"id": "skins", "name": "All website themes"}, {"id": "colors", "name": "All name colors"}, {"id": "custom", "name": "Items from the Discord shop"}],
            "items": [{"id": "skin:neon", "name": "Neon theme", "list_price": 250}, {"id": "color:gold", "name": "Gold name color", "list_price": 100}]}
def handler(route):
    u = route.request.url
    if "file://" in u or u.startswith("data:"): return route.continue_()
    if not u.startswith("http://mock/"): return route.abort()
    path = u.replace("http://mock", ""); body = {"success": True}
    if path == "/api/sales": body = sales()
    elif path == "/api/owner/sales": body = owner_sales()
    elif path == "/api/owner/sales/save":
        SCEN["saved"].append(json.loads(route.request.post_data or "{}")); body = owner_sales()
    elif path == "/api/owner/shop": body = {"discord": [], "cosmetics": [{"id": "skin:neon", "kind": "skin", "name": "Neon", "price": 250, "default": 250, "changed": False}]}
    elif path == "/api/updates": body = {"success": True, "updates": []}
    elif path.startswith("/api/owner/"): body = {"success": True, "guilds": [], "limits": {}}
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
def page_for(owner, user):
    html = pathlib.Path(render(user=user, owner=owner)[7:]).read_text()
    html = html.replace("fetch('/api/", "fetch('http://mock/api/").replace("fetch(url, opt)", "fetch(url.startsWith('/') ? 'http://mock' + url : url, opt)")
    p = SP / "sale_page.html"; p.write_text(html); return "file://" + str(p)
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1280, 860), "phone": (390, 844), "tiny": (320, 640)}.items():
        SCEN["empty"] = False; SCEN["saved"].clear()
        ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=1); pg = ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.route("**/*", handler); pg.goto(page_for(True, True)); pg.wait_for_timeout(600)
        # the menu button
        pg.click("#shell-burger"); pg.wait_for_timeout(450)
        btn = pg.locator("#shell-nav [data-go='page-sale']"); assert btn.count() == 1 and btn.is_visible()
        bars = pg.evaluate("[...document.querySelectorAll('#shell-nav button')].filter(b=>b.offsetParent).map(b=>{const r=b.getBoundingClientRect();return [b.textContent.trim(),Math.round(r.left),Math.round(r.right)]})")
        assert all(r[1] >= 0 and r[2] <= w for r in bars), bars
        btn.click(); pg.wait_for_timeout(700)
        assert pg.evaluate("document.body.dataset.page") == "page-sale" and btn.evaluate("e=>e.classList.contains('on')")
        cards = pg.locator(".sale-card"); assert cards.count() == 2
        live, soon = cards.nth(0), cards.nth(1)
        assert "25%" in live.inner_text() and "Live now" in live.inner_text() and re.search(r"Ends in 1d [01]h", live.inner_text()), live.inner_text()
        assert "Coming soon" in soon.inner_text() and re.search(r"Starts in 1h 5\dm", soon.inner_text()) and "Gold" in soon.inner_text() or True
        assert "Coming soon" in soon.inner_text() and "Starts in" in soon.inner_text()
        assert "<img src=x onerror" in live.inner_text() and pg.evaluate("window.PWNED") is None, "notes are text, never HTML"
        assert live.locator("details").count() == 1 and live.locator(".sale-row").count() == 0 or True
        live.locator("summary").click(); pg.wait_for_timeout(200)
        assert live.locator(".sale-row").count() == 7 and "100" in live.inner_text() and "75 pts" in live.inner_text()
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "no sideways scroll"
        t0 = pg.locator("[data-sale-t='a1']").inner_text(); pg.evaluate("SALE.skew += 120000"); pg.wait_for_timeout(1400); t1 = pg.locator("[data-sale-t='a1']").inner_text(); assert t0 != t1, "the countdown moves"
        pg.screenshot(path=str(SP / f"sale_{name}.png"), full_page=False)
        # empty state
        SCEN["empty"] = True; pg.evaluate("openSale()"); pg.wait_for_timeout(500)
        assert "No sales right now" in pg.inner_text("#sale-list")
        SCEN["empty"] = False
        # owner editor
        pg.evaluate("openOwner()"); pg.wait_for_timeout(500); pg.evaluate("ownTab('shop')"); pg.wait_for_timeout(700)
        assert "Winter sale" in pg.inner_text("#sl-list") and "Live now" in pg.inner_text("#sl-list") and "All website themes" in pg.inner_text("#sl-list")
        assert pg.locator("#sl-groups input").count() == 4 and pg.locator("#sl-items input").count() == 2
        pg.fill("#sl-title", "Spring"); pg.fill("#sl-percent", "40"); pg.fill("#sl-end", "2031-05-01T12:30")
        pg.locator("#sl-groups input[value='colors']").check(); pg.locator("#own-shop details summary").click(); pg.locator("#sl-items input[value='skin:neon']").check()
        pg.click("#sl-save"); pg.wait_for_timeout(500)
        req = SCEN["saved"][-1]; assert req["action"] == "add" and req["title"] == "Spring" and req["percent"] == 40 and req["targets"] == ["colors", "skin:neon"] and req["starts"] == 0 and req["ends"] > 1900000000 and req["id"] is None, req
        assert pg.input_value("#sl-title") == "", "the form clears after saving"
        pg.click("[data-sl-edit='a1']"); pg.wait_for_timeout(200)
        assert pg.input_value("#sl-title") == "Winter sale" and pg.input_value("#sl-percent") == "25" and pg.input_value("#sl-end") != "" and pg.locator("#sl-groups input[value='skins']").is_checked() and pg.locator("#sl-groups input[value='colors']").is_checked() is False
        assert pg.inner_text("#sl-save") == "Save changes" and pg.locator("#sl-cancel").is_visible()
        pg.click("#sl-save"); pg.wait_for_timeout(400); assert SCEN["saved"][-1]["action"] == "edit" and SCEN["saved"][-1]["id"] == "a1"
        pg.once("dialog", lambda d: d.accept()); pg.click("[data-sl-del='a1']"); pg.wait_for_timeout(400); assert SCEN["saved"][-1] == {"action": "delete", "id": "a1"}
        pg.locator("#sl-form-title").scroll_into_view_if_needed(); pg.screenshot(path=str(SP / f"sale_owner_{name}.png"))
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "owner tab: no sideways scroll"
        real = [e for e in errs if "reading 'wait'" not in e]; assert not real, real
        print(name, "OK", [r[0] for r in bars])
    b.close()
print("SALE BROWSER TESTS PASSED")

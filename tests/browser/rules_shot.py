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
def handler(route):
    u = route.request.url
    if "file://" in u or u.startswith("data:"): return route.continue_()
    if not u.startswith("http://mock/"): return route.abort()
    path = u.replace("http://mock", ""); body = {"success": True}
    if path == "/api/tos": body = {"success": True, "text": STATE["tos"]}
    elif path == "/api/owner/cooldown":
        if route.request.method == "POST": STATE["cool"] = json.loads(route.request.post_data); body = {"success": True, "cooldown": STATE["cool"]}
        else: body = {"success": True, "cooldown": STATE["cool"]}
    elif path == "/api/owner/tos":
        d = json.loads(route.request.post_data); STATE["tos"] = TOS if d.get("reset") else d["text"]; body = {"success": True, "text": STATE["tos"]}
    elif path.startswith("/api/owner/tos/record?user_id="):
        body = {"success": True, "user_id": "1", "current": 2, "agreed_current": False, "agreements": [{"version": 1, "at": "2026-12-20 10:00 UTC", "username": "<img src=x onerror=window.PWNED=1>", "hash": "abcd1234abcd1234", "text_changed_since": True}]}
    elif path == "/api/owner/tos/record":
        body = {"success": True, "current": 2, "versions": [{"version": 2, "published": "2026-12-22 09:00 UTC", "edited": "", "hash": "h2", "how": "publish", "accepted": 5, "anonymous": 2}, {"version": 1, "published": "2026-12-20 09:00 UTC", "edited": "", "hash": "h1", "how": "publish", "accepted": 9, "anonymous": 0}]}
    elif path == "/api/owner/tos/version/2":
        body = {"success": True, "version": 2, "text": "# Terms two <b>raw</b>", "hash": "h2", "saved": "2026-12-22 09:00 UTC"}
    elif path.startswith("/api/owner/"): body = {"success": True, "guilds": [], "limits": {}}
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
def page_for(owner, user):
    html = pathlib.Path(render(user=user, owner=owner)[7:]).read_text()
    html = html.replace("fetch('/api/", "fetch('http://mock/api/").replace("fetch(url, opt)", "fetch(url.startsWith('/') ? 'http://mock' + url : url, opt)")
    p = SP / ("rules_owner.html" if owner else ("rules_user.html" if user else "rules_anon.html")); p.write_text(html); return "file://" + str(p)
res = {}
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1280, 900), "phone": (390, 844)}.items():
        # logged out: link on the landing page opens the in-site page, Back returns
        pg = b.new_page(viewport={"width": w, "height": h}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("dialog", lambda d: d.accept())
        pg.route("**/*", handler); pg.goto(page_for(False, False)); pg.wait_for_timeout(400)
        url0 = pg.url; pg.screenshot(path=str(SP / f"tos_{name}_0.png"))
        a = pg.locator(".site-foot a[href='/terms']"); assert a.get_attribute("href") == "/terms" and a.get_attribute("target") == "_blank" and "noopener" in a.get_attribute("rel")
        assert pg.url == url0 and not pg.is_visible("#tos-gate")
        res[name + "_anon_errors"] = errs
        # owner: Rules tab, edit both settings, preview, reset
        pg = b.new_page(viewport={"width": w, "height": h}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("dialog", lambda d: d.accept())
        pg.route("**/*", handler); pg.goto(page_for(True, True)); pg.wait_for_timeout(400)
        pg.evaluate("openOwner()"); pg.wait_for_timeout(300); pg.click("#own-groups [data-group=website]"); pg.click("#own-tabs [data-tab=rules]"); pg.wait_for_timeout(500)
        print("VALUES", repr(pg.input_value("#rl-max")), repr(pg.input_value("#rl-min")), len(pg.input_value("#tos-edit")), errs, STATE["cool"])
        assert pg.input_value("#rl-max") == "3" and pg.input_value("#rl-min") == "10" and "Terms of Service" in pg.input_value("#tos-edit")
        assert pg.input_value("#rl-pmax") == "10" and pg.input_value("#rl-pmin") == "5"
        lst = pg.inner_text("#tos-rec-list"); assert "Version 2 (current): 5 logged-in, 2 not logged in" in lst and "Version 1: 9 logged-in" in lst, lst
        pg.click("#tos-rec-list button >> nth=0"); pg.wait_for_timeout(200)
        assert "Terms two <b>raw</b>" in pg.inner_text("#tos-rec-text") and pg.is_visible("#tos-rec-text")
        pg.fill("#tos-rec-uid", "123456789012345678"); pg.click("#tos-rec-go"); pg.wait_for_timeout(300)
        rec = pg.inner_text("#tos-rec-out"); assert "NOT agreed" in rec.replace("has NOT", "NOT agreed").replace("Has NOT", "NOT agreed") and "edited quietly" in rec and "<img src=x" in rec, rec
        assert pg.evaluate("window.PWNED") is None, "username must never run as HTML"
        pg.fill("#rl-max", "5"); pg.fill("#rl-min", "30"); pg.fill("#rl-pmax", "20"); pg.fill("#rl-pmin", "3"); pg.click("#rl-save"); pg.wait_for_timeout(300)
        assert STATE["cool"] == {"max": 5, "minutes": 30, "p_max": 20, "p_minutes": 3} and "standard members 5 designs every 30 minutes. TE Premium 20 designs every 3 minutes" in pg.inner_text("#rl-note"), pg.inner_text("#rl-note")
        pg.fill("#tos-edit", "# House rules <b>x</b>\n\n- be kind\n- no spam"); pg.click("#tos-save"); pg.wait_for_timeout(300)
        assert STATE["tos"].startswith("# House rules")
        pg.screenshot(path=str(SP / f"rules_{name}_1.png"), full_page=True)
        pv = pg.locator("#own-rules a:has-text('Preview in new tab')"); assert pv.get_attribute("href") == "/terms" and pv.get_attribute("target") == "_blank"
        res[name + "_owner_errors"] = errs
        STATE["tos"] = TOS; STATE["cool"] = {"max": 3, "minutes": 10, "p_max": 10, "p_minutes": 5}
print(res)

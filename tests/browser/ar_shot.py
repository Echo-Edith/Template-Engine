import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, json, re, pathlib, time
src = open(str(HERE / "sale_shot.py")).read().split("with sync_playwright() as pw:")[0]
exec(src)
NOWI = int(time.time())
AR = {"locked": False, "jobs": []}
def ar_data():
    ch = [{"id": "201", "name": "general", "category": "Text"}, {"id": "202", "name": "verify", "category": "Start"}, {"id": "203", "name": "staff-alerts", "category": "Staff"}]
    st = {"locked": AR["locked"], "since": NOWI - 300, "unlock_at": NOWI + 1500, "reason": "5 people joined within 10 seconds (the limit is 5).", "by": "automatic", "partial": ""}
    return {"success": True, "guild_id": "1284513257574629458", "seen": True, "updated": NOWI, "state": st, "channels": ch, "roles": [{"id": "301", "name": "Moderators"}],
            "config": {"enabled": True, "join_count": 5, "join_window": 10, "young_days": 7, "young_count": 3, "young_window": 60, "auto_unlock_minutes": 30, "alert_channel_id": "203", "alert_role_id": "301", "skip_channel_ids": ["202"]}}
def handler(route):
    u = route.request.url
    if "file://" in u or u.startswith("data:"): return route.continue_()
    if not u.startswith("http://mock/"): return route.abort()
    path = u.replace("http://mock", ""); body = {"success": True}
    if path == "/api/owner/antiraid": body = ar_data()
    elif path == "/api/owner/job":
        d = json.loads(route.request.post_data or "{}"); AR["jobs"].append(d)
        if d["type"] == "antiraid_lock": AR["locked"] = True
        if d["type"] == "antiraid_unlock": AR["locked"] = False
        body = {"success": True, "id": "j1"}
    elif path.startswith("/api/owner/job/"): body = {"status": "done", "result": "Anti-raid is ON. Settings saved."}
    elif path in ("/api/owner/sales", "/api/owner/shop"): body = owner_sales() if path.endswith("sales") else {"discord": [], "cosmetics": []}
    elif path == "/api/updates": body = {"success": True, "updates": []}
    elif path.startswith("/api/owner/"): body = {"success": True, "guilds": [], "limits": {}}
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1280, 900), "phone": (390, 844), "tiny": (320, 640)}.items():
        AR["locked"] = False; AR["jobs"].clear()
        ctx = b.new_context(viewport={"width": w, "height": h}); pg = ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("dialog", lambda d: d.accept())
        pg.route("**/*", handler); pg.goto(page_for(True, True)); pg.wait_for_timeout(500)
        pg.evaluate("openOwner()"); pg.wait_for_timeout(500)
        pg.click("#own-groups [data-group=bot]"); assert pg.locator("#own-tabs [data-tab=antiraid]").is_visible()
        pg.evaluate("ownTab('antiraid')"); pg.wait_for_timeout(900)
        assert "Watching" in pg.inner_text("#ar-status") and pg.is_enabled("#ar-lock") and pg.is_disabled("#ar-unlock")
        assert pg.is_checked("#ar-on") and pg.input_value("#ar-jc") == "5" and pg.input_value("#ar-yd") == "7" and pg.input_value("#ar-au") == "30"
        assert pg.input_value("#ar-ch") == "203" and pg.input_value("#ar-role") == "301"
        assert pg.locator("#ar-skip input").count() == 3 and pg.locator("#ar-skip input:checked").count() == 1 and pg.locator("#ar-skip input[value='202']").is_checked() and pg.inner_text("#ar-skipn") == "1"
        pg.screenshot(path=str(SP / f"ar_{name}_1.png"), full_page=True)
        # edit and save
        pg.fill("#ar-jc", "8"); pg.fill("#ar-yd", "14"); pg.fill("#ar-au", "0"); pg.select_option("#ar-ch", ""); pg.locator("#own-antiraid details summary").click(); pg.locator("#ar-skip input[value='201']").check(); pg.uncheck("#ar-on")
        pg.click("#ar-save"); pg.wait_for_timeout(1700)
        d = AR["jobs"][-1]; assert d["type"] == "antiraid_config", d
        assert d["params"] == {"enabled": False, "join_count": 8, "join_window": 10, "young_count": 3, "young_days": 14, "young_window": 60, "auto_unlock_minutes": 0, "alert_channel_id": "", "alert_role_id": "301", "skip": "201,202"}, d["params"]
        # lock now
        pg.click("#ar-lock"); pg.wait_for_timeout(1700)
        assert AR["jobs"][-1] == {"type": "antiraid_lock", "params": {}}
        pg.evaluate("arLoad(true)"); pg.wait_for_timeout(500)
        txt = pg.inner_text("#ar-status"); assert "Locked." in txt and "5 people joined" in txt and "Unlocks by itself at" in txt, txt
        assert pg.is_disabled("#ar-lock") and pg.is_enabled("#ar-unlock")
        pg.screenshot(path=str(SP / f"ar_{name}_2.png"), full_page=False)
        # an automatic refresh while the owner is typing must not erase the form
        pg.fill("#ar-jc", "11"); pg.evaluate("arLoad(true)"); pg.wait_for_timeout(500); assert pg.input_value("#ar-jc") == "11", "typing is kept"
        pg.click("#ar-unlock"); pg.wait_for_timeout(1700); assert AR["jobs"][-1]["type"] == "antiraid_unlock"
        pg.evaluate("arLoad(false)"); pg.wait_for_timeout(500); assert pg.input_value("#ar-jc") == "5", "a manual load shows the saved numbers"
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "no sideways scroll"
        assert not [e for e in errs if "reading 'wait'" not in e], errs
        print(name, "OK")
    b.close()
print("ANTIRAID BROWSER TESTS PASSED")

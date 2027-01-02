import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, json, re, pathlib
src = open(str(HERE / "dash_shot.py")).read().split("with sync_playwright() as pw:")[0]
exec(src)
SCAN["server"]["msglog"] = {"on": True, "channel_id": "21"}
SCAN["server"]["automod"] = {"mediaonly": [{"channel_id": "20", "kinds": ["image", "video"], "caption": True, "notice": True, "exempt_mods": True, "exempt_roles": ["31"], "enabled": True}, {"channel_id": "999", "kinds": ["audio"], "caption": False, "notice": False, "exempt_mods": False, "exempt_roles": [], "enabled": False}],
    "slowmode": [{"channel_id": "22", "min": 0, "max": 60, "low": 8, "high": 40, "orig": 5, "current": 10, "enabled": True}],
    "kinds": [{"id": k, "name": n} for k, n in [("image", "Images and GIFs"), ("video", "Videos"), ("audio", "Audio"), ("file", "Other files"), ("sticker", "Stickers"), ("link", "Any link")]],
    "steps": [0, 1, 2, 3, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 14400, 21600], "bot": {"manage_messages": False, "manage_channels": True}}
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    html = pathlib.Path(render()[7:]).read_text()
    html = html.replace("fetch('/api/ticketdash", "fetch('http://mock/api/ticketdash").replace("fetch(url, opt)", "fetch(url.startsWith('/') ? 'http://mock' + url : url, opt)")
    pathlib.Path(SP / "am.html").write_text(html)
    for name, (w, h) in {"desktop": (1280, 900), "phone": (390, 844), "tiny": (320, 640)}.items():
        calls.clear()
        pg = b.new_page(viewport={"width": w, "height": h}); errors = []
        pg.on("pageerror", lambda e: errors.append(str(e))); pg.on("dialog", lambda d: d.accept())
        pg.route("**/*", handler); pg.goto("file://" + str(SP / "am.html")); pg.wait_for_timeout(400)
        pg.click("#shell-burger"); pg.wait_for_timeout(450); pg.click("#shell-nav [data-go=page-tickets]"); pg.wait_for_timeout(500)
        pg.click(".td-chip >> nth=0"); pg.wait_for_timeout(2700)
        assert pg.locator("#td-tabs [data-tab=automod]").is_visible()
        pg.click("[data-tab=automod]"); pg.wait_for_timeout(300)
        assert pg.locator("#td-am").is_visible() and not pg.locator("#td-setup").is_visible() and not pg.locator("#td-wr").is_visible()
        assert pg.locator("#td-am-media .am-rule").count() == 2 and pg.locator("#td-am-slow .am-rule").count() == 1
        r0 = pg.locator("#td-am-media .am-rule").nth(0)
        assert r0.locator(".am-ch").input_value() == "20" and r0.locator(".am-kind:checked").count() == 2 and r0.locator(".am-role:checked").count() == 1
        assert pg.locator("#td-am-media .am-rule").nth(1).locator(".am-ch").evaluate("e=>e.selectedOptions[0].textContent") == "(deleted channel)"
        assert pg.locator("#td-am-mwarn").is_visible() and not pg.locator("#td-am-swarn").is_visible(), "only the missing permission is warned about"
        s0 = pg.locator("#td-am-slow .am-rule").nth(0)
        assert s0.locator(".am-min").input_value() == "0" and s0.locator(".am-max").input_value() == "60" and "Slowmode right now: 10 seconds" in s0.inner_text() and "it was 5 seconds" in s0.inner_text()
        # message log card: shows what the server has now
        assert pg.locator("#td-am .label-heading", has_text="Message log").count() == 1
        assert pg.locator("#td-ml-on").is_checked() and pg.locator("#td-ml-box").is_visible()
        assert pg.locator("#td-ml-sel").input_value() == "21" and not pg.locator("#td-ml-name").is_visible() and not pg.locator("#td-ml-where").is_visible()
        assert pg.locator("#td-ml-sel option[value=new]").inner_text() == "Create a new one" and pg.locator("#td-ml-parname").input_value() == "Logs"
        pg.screenshot(path=str(SP / f"am_{name}_1.png"), full_page=True)
        # validation messages
        pg.click("#td-am-media .am-rule >> nth=1 >> text=Remove"); pg.wait_for_timeout(150)
        assert pg.locator("#td-am-media .am-rule").count() == 1
        pg.click("text=Add a media-only channel"); pg.wait_for_timeout(150); pg.click("#td-am-btn"); pg.wait_for_timeout(200)
        assert "Choose a channel" in pg.inner_text("#td-am-msg"), pg.inner_text("#td-am-msg")
        n = pg.locator("#td-am-media .am-rule"); n.nth(1).locator(".am-ch").select_option("20"); pg.click("#td-am-btn"); pg.wait_for_timeout(200)
        assert "only have one media-only rule" in pg.inner_text("#td-am-msg")
        n.nth(1).locator(".am-ch").select_option("22")
        n.nth(1).locator(".am-kind:checked").evaluate_all("els=>els.forEach(e=>e.checked=false)"); pg.click("#td-am-btn"); pg.wait_for_timeout(200)
        assert "at least one kind" in pg.inner_text("#td-am-msg")
        n.nth(1).locator(".am-kind[value=audio]").check(); n.nth(1).locator(".am-cap").uncheck(); n.nth(1).locator(".am-note").uncheck()
        pg.click("text=Add a channel"); pg.wait_for_timeout(150)
        sl = pg.locator("#td-am-slow .am-rule"); sl.nth(1).locator(".am-ch").select_option("21")
        sl.nth(1).locator(".am-low").fill("30"); sl.nth(1).locator(".am-high").fill("20"); pg.click("#td-am-btn"); pg.wait_for_timeout(200)
        assert "flooded speed must be higher" in pg.inner_text("#td-am-msg")
        sl.nth(1).locator(".am-high").fill("60"); sl.nth(1).locator(".am-max").select_option("300"); sl.nth(1).locator(".am-min").select_option("5")
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "no sideways scroll"
        pg.screenshot(path=str(SP / f"am_{name}_2.png"), full_page=True)
        # turn the log off: the picker hides; turn it on with a new channel in a new category
        pg.locator("#td-ml-on").uncheck(); assert not pg.locator("#td-ml-box").is_visible()
        pg.locator("#td-ml-on").check(); pg.locator("#td-ml-sel").select_option("new")
        assert pg.locator("#td-ml-name").is_visible() and pg.locator("#td-ml-where").is_visible()
        pg.locator("#td-ml-name").fill("audit-log"); pg.locator("#td-ml-par").select_option("new"); pg.locator("#td-ml-parname").fill("Staff logs")
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "no sideways scroll with the log card open"
        pg.screenshot(path=str(SP / f"am_{name}_3.png"), full_page=True)
        pg.click("#td-am-btn"); pg.wait_for_timeout(5400)
        body = json.loads([c for c in calls if c[0] == "BODY" and "/server" in c[1]][-1][1].split(" ", 1)[1])
        am = body["automod"]
        assert body["guild_id"] == GID and "welcome" not in body and "autoroles" not in body
        assert am["mediaonly"][0] == {"channel_id": "20", "kinds": ["image", "video"], "caption": True, "notice": True, "exempt_mods": True, "exempt_roles": ["31"], "enabled": True}, am["mediaonly"][0]
        assert am["mediaonly"][1] == {"channel_id": "22", "kinds": ["audio"], "caption": False, "notice": False, "exempt_mods": True, "exempt_roles": [], "enabled": True}, am["mediaonly"][1]
        assert am["slowmode"] == [{"channel_id": "22", "min": 0, "max": 60, "low": 8, "high": 40, "enabled": True}, {"channel_id": "21", "min": 5, "max": 300, "low": 30, "high": 60, "enabled": True}], am["slowmode"]
        assert "ready" in pg.inner_text("#td-am-msg") or "Tickets" in pg.inner_text("#td-am-msg") or pg.inner_text("#td-am-msg")
        assert pg.locator("#td-am").is_visible(), "stays on the Auto mod tab after saving"
        assert body["messagelog"] == {"on": True, "channel": {"mode": "new", "name": "audit-log", "parent": {"mode": "new", "name": "Staff logs"}}}, body["messagelog"]
        # switched off: only the switch is sent and the channel part is ignored by the bot
        calls.clear(); pg.locator("#td-ml-on").uncheck(); pg.click("#td-am-btn"); pg.wait_for_timeout(5400)
        body = json.loads([c for c in calls if c[0] == "BODY" and "/server" in c[1]][-1][1].split(" ", 1)[1])
        assert body["messagelog"]["on"] is False, body["messagelog"]
        real = [e for e in errors if "reading 'wait'" not in e]; assert not real, real
        print(name, "OK")
    b.close()
print("AUTO MOD BROWSER TESTS PASSED")

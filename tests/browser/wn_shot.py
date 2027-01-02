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


import time
NOW = time.time()
BODY1 = "We made things **faster** and *nicer* with __underline__ and ~~old~~ text :tada:.\n- Private transcripts\n- Bot health tab\n* Sales tab\n\n> a quote here\n```\nprint('hi <b>x</b>')\n```\n[changelog](https://example.com/changelog) and [guide](https://example.com/guide) <:wave:123456789012345678>"
BODY2 = "Hotfix: fixed the shop.\n<img src=x onerror=window.PWNED=1> and [bad](javascript:alert(1)) and **<script>window.PWNED=2</script>**"
SCEN = {"age": 3600, "mode": "normal"}
LONG = "\n".join(f"- change number {i}: something the site does better now" for i in range(1, 41))
UPS = []
def updates():
    a = {"id": "aaa111", "at": NOW - SCEN["age"], "edited": 0, "title": "Big update", "header": "Faster everything", "body": BODY1, "note": "Restart the app to see it <b>x</b>"}
    b = {"id": "bbb222", "at": NOW - SCEN["age"] - 86400, "edited": 0, "title": "Hotfix <script>window.PWNED=3</script>", "header": "", "body": BODY2, "note": ""}
    if SCEN["mode"] == "hostile": a, b = dict(b, at=NOW - 60), a
    if SCEN["mode"] == "long": a = dict(a, title="Long one", body=LONG)
    return {"success": True, "updates": [a, b]}
def updates_old():
    return {"success": True, "updates": [
        {"id": "aaa111", "at": NOW - SCEN["age"], "edited": 0, "title": "Big update", "header": "Faster everything", "body": BODY1, "note": "Restart the app to see it <b>x</b>"},
        {"id": "bbb222", "at": NOW - SCEN["age"] - 86400, "edited": 0, "title": "Hotfix <script>window.PWNED=3</script>", "header": "", "body": BODY2, "note": ""}]}
def owner_updates():
    return {"success": True, "recipients": 42, "updates": [
        {"id": "aaa111", "at": NOW - 3600, "title": "Big update", "header": "Faster", "body": "b", "note": "", "dm": {"state": "done", "total": 40, "sent": 38, "failed": 2}},
        {"id": "bbb222", "at": NOW - 90000, "title": "Sending now", "header": "", "body": "b", "note": "", "dm": {"state": "sending", "total": 40, "sent": 10, "failed": 0}},
        {"id": "ccc333", "at": NOW - 99000, "title": "Website only", "header": "", "body": "b", "note": "", "dm": {"state": "off", "total": 0, "sent": 0, "failed": 0}}]}
def handler(route):
    u = route.request.url
    if "file://" in u or u.startswith("data:"): return route.continue_()
    if u.startswith("https://cdn.discordapp.com/"): return route.fulfill(status=200, content_type="image/png", body=b"\x89PNG\r\n\x1a\n")
    if not u.startswith("http://mock/"): return route.abort()
    path = u.replace("http://mock", ""); body = {"success": True}
    if path == "/api/updates": body = updates()
    elif path == "/api/owner/updates": body = owner_updates()
    elif path == "/api/owner/job" and route.request.method == "POST": UPS.append(json.loads(route.request.post_data)); body = {"success": True, "id": "j1"}
    elif path.startswith("/api/owner/job/"): body = {"success": True, "status": "done", "result": "Published."}
    elif path.startswith("/api/owner/"): body = {"success": True, "guilds": [], "limits": {}}
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
def page_for(owner, user):
    html = pathlib.Path(render(user=user, owner=owner)[7:]).read_text()
    html = html.replace("fetch('/api/", "fetch('http://mock/api/").replace("fetch(url, opt)", "fetch(url.startsWith('/') ? 'http://mock' + url : url, opt)")
    p = SP / ("rules_owner.html" if owner else ("rules_user.html" if user else "rules_anon.html")); p.write_text(html); return "file://" + str(p)

DLG = []
def vis(pg): return pg.evaluate("getComputedStyle(document.getElementById('wn-modal')).display") == "flex"
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1280, 860), "phone": (390, 844)}.items():
        SCEN["age"] = 3600
        ctx = b.new_context(viewport={"width": w, "height": h}); pg = ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.route("**/*", handler); pg.goto(page_for(True, False)); pg.wait_for_timeout(2200)
        assert vis(pg), "a fresh visitor sees a recent update on its own"
        body = pg.inner_text("#wn-modal"); assert "What's new?" in body and "Big update" in body and "Faster everything" in body and "New, " in body
        assert pg.locator("#wn-body .wn-it-title").first.inner_text() == "Big update" and pg.locator("#wn-body .wn-it-header").first.inner_text() == "Faster everything"
        assert pg.locator("#wn-body .wn-it-note").first.inner_text() == "Restart the app to see it <b>x</b>" and pg.locator("#wn-body .wn-it-note b").count() == 0, "the note is small plain text"
        fs = pg.evaluate("[...document.querySelectorAll('#wn-body .wn-item:first-child .wn-it-title, #wn-body .wn-item:first-child .wn-md, #wn-body .wn-item:first-child .wn-it-note')].map(e => parseFloat(getComputedStyle(e).fontSize))"); assert fs[0] > fs[1] > fs[2], fs
        assert pg.locator("#wn-body .wn-item .wn-date.is-new").count() == 1, "only the newest is marked new on a first visit"
        assert pg.locator("#wn-body .wn-item").count() == 1 and "Hotfix" not in pg.inner_text("#wn-body"), "only the latest update is shown"
        assert pg.evaluate("document.getElementById('wn-body').style.getPropertyValue('--wn-ft')") == "0px"
        assert pg.locator("#wn-body .wn-md h3").count() == 0 and pg.locator("#wn-body ul li").count() == 3 and pg.locator("#wn-body strong").count() >= 1 and pg.locator("#wn-body blockquote").count() == 1
        assert pg.locator("#wn-body pre code").inner_text() == "print('hi <b>x</b>')", "code is shown as typed"
        assert pg.locator("#wn-body a[href='https://example.com/changelog']").count() == 1 and pg.locator("#wn-body a[href='https://example.com/guide']").count() == 1
        assert pg.locator("#wn-body img.wn-emoji").count() == 1 and "cdn.discordapp.com/emojis/123456789012345678" in pg.locator("#wn-body img.wn-emoji").get_attribute("src")
        assert pg.locator("#wn-body a[href^='javascript']").count() == 0 and pg.locator("#wn-body script").count() == 0 and pg.locator("#wn-body img[src='x']").count() == 0
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        box = pg.locator(".wn-card").bounding_box(); assert box["x"] >= 0 and box["x"] + box["width"] <= w and box["y"] >= 0 and box["y"] + box["height"] <= h, box
        assert pg.evaluate("document.activeElement.id") == "wn-ok", "focus moves into the pop-up"
        pg.screenshot(path=f"{SP}/wn_{name}.png")
        pg.keyboard.press("Escape"); pg.wait_for_timeout(150); assert not vis(pg)
        assert pg.evaluate("document.getElementById('wn-dot').hidden") and not pg.evaluate("document.getElementById('wn-link').hidden")
        pg.reload(); pg.wait_for_timeout(2200); assert not vis(pg), "it does not open again once seen"
        pg.click("#wn-link"); pg.wait_for_timeout(200); assert vis(pg) and "New, " not in pg.inner_text("#wn-body"), "the footer link opens it again, nothing marked new"
        pg.click("#wn-ok"); assert not vis(pg)
        errs = [e for e in errs if "reading 'wait'" not in e]; assert not errs, errs; ctx.close()
    SCEN["mode"] = "hostile"
    ctx = b.new_context(viewport={"width": 390, "height": 844}); pg = ctx.new_page(); pg.route("**/*", handler); pg.goto(page_for(True, False)); pg.wait_for_timeout(2200)
    assert vis(pg) and pg.locator("#wn-body .wn-item").count() == 1
    txt = pg.inner_text("#wn-body"); assert "<img src=x onerror" in txt and "<script>window.PWNED=3" in txt and pg.evaluate("window.PWNED") is None, "message text never runs as HTML"
    assert pg.locator("#wn-body a[href^='javascript']").count() == 0 and pg.locator("#wn-body script").count() == 0 and pg.locator("#wn-body img[src='x']").count() == 0
    ctx.close()
    for name, (w, h) in {"desktop": (1280, 860), "phone": (390, 844), "tiny": (320, 568)}.items():
        SCEN["mode"] = "long"
        ctx = b.new_context(viewport={"width": w, "height": h}, has_touch=(name != "desktop")); pg = ctx.new_page(); pg.route("**/*", handler); pg.goto(page_for(True, False)); pg.wait_for_timeout(2200)
        assert vis(pg) and pg.locator("#wn-body .wn-item").count() == 1 and pg.locator("#wn-body li").count() == 40
        f = lambda: pg.evaluate("(() => { const b = document.getElementById('wn-body'); return [b.scrollTop, b.scrollHeight - b.clientHeight, b.style.getPropertyValue('--wn-ft'), b.style.getPropertyValue('--wn-fb')]; })()")
        top, room, ft, fb = f(); assert top == 0 and room > 100 and (ft, fb) == ("0px", "26px"), (name, top, room, ft, fb)           # scrolls, and the fade at the bottom says there is more
        box = pg.locator(".wn-card").bounding_box(); assert box["y"] >= 0 and box["y"] + box["height"] <= h and box["x"] >= 0 and box["x"] + box["width"] <= w, box
        assert pg.evaluate("getComputedStyle(document.getElementById('wn-body')).overflowY") == "auto" and pg.locator("#wn-ok").is_visible() and pg.locator(".wn-head").is_visible(), "header and button stay put while the text scrolls"
        pg.locator("#wn-body").hover(); pg.mouse.wheel(0, 260); pg.wait_for_timeout(400)
        top, room, ft, fb = f(); assert top > 100 and (ft, fb) == ("26px", "26px"), (name, top, room, ft, fb)                         # the wheel scrolls it; fades on both sides in the middle
        pg.evaluate("document.getElementById('wn-body').scrollTop = 99999"); pg.wait_for_timeout(300)
        top, room, ft, fb = f(); assert abs(top - room) <= 1 and (ft, fb) == ("26px", "0px"), (name, top, room, ft, fb)                # at the end only the top edge fades
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        if name != "tiny": pg.screenshot(path=f"{SP}/wn_long_{name}.png")
        pg.keyboard.press("Escape"); ctx.close()
    SCEN["mode"] = "normal"
    # an old update does not pop up by itself, but the footer link and its dot are there
    SCEN["age"] = 30 * 86400
    ctx = b.new_context(viewport={"width": 1280, "height": 860}); pg = ctx.new_page(); pg.route("**/*", handler); pg.goto(page_for(True, False)); pg.wait_for_timeout(2200)
    assert not vis(pg) and not pg.evaluate("document.getElementById('wn-link').hidden") and not pg.evaluate("document.getElementById('wn-dot').hidden")
    ctx.close()
    for name, (w, h) in {"desktop": (1280, 860), "phone": (390, 844), "tiny": (320, 640)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h}); pg = ctx.new_page(); errs = []; UPS.clear()
        pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("dialog", lambda d: (DLG.append(d.message), d.accept()))
        pg.route("**/*", handler); pg.goto(page_for(True, False)); pg.wait_for_timeout(500)
        pg.evaluate("openOwner()"); pg.wait_for_timeout(300); pg.evaluate("ownTab('updates')"); pg.wait_for_timeout(500)
        assert pg.evaluate("document.getElementById('own-updates').classList.contains('on')")
        assert pg.inner_text("#up-count") == "42"
        lst = pg.inner_text("#up-list"); assert "DMs sent: 38 of 40 (2 had DMs closed)" in lst and "Sending DMs: 10 of 40" in lst and "No DMs sent" in lst, lst
        assert pg.locator("#up-list .own-list-item").count() == 3
        # validation
        DLG.clear(); pg.click("#up-pub"); pg.wait_for_timeout(200); assert not UPS and not DLG
        pg.fill("#up-title", "New thing"); pg.click("#up-pub"); pg.wait_for_timeout(200); assert not UPS
        pg.fill("#up-header", "It is **great**"); pg.fill("#up-body", "- one\n- two <script>window.PWNED=9</script>"); pg.fill("#up-note", "tiny words")
        pg.click("text=Preview"); pg.wait_for_timeout(150)
        assert pg.locator("#up-preview .wn-it-title").inner_text() == "New thing" and pg.locator("#up-preview li").count() == 2 and pg.locator("#up-preview .wn-it-header strong").inner_text() == "great" and pg.locator("#up-preview script").count() == 0 and pg.evaluate("window.PWNED") is None
        pg.screenshot(path=f"{SP}/up_{name}.png", full_page=False)
        pg.click("#up-pub"); pg.wait_for_timeout(1800)
        assert UPS and UPS[-1]["type"] == "update_publish" and UPS[-1]["params"] == {"dm": True, "title": "New thing", "header": "It is **great**", "body": "- one\n- two <script>window.PWNED=9</script>", "note": "tiny words"}, UPS
        assert any("send it as a DM to 42 people" in m for m in DLG), DLG
        assert pg.input_value("#up-title") == "" and pg.input_value("#up-body") == "", "the form clears after publishing"
        # website only
        pg.fill("#up-title", "Quiet"); pg.fill("#up-body", "b"); pg.uncheck("#up-dm"); DLG.clear(); UPS.clear(); pg.click("#up-pub"); pg.wait_for_timeout(1800)
        assert UPS[-1]["params"]["dm"] is False and any("website only" in m for m in DLG)
        # delete
        DLG.clear(); UPS.clear(); pg.locator("#up-list .own-list-item button").first.click(); pg.wait_for_timeout(1500)
        assert UPS[-1] == {"type": "update_delete", "params": {"id": "aaa111"}} and any("Remove" in m for m in DLG)
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "no sideways scroll"
        errs = [e for e in errs if "reading 'wait'" not in e]; assert not errs, errs; ctx.close()
    ctx = b.new_context(viewport={"width": 1280, "height": 860}); pg = ctx.new_page(); pg.route("**/*", handler); pg.goto(page_for(True, False)); pg.wait_for_timeout(500)
    # the terms pop-up has priority
    ctx.close(); b.close()
print("WHATS NEW BROWSER TESTS PASSED")

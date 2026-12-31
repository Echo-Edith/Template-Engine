import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, json, re, pathlib
src = open(str(HERE / "preview.py")).read()
head = src.split("CARDS = ")[0]        # reuse render() and font setup only
exec(head)
GID = "111111111111111111"
SCAN = {"guild": {"id": GID, "name": "Blueprint Services", "icon": ""}, "bot": {"manage_channels": True, "manage_roles": False},
        "categories": [{"id": "10", "name": "Support"}, {"id": "11", "name": "Staff"}],
        "channels": [{"id": "20", "name": "general", "category_id": ""}, {"id": "21", "name": "ticket-logs", "category_id": "11"}, {"id": "22", "name": "help", "category_id": "10"}],
        "roles": [{"id": "30", "name": "Moderator", "color": 3447003, "position": 5, "problem": "That role has staff permissions (kick members), so it cannot be given out automatically."}, {"id": "31", "name": "Helper", "color": 0, "position": 3, "problem": ""}, {"id": "32", "name": "Gamer", "color": 15844367, "position": 2, "problem": ""}, {"id": "33", "name": "Member", "color": 0, "position": 1, "problem": ""}],
        "server": {"autoroles": ["33"], "dm": "", "join": {"on": True, "channel_id": "20", "message": "Welcome {user} to {server}!"}, "leave": {"on": False, "channel_id": "", "message": "Bye {username}"}, "panels": [{"id": "ab12cd", "title": "Pick your roles", "mode": "toggle", "channel_id": "22", "roles": [{"id": "32", "label": "Gamer"}]}]},
        "config": {"category_id": "10", "staff_role_id": "30", "log_channel_id": "21", "welcome": "Hi {user}!", "limit": 2, "claim": True, "autoclose_hours": 0, "user_close": True,
                   "panels": [{"id": "ab12cd", "title": "Need help?", "channel_id": "22"}]}}
calls = []
def handler(route):
    u = route.request.url
    if "file://" in u or u.startswith("data:"): return route.continue_()
    if not u.startswith("http://mock/"): return route.abort()
    path = u.replace("http://mock", "")
    calls.append((route.request.method, path))
    body = {"success": True}
    if path == "/api/ticketdash/servers": body = {"success": True, "loaded": True, "servers": [{"id": GID, "name": "Blueprint Services", "bot_in": True}, {"id": "222222222222222222", "name": "Side project", "bot_in": False}]}
    elif path == "/api/ticketdash/scan": body = {"success": True, "id": "j1"}
    elif path.startswith("/api/ticketdash/job/"): body = {"status": "done", "result": "Tickets are ready in Blueprint Services. Created role @Ticket Crew."}
    elif path.startswith("/api/ticketdash/scan/"): body = {"success": True, "scan": SCAN}
    elif path in ("/api/ticketdash/apply", "/api/ticketdash/server"): calls.append(("BODY", path + " " + route.request.post_data))
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    html = pathlib.Path(render()[7:]).read_text()
    html = html.replace("fetch('/api/ticketdash", "fetch('http://mock/api/ticketdash").replace("fetch(url, opt)", "fetch(url.startsWith('/') ? 'http://mock' + url : url, opt)")
    pathlib.Path(SP / "dash.html").write_text(html)
    for name, (w, h) in {"desktop": (1280, 900), "phone": (390, 844)}.items():
        pg = b.new_page(viewport={"width": w, "height": h}); errors = []
        pg.on("pageerror", lambda e: errors.append(str(e))); pg.on("dialog", lambda d: d.accept())
        pg.route("**/*", handler); pg.goto("file://" + str(SP / "dash.html")); pg.wait_for_timeout(400)
        pg.evaluate("window.confirm = () => true")
        pg.click("#shell-burger"); pg.wait_for_timeout(450); pg.click("#shell-nav [data-go=page-tickets]"); pg.wait_for_timeout(600)
        pg.screenshot(path=str(SP / f"td_{name}_1.png"))
        pg.click(".td-chip >> nth=0"); pg.wait_for_timeout(2600)
        pg.screenshot(path=str(SP / f"td_{name}_2.png"), full_page=True)
        pg.check("#td-panel-on"); pg.select_option("#td-role-sel", "new"); pg.select_option("#td-pnl-par", "new"); pg.wait_for_timeout(200)
        pg.screenshot(path=str(SP / f"td_{name}_3.png"), full_page=True)
        pg.click("[data-tab=welcome]"); pg.wait_for_timeout(300)
        pg.screenshot(path=str(SP / f"td_{name}_4.png"), full_page=True)
        pg.check("#td-rp-on"); pg.check("#td-l-on"); pg.select_option("#td-rp-mode", "toggle"); pg.check("#td-rp-list input[value='32']"); pg.check("#td-rp-list input[value='33']"); pg.wait_for_timeout(200)
        assert pg.is_disabled("#td-auto-list input[value='30']"), "staff role must be greyed out"
        pg.screenshot(path=str(SP / f"td_{name}_5.png"), full_page=True)
        pg.click("#td-wr-btn"); pg.wait_for_timeout(5200)
        print(name, "welcome msg:", pg.inner_text("#td-wr-msg")[:80])
        pg.click("[data-tab=tickets]"); pg.wait_for_timeout(200)
        pg.click("#td-apply-btn"); pg.wait_for_timeout(5200)
        print(name, "apply msg:", pg.inner_text("#td-apply-msg")[:90], "| overflow-x:", pg.evaluate("document.documentElement.scrollWidth > innerWidth"), "| errors:", errors)
    sent = [c for c in calls if c[0] == "BODY"]
    print("calls:", [c for c in calls if c[0] != "BODY"][:6]); print("bodies:", [b[1][:200] for b in sent][:2]); print("server body has panel roles:", "\"roles\"" in sent[0][1] and sent[0][1].count("\"id\""))

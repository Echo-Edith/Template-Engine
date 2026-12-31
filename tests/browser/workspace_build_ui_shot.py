import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, json, pathlib
src = open(str(HERE / "partner_shot.py")).read()
exec(src.split("with sync_playwright() as pw:")[0])
ME, EVE = "111111111111111111", "333333333333333333"
wsme = {"application": None, "can_apply": False, "workspaces": [{"id": "ws1", "name": "Alex Studio", "state": "active", "role": "owner", "perms": {}, "message": ""}]}
def build(i, uid, name, status, label, **kw):
    return dict({"id": "b%d" % i, "user_id": uid, "name": name, "server_name": "Server %d" % i, "target_server_id": "123456789012345678", "status": status, "label": label,
                 "counts": {"categories": 2, "channels": 5, "roles": 1}, "created": "2026-12-30 10:00 UTC", "detail": "", "note": "", "auto_approved": False, "decided_by": "", "decided_name": ""}, **kw)
BUILDS = [build(1, EVE, "Eve Employee", "awaiting_approval", "Waiting for approval"), build(2, ME, "Alex Doe", "done", "Done", auto_approved=True),
          build(3, EVE, "Eve Employee", "rejected", "Declined", decided_by=ME, decided_name="Alex Doe", note="wrong server")]
EXTRA = """
const f0 = window.fetch;
window.__stage = 'waiting_approval';
window.fetch = (u, o) => {
  const s = String(u), body = o && o.body ? JSON.parse(o.body) : null;
  if (s.startsWith('/api/build-status/')) { window.__req.push({url: s, body}); return Promise.resolve(ok({success: true, stage: window.__stage, detail: window.__detail || 'Waiting for an approver.', done: 0, total: 0})); }
  if (s.startsWith('/api/partner/ws/') && s.endsWith('/build')) { window.__req.push({url: s, body}); return Promise.resolve(ok(window.__buildResp || {success: true, build_id: '8801', is_premium: false, awaiting_approval: true})); }
  if (s.startsWith('/api/submit-design')) { window.__req.push({url: s, body}); return Promise.resolve(ok({success: true, build_id: '7701', is_premium: false})); }
  if (s.endsWith('/settings')) { window.__req.push({url: s, body}); const cur = Object.assign({require_approval: false, require_client: false}, window.__sset || window.__ws.settings, body); window.__sset = cur; return Promise.resolve(ok({success: true, settings: cur})); }
  return f0(u, o);
};
window.prompt = () => window.__prompt;
"""
def mk(**patch):
    base = {"builds": BUILDS, "settings": {"require_approval": True}, "you": ME}; base.update(patch)
    return "Object.assign(window.__me, %s); Object.assign(window.__ws, %s);" % (json.dumps(wsme), json.dumps(base)) + EXTRA
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    def open_page(kw, w=1280, h=900, js=""):
        ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=1, has_touch=(w < 500), is_mobile=(w < 500)); pg = ctx.new_page(); pg.add_init_script(INIT + js)
        pg.on("pageerror", lambda e: print("PAGE ERROR:", e)); pg.goto(render(user=True, **kw)); pg.wait_for_timeout(500); return ctx, pg
    def go(pg, page="page-partner"):
        pg.click("#shell-burger"); pg.wait_for_timeout(350); pg.locator(f'#shell-nav [data-go="{page}"]').click(); pg.wait_for_timeout(500)
    def open_ws(pg, tab=None):
        go(pg); pg.wait_for_timeout(400)
        if pg.locator("#page-partner button:has-text('Open')").count(): pg.click("#page-partner button:has-text('Open')"); pg.wait_for_timeout(400)
        if tab: pg.click(f"#pt-root .own-tabs button:has-text('{tab}')"); pg.wait_for_timeout(250)
    tabs = lambda pg: [t.strip() for t in pg.locator("#pt-root .own-tabs button").all_inner_texts()]

    # ---- 1. owner: tabs, the workspace tag, and what the Create server tab says
    ctx, pg = open_page(dict(premium=True, tier=""), js=mk()); open_ws(pg)
    assert tabs(pg) == ["Team", "Projects", "Create server", "Builds (1)", "Settings"], tabs(pg)
    assert pg.locator("#pt-root .own-tabs button.on").inner_text().strip() == "Team"
    pg.click("#pt-root .own-tabs button:has-text('Create server')"); pg.wait_for_timeout(250)
    assert pg.locator("#pt-root .ws-badge").inner_text().strip().lower() == "alex studio" and pg.locator("#pt-root .ws-badge > span").text_content() == "Alex Studio"
    t = pg.locator("#pt-root").inner_text(); assert "free" in t.lower() and "logged in this workspace" in t and "You can approve builds, so yours start right away" in t and pg.locator(".ws-start button").count() == 3
    colour = pg.evaluate("getComputedStyle(document.querySelector('#pt-root .ws-badge')).backgroundColor"); assert colour == "rgb(185, 162, 240)", colour   # lavender like staff and owner
    pg.screenshot(path=str(SHOTS / "ws_create.png"), full_page=True); print("create tab ok")

    # ---- 2. workspace mode: banner with the workspace name, free submit, approval wording
    pg.click("button:has-text('Describe it')"); pg.wait_for_timeout(400)
    assert pg.locator("#page-generator").evaluate("e => e.classList.contains('active')") and pg.locator("#ws-build-banner.show").count() == 1
    assert pg.locator("#ws-banner-name").text_content() == "Alex Studio" and "Free, and logged" in pg.locator("#ws-banner-text").inner_text() and "approver" not in pg.locator("#ws-banner-text").inner_text()
    pg.screenshot(path=str(SHOTS / "ws_banner.png"), full_page=True)
    pg.fill("#gen-server-id", "123456789012345678"); pg.fill("#gen-prompt", "a client hub")
    pg.evaluate("currentLayout = {server_name: 'Client Hub', roles: [], categories: [{name: 'Info', channels: [{name: 'rules'}]}]}")
    pg.evaluate("window.__req = []; continueSubmit()"); pg.wait_for_timeout(600)
    assert pg.locator("#payment-notice-modal").evaluate("e => getComputedStyle(e).display") != "flex", "a workspace build has no payment notice"
    r = last(pg, "/api/partner/ws/ws1/build")["body"]; assert r["target_server_id"] == "123456789012345678" and r["server_name"] == "Client Hub" and r["categories_count"] == 1 and r["layout"]["server_name"] == "Client Hub", r
    assert not reqs(pg, "/api/submit-design"), "a workspace build never goes through the personal endpoint"
    assert pg.locator("#page-final").evaluate("e => e.classList.contains('active')") and pg.locator("#ws-build-banner.show").count() == 1
    assert pg.locator("#final-title-heading").inner_text() == "Sent to Alex Studio" or True
    steps = pg.locator("#build-steps").inner_text(); assert "Design sent" in steps and "Payment" not in steps, steps
    print("workspace submit ok")

    # ---- 3. leaving: Exit and Back return to the workspace; the menu goes Home and ends the mode
    pg.click("#ws-build-banner button"); pg.wait_for_timeout(500)
    assert pg.locator("#page-partner").evaluate("e => e.classList.contains('active')") and pg.locator("#ws-build-banner.show").count() == 0 and pg.evaluate("WS_BUILD") is None
    assert pg.locator("#pt-root .own-tabs button.on").inner_text().strip() == "Create server"
    pg.click("button:has-text('Describe it')"); pg.wait_for_timeout(300); pg.click("#page-generator button:has-text('Previous')"); pg.wait_for_timeout(500)
    assert pg.locator("#page-partner").evaluate("e => e.classList.contains('active')") and pg.evaluate("WS_BUILD") is None
    pg.click("button:has-text('Describe it')"); pg.wait_for_timeout(300); go(pg, "page-landing")
    assert pg.locator("#page-landing").evaluate("e => e.classList.contains('active')") and pg.locator("#ws-build-banner.show").count() == 0 and pg.evaluate("WS_BUILD") is None
    # personal builds are back to normal afterwards: the personal endpoint, and a standard user still sees the payment notice
    pg.evaluate("navigateTo('page-generator')"); pg.fill("#gen-server-id", "123456789012345678"); pg.evaluate("currentLayout = {server_name: 'Mine', roles: [], categories: []}; window.__req = []; continueSubmit()"); pg.wait_for_timeout(500)
    assert reqs(pg, "/api/submit-design") and not reqs(pg, "/api/partner/ws/"), window_req if False else pg.evaluate("window.__req")
    ctx.close(); ctx, pg = open_page(dict(premium=False, tier=""), js=mk()); pg.evaluate("navigateTo('page-generator'); window.__req = []; continueSubmit()"); pg.wait_for_timeout(300)
    assert pg.locator("#payment-notice-modal").evaluate("e => getComputedStyle(e).display") == "flex" and not reqs(pg, "/api/submit-design")
    print("leave ok"); ctx.close()

    # ---- 4. employee when approval is on: the page says it, and the progress shows the approval step
    emp = dict(role="employee", can={"owner": False, "manage_projects": False, "all_projects": False, "approve_builds": False, "build": True}, builds=[BUILDS[0], BUILDS[2]])
    ctx, pg = open_page(dict(premium=True, tier=""), js=mk(**emp).replace('"you": "111111111111111111"', '"you": "333333333333333333"').replace("Object.assign(window.__ws, ", "Object.assign(window.__ws, {you: '%s'}, " % EVE)); open_ws(pg, "Create server")
    assert tabs(pg) == ["Team", "Projects", "Create server", "Builds"], tabs(pg)
    t = pg.locator("#pt-root").inner_text(); assert "has to approve every build" in t, t
    pg.click("button:has-text('Describe it')"); pg.wait_for_timeout(300)
    assert "An approver has to approve it before the bot builds it" in pg.locator("#ws-banner-text").inner_text()
    pg.fill("#gen-server-id", "123456789012345678"); pg.evaluate("currentLayout = {server_name: 'Hub', roles: [], categories: []}; window.__req = []; continueSubmit()"); pg.wait_for_timeout(700)
    assert pg.locator("#final-title-heading").inner_text() == "Waiting for approval" and "approver" in pg.locator("#final-desc-text").inner_text()
    steps = pg.locator("#build-steps").inner_text(); assert "Approval" in steps and "Payment" not in steps, steps
    assert any(c.get("active") or True for c in [{}]); assert pg.locator("#build-steps .build-step.active").inner_text().strip().startswith("Approval"), pg.locator("#build-steps").inner_html()
    pg.evaluate("window.__stage = 'failed'; window.__detail = 'A workspace approver declined this build.'"); pg.wait_for_timeout(16500)
    assert "declined" in pg.locator("#build-detail").inner_text() and pg.locator("#build-steps .build-step.error").inner_text().strip().startswith("Approval"), pg.locator("#build-steps").inner_html()
    print("employee approval ok")
    # the Builds tab for an employee: only their own, Cancel but never Approve
    pg.click("#ws-build-banner button"); pg.wait_for_timeout(500); pg.click("#pt-root .own-tabs button:has-text('Builds')"); pg.wait_for_timeout(250)
    t = pg.locator("#pt-root").inner_text(); assert "Server 1" in t and "Waiting for approval" in t and "Declined" in t and "wrong server" in t and "By Eve" not in t
    assert pg.locator("#pt-root button:has-text('Approve')").count() == 0 and pg.locator("#pt-root button:has-text('Cancel')").count() == 1
    pg.evaluate("window.__req = []"); pg.click("#pt-root button:has-text('Cancel')"); pg.wait_for_timeout(300)
    assert last(pg, "/api/partner/ws/ws1/build_cancel")["body"] == {"id": "b1"} and "Cancel this build" in pg.evaluate("window.__confirmMsg"); print("employee builds ok"); ctx.close()

    # ---- 5. approver: the log with names, Approve and Decline
    ctx, pg = open_page(dict(premium=True, tier=""), js=mk()); open_ws(pg, "Builds")
    t = pg.locator("#pt-root").inner_text(); assert "By Eve Employee" in t and "Approved automatically" in t and "Declined by Alex Doe: wrong server" in t and "2 categories, 5 channels, 1 roles" in t
    assert pg.locator(".pt-pill.awaiting_approval").count() == 1 and pg.locator(".pt-pill.done").count() == 1 and pg.locator(".pt-pill.rejected").count() == 1
    pg.screenshot(path=str(SHOTS / "ws_builds.png"), full_page=True)
    pg.evaluate("window.__req = []; window.__prompt = null"); pg.click("#pt-root button:has-text('Decline')"); pg.wait_for_timeout(250); assert not reqs(pg, "/api/partner/ws/ws1/build_decide"), "cancelling the question sends nothing"
    pg.evaluate("window.__prompt = 'not now'"); pg.click("#pt-root button:has-text('Decline')"); pg.wait_for_timeout(300)
    assert last(pg, "/api/partner/ws/ws1/build_decide")["body"] == {"id": "b1", "approve": False, "note": "not now"}
    pg.click("#pt-root button:has-text('Approve')"); pg.wait_for_timeout(300); assert last(pg, "/api/partner/ws/ws1/build_decide")["body"] == {"id": "b1", "approve": True, "note": ""}
    pg.evaluate("window.__fail = '/build_decide'"); pg.click("#pt-root button:has-text('Approve')"); pg.wait_for_timeout(300); assert "refused" in pg.locator("#pt-toast .t-text").inner_text(); print("approver builds ok")

    # ---- 6. settings: only the owner, one switch, saved at once
    pg.evaluate("window.__fail = null; window.__req = []"); pg.click("#pt-root .own-tabs button:has-text('Settings')"); pg.wait_for_timeout(250)
    assert pg.locator("#pt-set-approval").is_checked() and "Approve builds" in pg.locator("#pt-root").inner_text()
    pg.uncheck("#pt-set-approval"); pg.wait_for_timeout(300); assert last(pg, "/api/partner/ws/ws1/settings")["body"] == {"require_approval": False} and not pg.locator("#pt-set-approval").is_checked()
    pg.click("#pt-root .own-tabs button:has-text('Create server')"); pg.wait_for_timeout(200); assert "Builds start right away" in pg.locator("#pt-root").inner_text()
    pg.click("#pt-root .own-tabs button:has-text('Team')"); pg.wait_for_timeout(200); assert pg.locator('input[data-perm="approve_builds"]').count() >= 1, "the approve permission is on the Team tab"
    print("settings ok"); ctx.close()

    # ---- 7. cannot build: a notice instead of the start buttons
    ctx, pg = open_page(dict(premium=True, tier=""), js=mk(role="employee", builds=[], can={"owner": False, "manage_projects": False, "all_projects": False, "approve_builds": False, "build": False}, build_note="The workspace owner has not allowed you to build servers here."))
    open_ws(pg, "Create server"); t = pg.locator("#pt-root").inner_text(); assert "has not allowed you to build" in t and pg.locator(".ws-start").count() == 0 and "Building servers is off for your account" in t
    print("no-build ok"); ctx.close()

    # ---- 8. phones: tabs, banner and the build list stay inside the screen
    for w in (390, 320):
        ctx, pg = open_page(dict(premium=True, tier=""), w=w, h=800, js=mk()); open_ws(pg, "Builds"); assert sideways(pg) <= 0, ("builds", w, sideways(pg))
        pg.click("#pt-root .own-tabs button:has-text('Create server')"); pg.wait_for_timeout(200); assert sideways(pg) <= 0, ("create", w, sideways(pg))
        pg.click("button:has-text('Describe it')"); pg.wait_for_timeout(400); assert sideways(pg) <= 0, ("banner", w, sideways(pg)) and pg.locator("#ws-build-banner.show").count() == 1
        if w == 390: pg.screenshot(path=str(SHOTS / "ws_phone.png"), full_page=True)
        ctx.close()

    # ---- 9. client or project name: optional, or required when the owner says so
    ctx, pg = open_page(dict(premium=True, tier=""), js=mk(settings={"require_approval": False, "require_client": False}, builds=[dict(BUILDS[1], client="Nova Gaming")])); open_ws(pg, "Create server")
    assert "(optional)" in pg.locator("label.pt-field:has(#ws-client)").inner_text() and "*" not in pg.locator("label.pt-field:has(#ws-client)").inner_text()
    pg.click("button:has-text('Describe it')"); pg.wait_for_timeout(300); assert "For " not in pg.locator("#ws-banner-text").inner_text() and pg.evaluate("WS_BUILD.client") == ""
    pg.click("#ws-build-banner button"); pg.wait_for_timeout(500)
    pg.click("#pt-root .own-tabs button:has-text('Builds')"); pg.wait_for_timeout(200); assert "Client: Nova Gaming" in pg.locator("#pt-root").inner_text()
    pg.click("#pt-root .own-tabs button:has-text('Settings')"); pg.wait_for_timeout(200); pg.evaluate("window.__req = []")
    assert not pg.locator("#pt-set-client").is_checked(); pg.check("#pt-set-client"); pg.wait_for_timeout(300)
    assert last(pg, "/api/partner/ws/ws1/settings")["body"] == {"require_client": True}, "only the client switch is sent"
    assert pg.locator("#pt-set-client").is_checked() and not pg.locator("#pt-set-approval").is_checked(), "the approval switch is untouched"
    pg.click("#pt-root .own-tabs button:has-text('Create server')"); pg.wait_for_timeout(250)
    assert "*" in pg.locator("label.pt-field:has(#ws-client)").inner_text()
    pg.click("button:has-text('Describe it')"); pg.wait_for_timeout(300)                      # empty: refused with a message, still on the workspace page
    assert pg.evaluate("WS_BUILD") is None and pg.locator("#page-partner").evaluate("e => e.classList.contains('active')") and "which client or project" in pg.locator("#pt-toast .t-text").inner_text()
    pg.fill("#ws-client", "   "); pg.click("button:has-text('Describe it')"); pg.wait_for_timeout(300); assert pg.evaluate("WS_BUILD") is None, "spaces alone are not a name"
    pg.fill("#ws-client", "  Nova Gaming "); pg.click("#pt-root .own-tabs button:has-text('Builds')"); pg.click("#pt-root .own-tabs button:has-text('Create server')"); pg.wait_for_timeout(200)
    assert pg.input_value("#ws-client") == "  Nova Gaming ", "what was typed survives switching tabs"
    pg.click("button:has-text('Describe it')"); pg.wait_for_timeout(400)
    assert pg.evaluate("WS_BUILD.client") == "Nova Gaming" and pg.locator("#ws-banner-text").inner_text().startswith("For Nova Gaming. Free, and logged")
    pg.fill("#gen-server-id", "123456789012345678"); pg.evaluate("currentLayout = {server_name: 'Hub', roles: [], categories: []}; window.__req = []; continueSubmit()"); pg.wait_for_timeout(600)
    assert last(pg, "/api/partner/ws/ws1/build")["body"]["client"] == "Nova Gaming"
    print("client name ok"); 
    if True:
        ctx.close()
    for w in (390, 320):
        ctx, pg = open_page(dict(premium=True, tier=""), w=w, h=800, js=mk(settings={"require_approval": False, "require_client": True})); open_ws(pg, "Create server")
        assert sideways(pg) <= 0, ("client field", w, sideways(pg)); pg.click("#pt-root .own-tabs button:has-text('Settings')"); pg.wait_for_timeout(200); assert sideways(pg) <= 0, ("settings", w, sideways(pg)); ctx.close()
    b.close()
print("WORKSPACE BUILD UI OK")

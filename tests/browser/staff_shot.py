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
window.__req = []; window.__confirm = true; window.__alerts = [];
window.confirm = m => { window.__confirmMsg = m; return window.__confirm; };
window.__overview = {success: true, guilds: [{id: '111111111111111111', name: 'TE Community', channels: [{id: '100000000000000001', name: 'general'}, {id: '100000000000000002', name: 'rules'}]},
                                          {id: '222222222222222222', name: 'Second', channels: []}], lockdown: {on: false, message: '', by: '', at: null, auto: false}};
window.__jobResult = {status: 'done', result: 'Warned Sam (777777777777777777). Case #4. They were told by DM.'};
const realFetch = window.fetch.bind(window);
window.fetch = function (url, opt) {
  const u = String(url), body = opt && opt.body ? JSON.parse(opt.body) : null;
  const ok = (b, status) => new Response(JSON.stringify(b), {status: status || 200, headers: {'Content-Type': 'application/json'}});
  window.__req.push({url: u, body});
  if (u.startsWith('/api/staff/overview')) return Promise.resolve(ok(window.__overview));
  if (u.startsWith('/api/staff/lockdown')) { window.__overview.lockdown = {on: body.on, message: body.message, by: 'Me', at: 1735000000, auto: false}; return Promise.resolve(ok({success: true, on: body.on})); }
  if (u === '/api/staff/job') return Promise.resolve(body.params.user_id === '000000000000000000' ? ok({success: false, error: 'Nope.'}, 403) : ok({success: true, id: 'job1'}));
  if (u.startsWith('/api/staff/job/')) return Promise.resolve(ok(window.__jobResult));
  if (u.startsWith('/api/owner/staffpanel')) { if (body) return Promise.resolve(ok({success: true, guilds: body.guilds})); return Promise.resolve(ok({success: true, selected: ['111111111111111111'], available: [{id: '111111111111111111', name: 'TE Community', members: 5}, {id: '222222222222222222', name: 'Second', members: 9}]})); }
  if (u.startsWith('/api/owner/staff-log')) return Promise.resolve(ok({items: [{at: 1735000000, by: 'Sam Staff', type: 'staff_mod', action: 'ban', user_id: '777777777777777777', guild_id: '1', status: 'done', result: 'Banned X'}, {at: 1734990000, by: 'Sam Staff', type: 'staff_channel', action: 'lock', user_id: '1', status: 'error', result: 'I need Manage Channels'}]}));
  return Promise.resolve(ok({success: true, items: [], templates: [], guilds: []}));
};
window.alert = m => window.__alerts.push(String(m));
"""
def reqs(pg, prefix): return [r for r in pg.evaluate("window.__req") if r["url"].startswith(prefix) and not (prefix == "/api/staff/job" and r["url"] != prefix)]
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    def open_page(kw, w=1280, h=860):
        ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, has_touch=(w < 500), is_mobile=(w < 500)); pg = ctx.new_page(); pg.add_init_script(INIT)
        pg.on("pageerror", lambda e: print("PAGE ERROR:", e, getattr(e, "stack", ""))); pg.goto(render(user=True, **kw)); pg.wait_for_timeout(600); return ctx, pg

    # ---- 1. who sees the Staff page and menu button
    ctx, pg = open_page(dict(premium=False, tier="")); assert pg.locator("#page-staff").count() == 0 and pg.locator('[data-go="page-staff"]').count() == 0, "standard members see nothing of it"; ctx.close()
    ctx, pg = open_page(dict(premium=True, tier="staff")); assert pg.locator('#shell-nav [data-go="page-staff"]').count() == 1 and pg.locator('[data-go="page-owner"]').count() == 0; print("visibility ok")

    # ---- 2. open it: lockdown state, server list, tools
    pg.click("#shell-burger"); pg.wait_for_timeout(450); pg.locator('#shell-nav [data-go="page-staff"]').click(); pg.wait_for_timeout(500)
    assert pg.locator("#page-staff").evaluate("e => e.classList.contains('active')")
    assert "The website is open." in pg.locator("#st-lock-state").inner_text()
    assert pg.locator("#st-lock").is_enabled() and pg.locator("#st-unlock").is_disabled()
    assert pg.locator("#st-guild option").all_inner_texts() == ["TE Community", "Second"]
    assert pg.locator("#st-chan option").all_inner_texts() == ["# general", "# rules"]
    pg.select_option("#st-guild", "222222222222222222"); assert pg.locator("#st-chan option").all_inner_texts() == ["No channels listed yet"]
    pg.select_option("#st-guild", "111111111111111111")
    # ---- 3. fields follow the action
    def vis(i): return pg.locator("#" + i).is_visible()
    pg.select_option("#st-action", "warn"); assert vis("st-reason-wrap") and vis("st-note-wrap") and not vis("st-dur-wrap") and not vis("st-days-wrap")
    pg.select_option("#st-action", "mute"); assert vis("st-dur-wrap") and not vis("st-days-wrap")
    pg.select_option("#st-action", "ban"); assert vis("st-days-wrap") and not vis("st-dur-wrap")
    pg.select_option("#st-action", "unmute"); assert not vis("st-reason-wrap") and vis("st-note-wrap")
    pg.select_option("#st-action", "unban"); assert not vis("st-reason-wrap") and not vis("st-note-wrap")
    print("page ok")

    # ---- 4. moderate: bad id never reaches the server; good one sends the right request and shows the result
    pg.select_option("#st-action", "warn"); pg.fill("#st-user", "12345"); pg.click("#st-mod-go"); pg.wait_for_timeout(100)
    assert not reqs(pg, "/api/staff/job") and "valid" in pg.locator("#st-toast .t-text").inner_text() or "Discord ID" in pg.locator("#st-toast .t-text").inner_text()
    pg.fill("#st-user", "777777777777777777"); pg.fill("#st-reason", "spam"); pg.fill("#st-note", "please stop"); pg.click("#st-mod-go"); pg.wait_for_timeout(1500)
    r = [x for x in reqs(pg, "/api/staff/job") if x["body"]][0]["body"]
    assert r["type"] == "staff_mod" and r["params"]["guild_id"] == "111111111111111111" and r["params"]["action"] == "warn" and r["params"]["user_id"] == "777777777777777777" and r["params"]["reason"] == "spam" and r["params"]["message"] == "please stop", r
    assert "Case #4" in pg.locator("#st-toast .t-text").inner_text() and pg.locator("#st-reason").input_value() == "" and pg.locator("#st-mod-go").is_enabled()
    # ban asks first; saying no sends nothing
    n = len(reqs(pg, "/api/staff/job")); pg.select_option("#st-action", "ban"); pg.evaluate("window.__confirm = false"); pg.click("#st-mod-go"); pg.wait_for_timeout(200)
    assert len(reqs(pg, "/api/staff/job")) == n and "Ban 777777777777777777" in pg.evaluate("window.__confirmMsg")
    pg.evaluate("window.__confirm = true"); pg.select_option("#st-days", "7"); pg.click("#st-mod-go"); pg.wait_for_timeout(1500)
    r = reqs(pg, "/api/staff/job")[-1]["body"]["params"]; assert r["action"] == "ban" and r["delete_days"] == "7"
    # a refused request and a bot error show a problem, and the button comes back
    pg.fill("#st-user", "000000000000000000"); pg.click("#st-mod-go"); pg.wait_for_timeout(400)
    assert "Nope." in pg.locator("#st-toast .t-text").inner_text() and pg.locator("#st-toast").evaluate("e => e.classList.contains('err')") and pg.locator("#st-mod-go").is_enabled()
    pg.evaluate("window.__jobResult = {status: 'error', result: 'That person is a server administrator.'}"); pg.fill("#st-user", "777777777777777777"); pg.click("#st-mod-go"); pg.wait_for_timeout(1500)
    assert "administrator" in pg.locator("#st-toast .t-text").inner_text() and pg.locator("#st-mod-go").is_enabled()
    pg.evaluate("window.__jobResult = {status: 'done', result: 'Locked #general.'}")
    print("moderate ok")

    # ---- 5. channel tools
    pg.select_option("#st-chan", "100000000000000002"); pg.select_option("#st-chan-action", "slowmode"); assert vis("st-chan-dur-wrap"); pg.fill("#st-chan-dur", "30s"); pg.click("button:has-text('Do it') >> nth=1"); pg.wait_for_timeout(1500)
    r = reqs(pg, "/api/staff/job")[-1]["body"]; assert r["type"] == "staff_channel" and r["params"]["channel_id"] == "100000000000000002" and r["params"]["action"] == "slowmode" and r["params"]["duration"] == "30s", r
    print("channel ok")

    # ---- 6. cases: look up, list, remove
    pg.evaluate("""window.__jobResult = {status: 'done', result: JSON.stringify({user_id: '777777777777777777', name: 'Sam <b>x</b>', total: 2, cases: [
        {case_id: 4, action: 'warn', label: 'Warn', reason: 'spam <script>alert(1)</script>', duration: null, moderator_id: '200', at: 1735000000},
        {case_id: 2, action: 'mute', label: 'Mute (Timeout)', reason: 'calm', duration: '2h', moderator_id: '200', at: 1734000000}]})}""")
    pg.fill("#st-case-user", "777777777777777777"); pg.click("text=Look up"); pg.wait_for_timeout(1500)
    html = pg.locator("#st-cases").inner_html(); assert pg.locator("#st-cases .st-case").count() == 2 and "#4 Warn" in html and "(2h)" in html
    assert "<script>" not in html and "&lt;script&gt;" in html and "<b>x</b>" not in html, "names and reasons are shown as plain text"
    pg.evaluate("window.__jobResult = {status: 'done', result: 'Removed case #4 (Warn) from the log. This does not undo the punishment itself.'}"); n = len(reqs(pg, "/api/staff/job"))
    pg.evaluate("window.__confirm = false"); pg.locator(".st-case button >> nth=0").click(); pg.wait_for_timeout(200); assert len(reqs(pg, "/api/staff/job")) == n
    pg.evaluate("window.__confirm = true"); pg.locator(".st-case button >> nth=0").click(); pg.wait_for_timeout(1500)
    sent = [x["body"] for x in reqs(pg, "/api/staff/job") if x["body"]]; assert any(x["type"] == "staff_case_remove" and x["params"]["case_id"] == "4" for x in sent), sent[-3:]
    assert not pg.evaluate("window.__alerts"), pg.evaluate("window.__alerts")
    print("cases ok")

    # ---- 7. lockdown
    pg.evaluate("window.__confirm = false"); pg.click("#st-lock"); pg.wait_for_timeout(200); assert not reqs(pg, "/api/staff/lockdown")
    pg.evaluate("window.__confirm = true"); pg.fill("#st-lock-msg", "Back in 10 minutes"); pg.click("#st-lock"); pg.wait_for_timeout(900)
    assert reqs(pg, "/api/staff/lockdown")[0]["body"] == {"on": True, "message": "Back in 10 minutes"}
    assert "locked by Me" in pg.locator("#st-lock-state").inner_text() and pg.locator("#st-lock").is_disabled() and pg.locator("#st-unlock").is_enabled()
    pg.click("#st-unlock"); pg.wait_for_timeout(900); assert reqs(pg, "/api/staff/lockdown")[1]["body"]["on"] is False and "The website is open." in pg.locator("#st-lock-state").inner_text() and pg.locator("#st-lock-msg").input_value() == ""
    pg.evaluate("window.__overview.lockdown = {on: true, message: 'x', by: '', at: null, auto: true}"); pg.evaluate("stLoad()"); pg.wait_for_timeout(400)
    assert "automatically" in pg.locator("#st-lock-state").inner_text() and pg.locator("#st-unlock").is_disabled(), "the automatic lockdown cannot be lifted here"
    pg.evaluate("window.__overview.lockdown = {on: false, message: '', by: '', at: null, auto: false}")
    print("lockdown ok")

    # ---- 8. no server switched on: the tools hide, the lock stays
    pg.evaluate("window.__overview.guilds = []; stLoad()"); pg.wait_for_timeout(400)
    assert vis("st-empty") and vis("st-tools") and not vis("st-guild") and vis("st-lock"), "tools stay visible but paused with no server"
    assert pg.evaluate("document.getElementById('st-tools').hasAttribute('inert') && document.getElementById('st-tools').classList.contains('st-off')")
    assert not vis("st-empty-go"), "a plain staff member has no Choose servers button"
    pg.screenshot(path=f"{SP}/staff_paused.png")
    pg.evaluate("window.__overview.guilds = [{id: '111111111111111111', name: 'TE Community', channels: []}]"); ctx.close()
    print("empty state ok")

    # ---- 9. phone layouts
    for name, kw, (w, h) in {"staff phone": (dict(premium=True, tier="staff")), "owner phone": (dict(premium=True, tier="owner", owner=True))}.items() and [("staff_phone", dict(premium=True, tier="staff"), (390, 844)), ("owner_phone", dict(premium=True, tier="owner", owner=True), (390, 844)), ("owner_tiny", dict(premium=True, tier="owner", owner=True), (320, 640)), ("staff_desk", dict(premium=True, tier="staff"), (1280, 860))]:
        ctx, pg = open_page(kw, w, h); pg.evaluate("openStaff()"); pg.wait_for_timeout(700)
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (name, "sideways", pg.evaluate("document.documentElement.scrollWidth"))
        if w < 500:
            pg.click("#shell-burger"); pg.wait_for_timeout(450)
            btns = pg.evaluate("[...document.querySelectorAll('#shell-nav .shell-links button')].filter(b => b.offsetParent).map(b => {const r = b.getBoundingClientRect(); return [b.innerText.trim(), Math.round(r.left), Math.round(r.right)]})")
            assert all(l >= 0 and r <= w + 1 for _, l, r in btns), (name, btns); print(name, "menu:", len(btns), "buttons all inside the screen")
            pg.click("#shell-burger"); pg.wait_for_timeout(400)
        pg.screenshot(path=f"{SP}/staff_{name}.png", full_page=(name == "staff_desk")); ctx.close()

    # ---- 10. Owner Panel: Staff panel tab
    ctx, pg = open_page(dict(premium=True, tier="owner", owner=True)); pg.evaluate("openOwner(); ownTab('staff')"); pg.wait_for_timeout(800)
    assert pg.locator("#own-staff").evaluate("e => e.classList.contains('on')") and pg.locator('#own-tabs button[data-tab="staff"]').is_visible()
    boxes = pg.locator("#sp-list input[type=checkbox]"); assert boxes.count() == 2 and boxes.nth(0).is_checked() and not boxes.nth(1).is_checked()
    assert "Sam Staff" in pg.locator("#sp-log").inner_text() and "ban" in pg.locator("#sp-log").inner_text() and "(failed)" in pg.locator("#sp-log").inner_text()
    boxes.nth(1).check(); pg.fill("#sp-extra", "abc"); pg.click("#own-staff button:has-text(\"Add\")"); pg.wait_for_timeout(100); assert "not a server ID" in pg.locator("#own-toast .t-text").inner_text()
    pg.fill("#sp-extra", "333333333333333333"); pg.click("#own-staff button:has-text(\"Add\")"); assert pg.locator("#sp-list input[type=checkbox]").count() == 3
    pg.click("#own-staff button:has-text(\"Save\")"); pg.wait_for_timeout(500)
    saved = [x for x in reqs(pg, "/api/owner/staffpanel") if x["body"]][0]["body"]["guilds"]; assert sorted(saved) == ["111111111111111111", "222222222222222222", "333333333333333333"], saved
    assert "3 servers" in pg.locator("#own-toast .t-text").inner_text()
    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"); pg.screenshot(path=f"{SP}/staff_owner_tab.png"); ctx.close()
    ctx, pg = open_page(dict(premium=True, tier="owner", owner=True), 390, 844); pg.evaluate("openOwner(); ownTab('staff')"); pg.wait_for_timeout(600)
    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"); pg.screenshot(path=f"{SP}/staff_owner_tab_phone.png"); ctx.close()
    print("owner tab ok")
    b.close()
print("STAFF PAGE OK")

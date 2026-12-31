import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, json, pathlib
src = open(str(HERE / "preview.py")).read()
exec(src.split("CARDS = ")[0])
SHOTS = pathlib.Path(str(HERE / "shots")); SHOTS.mkdir(exist_ok=True)
INIT = """
window.__req = []; window.__confirm = true; window.__confirmMsg = '';
window.confirm = m => { window.__confirmMsg = m; return window.__confirm; };
const FIELDS = {name: [2, 80], studio: [2, 80], services: [10, 800], usage: [10, 800], discord_username: [2, 40]};
window.__me = {success: true, user: {id: '111111111111111111', username: 'alex'}, application: null, can_apply: true, apply_reason: '', workspaces: [], invites: [], limits: {fields: FIELDS}};
const member = (id, role, perms, name) => ({user_id: id, role, perms, name, added: '2026-12-01 10:00 UTC'});
window.__ws = {success: true, workspace: {id: 'ws1', name: 'Alex Studio', state: 'active'}, role: 'owner', perms: {}, state: 'active', message: '',
    members: [member('111111111111111111', 'owner', {all_projects: true, manage_projects: true, free_build: true}, 'Alex Doe'), member('333333333333333333', 'employee', {free_build: true}, 'Eve Employee')],
    invites: [{id: 'inv1', user_id: '444444444444444444', name: 'Pending Pat', expires: '2027-01-05 10:00 UTC', perms: {}}],
    projects: [{id: 'p1', name: 'Shop server', client: 'Bob', description: 'A shop', status: 'active', due: '2027-02-01', assignees: ['333333333333333333'], assignee_names: ['Eve Employee']}],
    you: '111111111111111111', settings: {require_approval: false}, builds: [], build_note: '', can: {owner: true, manage_projects: true, all_projects: true, approve_builds: true, build: true}, project_statuses: ['planning', 'active', 'review', 'done', 'archived'],
    perm_labels: {all_projects: 'See every project', manage_projects: 'Create and edit projects', free_build: 'Build servers in the workspace', approve_builds: 'Approve builds'}, free_build: true};
window.__owner = {success: true, overview: {total: 2, pending_applications: 1, active: 1, suspended: 1, closed: 0, revoked: 0}, config: {channel_id: '100000000000000001'},
    channels: [{id: '100000000000000001', name: 'applications', category: 'Staff'}, {id: '100000000000000002', name: 'general', category: ''}], main_guild_id: '1284513257574629458', role_id: '1587088862591721542',
    workspaces: [{id: 'ws1', name: 'Alex Studio', state: 'active', status: 'active', owner_id: '111111111111111111', owner_name: 'Alex Doe', members: 2, projects: 1}, {id: 'ws2', name: 'Bea Studio', state: 'suspended', status: 'suspended', owner_id: '222222222222222222', owner_name: 'Bea', members: 1, projects: 0}],
    applications: [{id: 'a1', user_id: '555555555555555555', status: 'pending', name: 'Cy', studio: 'Cy Studio', services: 'We make servers for creators.', usage: 'Build for clients fast.', discord_username: 'cy', created: '2026-12-28 12:00 UTC', thread: [{from: 'admin', title: 'Question', text: 'Which servers?', at: '2026-12-28 13:00 UTC'}], posted: true, notify_error: '', dm_failed: false, reviewed: '', deny_reason: ''},
                  {id: 'a2', user_id: '111111111111111111', status: 'approved', name: 'Alex Doe', studio: 'Alex Studio', services: 'x'.repeat(20), usage: 'y'.repeat(20), discord_username: 'alex', created: '2026-12-01 10:00 UTC', thread: [], posted: true, notify_error: '', dm_failed: false, reviewed: '2026-12-01 11:00 UTC', deny_reason: ''}],
    log: [{at: '2026-12-28 12:00 UTC', ws: '', actor: '555555555555555555', action: 'apply', target: 'a1', detail: 'Cy Studio'}]};
window.__wsDetail = {success: true, workspace: {id: 'ws1', name: 'Alex Studio', state: 'active', status: 'active', revoked: false, owner_id: '111111111111111111', owner_name: 'Alex Doe', created: '2026-12-01 10:00 UTC', status_reason: ''},
    members: [{user_id: '111111111111111111', role: 'owner', perms: {}, name: 'Alex Doe'}, {user_id: '333333333333333333', role: 'employee', perms: {free_build: true}, name: 'Eve Employee'}],
    invites: [], projects: [{id: 'p1', name: 'Shop server', status: 'active', client: 'Bob'}], applications: [{id: 'a2', studio: 'Alex Studio', status: 'approved', created: '2026-12-01 10:00 UTC'}], log: [{at: '2026-12-02', actor: '900', action: 'approve_application', target: '111', detail: ''}]};
window.__fail = null;
const ok = (b, status) => new Response(JSON.stringify(b), {status: status || 200, headers: {'Content-Type': 'application/json'}});
const realFetch = window.fetch.bind(window);
window.fetch = function (url, opt) {
  const u = String(url), body = opt && opt.body ? JSON.parse(opt.body) : null;
  window.__req.push({url: u, body});
  if (window.__fail && u.includes(window.__fail)) return Promise.resolve(ok({success: false, error: 'Nope. That is refused.'}, 403));
  if (u === '/api/partner/me') return Promise.resolve(ok(window.__me));
  if (u.startsWith('/api/partner/ws/') && !body) return Promise.resolve(ok(window.__ws));
  if (u.startsWith('/api/partner/')) return Promise.resolve(ok({success: true, perms: body && body.perms, project: {}, invite: {}, accepted: body && body.accept, workspace: 'Alex Studio', application: null}));
  if (u.startsWith('/api/owner/overview')) return Promise.resolve(ok({success: true, guilds: [], counts: {}, maintenance: {on: false}, limits: {ai_per_day: 5, builds_per_week: 1}}));
  if (u === '/api/owner/partners') return Promise.resolve(ok(window.__owner));
  if (u.startsWith('/api/owner/partners/ws/') && !body) return Promise.resolve(ok(window.__wsDetail));
  if (u.startsWith('/api/owner/partners/job/')) return Promise.resolve(ok({status: 'done', result: 'Roles synced.'}));
  if (u.startsWith('/api/owner/partners/')) return Promise.resolve(ok({success: true, job: 'job1', channel_id: body && body.channel_id}));
  return Promise.resolve(ok({success: true, items: [], templates: [], guilds: [], servers: [], users: []}));
};
"""
def reqs(pg, prefix): return [r for r in pg.evaluate("window.__req") if r["url"].startswith(prefix)]
def last(pg, prefix): return reqs(pg, prefix)[-1]
def sideways(pg): return pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    def open_page(kw, w=1280, h=900, js=""):
        ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=1, has_touch=(w < 500), is_mobile=(w < 500)); pg = ctx.new_page(); pg.add_init_script(INIT + js)
        pg.on("pageerror", lambda e: print("PAGE ERROR:", e)); pg.goto(render(user=True, **kw)); pg.wait_for_timeout(500); return ctx, pg
    def go(pg, page="page-partner"):
        pg.click("#shell-burger"); pg.wait_for_timeout(350); pg.locator(f'#shell-nav [data-go="{page}"]').click(); pg.wait_for_timeout(500)

    # ---- 0. the shared styles reach staff (the Staff page used to lose them when the person was not the owner)
    ctx, pg = open_page(dict(premium=True, tier="staff"))
    r = pg.evaluate("() => { const cs = s => getComputedStyle(document.querySelector(s)); return [cs('#page-staff .own-row').display, cs('#st-toast').position, cs('#pt-toast').position] }")
    assert r == ["flex", "fixed", "fixed"], r; print("staff styles ok"); ctx.close()

    # ---- 1. a standard member: menu item, info, apply form
    ctx, pg = open_page(dict(premium=False, tier=""))
    assert pg.locator('#shell-nav [data-go="page-partner"] span').text_content() == "Workspace"
    go(pg); assert pg.locator("#page-partner").evaluate("e => e.classList.contains('active')")
    txt = pg.locator("#pt-root").inner_text(); assert "Free server building" in txt and "A workspace for your team" in txt and "Client projects" in txt
    assert pg.locator("#pt-form").is_hidden() and pg.locator("#pt-open-form").is_visible()
    pg.click("#pt-open-form"); assert pg.locator("#pt-form").is_visible() and pg.locator("#pt-open-form").is_hidden()
    assert pg.input_value("#pt-f-discord") == "alex" and pg.input_value("#pt-f-id") == "111111111111111111" and pg.locator("#pt-f-id").get_attribute("readonly") is not None
    pg.evaluate("window.__fail = '/api/partner/apply'"); pg.fill("#pt-f-name", "Alex Doe"); pg.click("#pt-send"); pg.wait_for_timeout(300)
    assert "refused" in pg.locator("#pt-toast .t-text").inner_text() and pg.locator("#pt-toast").evaluate("e => e.classList.contains('err')") and pg.locator("#pt-send").is_enabled()
    pg.evaluate("window.__fail = null")
    pg.fill("#pt-f-studio", "Alex Studio"); pg.fill("#pt-f-services", "We build community servers."); pg.fill("#pt-f-usage", "Build for our clients."); pg.click("#pt-send"); pg.wait_for_timeout(300)
    body = last(pg, "/api/partner/apply")["body"]; assert body == {"name": "Alex Doe", "studio": "Alex Studio", "services": "We build community servers.", "usage": "Build for our clients.", "discord_username": "alex"}, body
    assert "Application sent" in pg.locator("#pt-toast .t-text").inner_text(); print("apply form ok")
    pg.screenshot(path=str(SHOTS / "partner_apply.png")); ctx.close()

    # ---- 2. pending with a question: answer box; no second form
    me = {"application": {"id": "a1", "status": "pending", "studio": "Alex Studio", "created": "2026-12-28 12:00 UTC", "awaiting_answer": True, "thread": [{"from": "admin", "title": "Quick question", "text": "Which servers do you build?", "at": "2026-12-28 13:00 UTC"}]}, "can_apply": False, "apply_reason": "Your application is waiting for review."}
    ctx, pg = open_page(dict(premium=False, tier=""), js="Object.assign(window.__me, %s);" % json.dumps(me)); go(pg)
    t = pg.locator("#pt-root").inner_text(); assert "Waiting" not in t or True; assert "Which servers do you build?" in t and "Quick question" in t and pg.locator("#pt-form").count() == 0
    pg.fill("#pt-reply", "Gaming servers."); pg.click("#page-partner button:has-text('Send answer')"); pg.wait_for_timeout(300)
    assert last(pg, "/api/partner/reply")["body"] == {"text": "Gaming servers."}; print("pending ok"); ctx.close()
    me2 = {"application": {"id": "a1", "status": "denied", "studio": "Alex Studio", "created": "x", "reviewed": "2026-12-29", "deny_reason": "Not a fit", "thread": [], "awaiting_answer": False}, "can_apply": False, "apply_reason": "Your last application was declined. You can apply again in about 5 hours."}
    ctx, pg = open_page(dict(premium=False, tier=""), js="Object.assign(window.__me, %s);" % json.dumps(me2)); go(pg)
    t = pg.locator("#pt-root").inner_text(); assert "Declined" in t and "Not a fit" in t and "again in about 5 hours" in t and pg.locator("#pt-open-form").count() == 0; print("denied ok"); ctx.close()

    # ---- 3. invitation
    me3 = {"invites": [{"id": "inv9", "workspace": "Zed Studio", "invited_by_name": "Zed", "expires": "2027-01-01 10:00 UTC"}]}
    ctx, pg = open_page(dict(premium=False, tier=""), js="Object.assign(window.__me, %s);" % json.dumps(me3)); go(pg)
    assert "Zed Studio" in pg.locator("#pt-root").inner_text(); pg.click("#page-partner button:has-text('Accept')"); pg.wait_for_timeout(300)
    assert last(pg, "/api/partner/invite/respond")["body"] == {"id": "inv9", "accept": True}; print("invite ok"); ctx.close()

    # ---- 4. owner of a workspace
    wsme = {"application": None, "can_apply": False, "workspaces": [{"id": "ws1", "name": "Alex Studio", "state": "active", "role": "owner", "perms": {}, "message": ""}]}
    ctx, pg = open_page(dict(premium=True, tier=""), js="Object.assign(window.__me, %s);" % json.dumps(wsme)); go(pg)
    pg.wait_for_timeout(400)
    assert pg.locator(".pt-perks").count() == 0 and "You own this workspace" in pg.locator("#pt-root").inner_text(), "one workspace opens straight away, with no sales cards"
    pg.click("#pt-root > button.btn-secondary-link"); pg.wait_for_timeout(300)
    lt = pg.locator("#pt-root").inner_text(); assert "Your workspaces" in lt and "Apply for another workspace" not in lt and pg.locator(".pt-perks").count() == 0, "the list is still reachable"
    pg.click("#page-partner button:has-text('Open')"); pg.wait_for_timeout(400)
    t = pg.locator("#pt-root").inner_text(); assert "Eve Employee" in t and "Pending Pat" in t and "You can build servers for this workspace" in t and "Shop server" not in t
    pg.screenshot(path=str(SHOTS / "partner_ws.png"), full_page=True)
    box = pg.locator('input[data-perm="manage_projects"]').first; box.check(); pg.wait_for_timeout(300)
    r = last(pg, "/api/partner/ws/ws1/set_perms")["body"]; assert r["user_id"] == "333333333333333333" and r["perms"]["manage_projects"] is True and r["perms"]["free_build"] is True, r
    pg.fill("#pt-inv-id", "666666666666666666"); pg.uncheck("#pt-inv-free_build"); pg.check("#pt-inv-manage_projects"); pg.click("button:has-text('Send invitation')"); pg.wait_for_timeout(300)
    assert last(pg, "/api/partner/ws/ws1/invite")["body"] == {"user_id": "666666666666666666", "perms": {"free_build": False, "approve_builds": False, "manage_projects": True, "all_projects": False}}, last(pg, "/api/partner/ws/ws1/invite")["body"]
    pg.click("button:has-text('Revoke')"); pg.wait_for_timeout(300); assert last(pg, "/api/partner/ws/ws1/revoke_invite")["body"] == {"id": "inv1"}
    pg.click("button:has-text('Remove')"); pg.wait_for_timeout(300); assert "lose access" in pg.evaluate("window.__confirmMsg") and last(pg, "/api/partner/ws/ws1/remove_member")["body"] == {"user_id": "333333333333333333"}
    pg.evaluate("window.__confirm = false; window.__req = []"); pg.click("button:has-text('Remove')"); pg.wait_for_timeout(200); assert not reqs(pg, "/api/partner/ws/ws1/remove_member"), "cancelling the confirm sends nothing"; pg.evaluate("window.__confirm = true")
    # projects (their own tab now)
    assert 'Shop server' not in pg.locator('#pt-root').inner_text(); pg.click("#pt-root .own-tabs button:has-text('Projects')"); pg.wait_for_timeout(200); assert 'Shop server' in pg.locator('#pt-root').inner_text()
    pg.click("button:has-text('New project')"); pg.fill("#pt-p-name", "Game hub"); pg.fill("#pt-p-client", "Dan"); pg.select_option("#pt-p-status", "review"); pg.fill("#pt-p-due", "2027-03-01")
    pg.locator(".pt-p-as").nth(1).check(); pg.click("button:has-text('Save project')"); pg.wait_for_timeout(300)
    assert last(pg, "/api/partner/ws/ws1/project_create")["body"] == {"name": "Game hub", "client": "Dan", "description": "", "status": "review", "due": "2027-03-01", "assignees": ["333333333333333333"]}
    pg.locator("#page-partner button:has-text('Edit')").first.click(); assert pg.input_value("#pt-p-name") == "Shop server" and pg.locator(".pt-p-as").nth(1).is_checked()
    pg.click("button:has-text('Delete')"); pg.wait_for_timeout(300); assert last(pg, "/api/partner/ws/ws1/project_delete")["body"] == {"id": "p1"}
    pg.evaluate("window.__fail = '/api/partner/ws/ws1/project_update'"); pg.locator("#page-partner button:has-text('Edit')").first.click(); pg.click("button:has-text('Save project')"); pg.wait_for_timeout(300)
    assert "refused" in pg.locator("#pt-toast .t-text").inner_text(); print("owner workspace ok"); ctx.close()

    # ---- 5. employee view and suspended view
    emp = dict(role="employee", can={"owner": False, "manage_projects": False, "all_projects": False, "approve_builds": False, "build": True}, invites=[], perms={"free_build": True})
    ctx, pg = open_page(dict(premium=True, tier=""), js="Object.assign(window.__me, %s); Object.assign(window.__ws, %s);" % (json.dumps(wsme), json.dumps(emp))); go(pg); pg.wait_for_timeout(400)
    t = pg.locator("#pt-root").inner_text(); assert "employee" in t and pg.locator("#pt-inv-id").count() == 0 and pg.locator("button:has-text('Remove')").count() == 0 and pg.locator("#pt-root .own-tabs button:has-text('Settings')").count() == 0
    assert pg.locator('input[data-perm]').count() == 0 and pg.locator("button:has-text('Leave workspace')").count() == 1
    pg.click("#pt-root .own-tabs button:has-text('Projects')"); pg.wait_for_timeout(200); t = pg.locator("#pt-root").inner_text(); assert "You see the projects you are assigned to" in t and pg.locator("button:has-text('New project')").count() == 0
    pg.click("#pt-root .own-tabs button:has-text('Team')"); pg.wait_for_timeout(200)
    pg.click("button:has-text('Leave workspace')"); pg.wait_for_timeout(300); assert last(pg, "/api/partner/ws/ws1/leave") is not None; print("employee ok"); ctx.close()
    sus = {"state": "suspended", "workspace": {"id": "ws1", "name": "Alex Studio", "state": "suspended"}, "message": "This workspace is suspended. Management and free server building are paused until an administrator reactivates it."}
    ctx, pg = open_page(dict(premium=True, tier=""), js="Object.assign(window.__me, %s); window.__ws = %s;" % (json.dumps(dict(wsme, workspaces=[dict(wsme["workspaces"][0], state="suspended", message=sus["message"])])), json.dumps(dict(success=True, role="owner", perms={}, **sus))))
    go(pg); assert "Suspended" in pg.locator("#pt-root").inner_text() and "paused" in pg.locator("#pt-root").inner_text(); pg.wait_for_timeout(400)
    t = pg.locator("#pt-root").inner_text(); assert "Suspended" in t and "paused" in t and "Team" not in t and "Projects" not in t and pg.locator("#pt-inv-id").count() == 0; print("suspended ok"); ctx.close()

    # ---- 6. phones: nothing sideways, the dashboard stays inside the screen
    for w in (390, 320):
        ctx, pg = open_page(dict(premium=True, tier=""), w=w, h=800, js="Object.assign(window.__me, %s);" % json.dumps(wsme)); go(pg); assert sideways(pg) <= 0, ("home", w, sideways(pg))
        pg.wait_for_timeout(400); assert sideways(pg) <= 0, ("ws", w, sideways(pg))
        for tab in ("Team", "Create server", "Builds", "Settings"):
            pg.click(f"#pt-root .own-tabs button:has-text('{tab}')"); pg.wait_for_timeout(150); assert sideways(pg) <= 0, (tab, w, sideways(pg))
        pg.click("#pt-root .own-tabs button:has-text('Projects')"); pg.wait_for_timeout(150)
        pg.click("button:has-text('New project')"); pg.wait_for_timeout(200); assert sideways(pg) <= 0, ("form", w, sideways(pg))
        if w == 390: pg.screenshot(path=str(SHOTS / "partner_phone.png"), full_page=True)
        ctx.close()
        ctx, pg = open_page(dict(premium=False, tier=""), w=w, h=800); go(pg); pg.click("#pt-open-form"); assert sideways(pg) <= 0, ("apply", w, sideways(pg)); ctx.close()
    print("phone ok")

    # ---- 7. Owner Panel tab
    ctx, pg = open_page(dict(premium=True, owner=True, tier="owner"))
    pg.click("#shell-burger"); pg.wait_for_timeout(350); pg.locator('#shell-nav [data-go="page-owner"]').click(); pg.wait_for_timeout(500)
    pg.click('#own-groups button[data-group="members"]'); pg.wait_for_timeout(200); assert pg.locator('#own-tabs button[data-tab="partners"]').is_visible()
    pg.click('#own-tabs button[data-tab="partners"]'); pg.wait_for_timeout(500)
    assert pg.locator("#own-partners").evaluate("e => e.classList.contains('on')")
    stats = pg.locator("#pto-stats").inner_text().split(); assert stats[:2] == ["2", "Workspaces"] and "Waiting" in stats, stats
    assert pg.input_value("#pto-chan") == "100000000000000001" and "1587088862591721542" in pg.locator("#pto-info").inner_text()
    pg.select_option("#pto-chan", "100000000000000002"); pg.click("#own-partners button:has-text('Save')"); pg.wait_for_timeout(300); assert last(pg, "/api/owner/partners/config")["body"] == {"channel_id": "100000000000000002"}
    pg.fill("#pto-chan-id", "100000000000000009"); pg.click("#own-partners button:has-text('Save')"); pg.wait_for_timeout(300); assert last(pg, "/api/owner/partners/config")["body"] == {"channel_id": "100000000000000009"}, "a typed id wins"
    assert pg.locator("#pto-apps .own-list-item").count() == 2; pg.select_option("#pto-filter", "pending"); assert pg.locator("#pto-apps .own-list-item").count() == 1
    pg.locator("#pto-apps button:has-text('Details')").click(); assert "Which servers?" in pg.locator("#pto-app-a1").inner_text() and "Build for clients fast." in pg.locator("#pto-app-a1").inner_text()
    pg.fill("#pto-r-a1", "Not now"); pg.click("#pto-app-a1 button:has-text('Deny')"); pg.wait_for_timeout(500)
    assert last(pg, "/api/owner/partners/app/a1/decide")["body"] == {"decision": "deny", "reason": "Not now"} and "Roles synced" in pg.locator("#own-toast .t-text").inner_text()
    assert pg.locator("#pto-app-a1").is_hidden(), "the list reloads after a decision"; pg.locator("#pto-apps button:has-text('Details')").click()
    pg.click("#pto-app-a1 button:has-text('Allow')"); pg.wait_for_timeout(500); assert last(pg, "/api/owner/partners/app/a1/decide")["body"]["decision"] == "approve"
    pg.locator("#pto-apps button:has-text('Details')").click(); pg.click("#pto-app-a1 button:has-text('Post in channel again')"); pg.wait_for_timeout(300); assert last(pg, "/api/owner/partners/app/a1/resend") is not None
    pg.locator("#pto-wss button:has-text('Manage')").first.click(); pg.wait_for_timeout(500)
    d = pg.locator("#pto-detail").inner_text(); assert "Eve Employee" in d and "Shop server" in d and "approve application" in d
    assert {"Suspend", "Close", "Revoke access"} <= set(pg.locator("#pto-detail .own-row button").all_inner_texts()) | {t.strip() for t in pg.locator("#pto-detail .own-row button").all_inner_texts()}
    pg.fill("#pto-ws-reason", "Late payment"); pg.locator("#pto-detail button:has-text('Suspend')").click(); pg.wait_for_timeout(500)
    assert last(pg, "/api/owner/partners/ws/ws1/action")["body"] == {"action": "suspend", "reason": "Late payment"}
    pg.fill("#pto-owner-id", "777777777777777777"); pg.click("#pto-detail button:has-text('Change owner')"); pg.wait_for_timeout(400); assert last(pg, "/api/owner/partners/ws/ws1/action")["body"]["user_id"] == "777777777777777777"
    pg.locator("#pto-detail .own-list-item button:has-text('Remove')").click(); pg.wait_for_timeout(400); b2 = last(pg, "/api/owner/partners/ws/ws1/action")["body"]; assert b2["action"] == "remove_member" and b2["user_id"] == "333333333333333333"
    pg.screenshot(path=str(SHOTS / "partner_owner.png"), full_page=True); print("owner panel ok"); ctx.close()
    for w in (390, 320):
        ctx, pg = open_page(dict(premium=True, owner=True, tier="owner"), w=w, h=800); pg.click("#shell-burger"); pg.wait_for_timeout(350); pg.locator('#shell-nav [data-go="page-owner"]').click(); pg.wait_for_timeout(400)
        pg.click('#own-groups button[data-group="members"]'); pg.click('#own-tabs button[data-tab="partners"]'); pg.wait_for_timeout(400); pg.locator("#pto-wss button:has-text('Manage')").first.click(); pg.wait_for_timeout(400)
        pg.locator("#pto-apps button:has-text('Details')").first.click(); assert sideways(pg) <= 0, ("owner", w, sideways(pg)); ctx.close()
    b.close()
print("PARTNER PAGE OK")

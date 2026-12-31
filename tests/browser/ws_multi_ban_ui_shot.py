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
window.__owner.bans = [{user_id: '666666666666666666', name: 'Rule Breaker', reason: 'Resold access', by: '900', at: '2026-12-30 10:00 UTC'}]; window.__owner.overview.banned = 1;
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


    W1 = {"id": "ws1", "name": "Alex Studio", "state": "active", "role": "owner", "perms": {}, "message": ""}
    W2 = {"id": "ws2", "name": "Alex Second", "state": "active", "role": "owner", "perms": {}, "message": ""}
    ws = lambda *l: "Object.assign(window.__me, %s);" % json.dumps({"application": None, "can_apply": True, "workspaces": list(l)})

    # ---- 1. nothing yet: the pitch and the first application
    ctx, pg = open_page(dict(premium=False, tier="")); go(pg)
    t = pg.locator("#pt-root").inner_text(); assert pg.locator(".pt-perks").count() == 1 and "Apply for a workspace" in t and "another" not in t; print("no workspace ok"); ctx.close()

    # ---- 2. one workspace: it opens by itself, no pitch, and the list is one click away with a way to apply again
    ctx, pg = open_page(dict(premium=True, tier=""), js=ws(W1)); go(pg); pg.wait_for_timeout(300)
    t = pg.locator("#pt-root").inner_text(); assert pg.locator(".pt-perks").count() == 0 and "Alex Studio" in t and "You own this workspace" in t and "What a workspace gives you" not in t, t
    pg.click("#pt-root > button.btn-secondary-link"); pg.wait_for_timeout(300)
    t = pg.locator("#pt-root").inner_text(); assert pg.locator(".pt-perks").count() == 0 and "Your workspaces" in t and "Apply for another workspace" in t and "Alex Studio" in t, t
    pg.click("#pt-open-form"); assert pg.locator("#pt-form").is_visible() and pg.input_value("#pt-f-studio") == ""
    pg.fill("#pt-f-name", "Alex Doe"); pg.fill("#pt-f-studio", "Alex Third"); pg.fill("#pt-f-services", "We build servers for people."); pg.fill("#pt-f-usage", "For more client work."); pg.click("#pt-send"); pg.wait_for_timeout(300)
    assert last(pg, "/api/partner/apply")["body"]["studio"] == "Alex Third"; pg.screenshot(path=str(SHOTS / "ws_one.png"), full_page=True); print("one workspace ok"); ctx.close()

    # ---- 3. several workspaces: a list to choose from, each opens its own dashboard
    ctx, pg = open_page(dict(premium=True, tier=""), js=ws(W1, W2)); go(pg); pg.wait_for_timeout(300)
    t = pg.locator("#pt-root").inner_text(); assert pg.locator(".pt-perks").count() == 0 and "Alex Studio" in t and "Alex Second" in t and "Apply for another workspace" in t, t
    assert pg.locator("#page-partner button:has-text('Open')").count() == 2
    pg.locator("#page-partner button:has-text('Open')").nth(1).click(); pg.wait_for_timeout(400)
    assert last(pg, "/api/partner/ws/ws2") is not None and pg.locator("#pt-root .own-tabs").count() == 1, "the second one opens"
    pg.click("#pt-root > button.btn-secondary-link"); pg.wait_for_timeout(300); assert pg.locator("#page-partner button:has-text('Open')").count() == 2, "back to the list"
    pg.screenshot(path=str(SHOTS / "ws_many.png"), full_page=True); print("several workspaces ok"); ctx.close()

    # ---- 4. one workspace but an invitation is waiting: the list shows it (it would be hidden behind an auto-opened dashboard)
    inv = {"invites": [{"id": "inv9", "workspace": "Dan Studio", "invited_by_name": "Dan", "expires": "2027-01-05"}]}
    ctx, pg = open_page(dict(premium=True, tier=""), js=ws(W1) + "Object.assign(window.__me, %s);" % json.dumps(inv)); go(pg); pg.wait_for_timeout(300)
    t = pg.locator("#pt-root").inner_text(); assert "Dan Studio" in t and "Accept" in t and pg.locator(".pt-perks").count() == 0; print("invite waiting ok"); ctx.close()

    # ---- 5. banned: just the notice, nothing to apply for or open
    ban = {"banned": True, "can_apply": False, "apply_reason": "You are banned from workspaces for breaking the workspace rules. Reason: Resold access", "workspaces": [], "invites": []}
    ctx, pg = open_page(dict(premium=False, tier=""), js="Object.assign(window.__me, %s);" % json.dumps(ban)); go(pg); pg.wait_for_timeout(300)
    t = pg.locator("#pt-root").inner_text(); assert "banned from workspaces" in t and "Resold access" in t and pg.locator(".pt-perks").count() == 0 and pg.locator("#pt-open-form").count() == 0 and pg.locator("#pt-root button").count() == 0, t
    pg.screenshot(path=str(SHOTS / "ws_banned.png"), full_page=True); print("banned ok"); ctx.close()

    # ---- 6. Owner Panel: the ban card, the list, Ban, Unban, and the Ban button on a person
    ctx, pg = open_page(dict(premium=True, owner=True, tier="owner"))
    pg.click("#shell-burger"); pg.wait_for_timeout(350); pg.locator('#shell-nav [data-go="page-owner"]').click(); pg.wait_for_timeout(500)
    pg.click('#own-groups button[data-group="members"]'); pg.wait_for_timeout(200); pg.click('#own-tabs button[data-tab="partners"]'); pg.wait_for_timeout(500)
    assert "Banned" in pg.locator("#pto-stats").inner_text()
    bl = pg.locator("#pto-bans").inner_text(); assert "Rule Breaker" in bl and "Resold access" in bl and "666666666666666666" in bl and pg.locator("#pto-bans button:has-text('Unban')").count() == 1, bl
    pg.click("#own-partners button:has-text('Ban')>> nth=0") if False else None
    pg.fill("#pto-ban-id", ""); pg.locator("#own-partners .own-row button:has-text('Ban')").first.click(); pg.wait_for_timeout(200)
    assert "Enter the Discord ID" in pg.locator("#own-toast .t-text").inner_text() and not reqs(pg, "/api/owner/partners/ban"), "an empty id is not sent"
    pg.fill("#pto-ban-id", "777777777777777777"); pg.fill("#pto-ban-reason", "Broke the rules"); pg.locator("#own-partners .own-row button:has-text('Ban')").first.click(); pg.wait_for_timeout(500)
    assert last(pg, "/api/owner/partners/ban")["body"] == {"user_id": "777777777777777777", "reason": "Broke the rules"} and "777777777777777777" in pg.evaluate("window.__confirmMsg")
    assert pg.input_value("#pto-ban-id") == "" and pg.input_value("#pto-ban-reason") == ""
    pg.evaluate("window.__confirm = false"); n = len(reqs(pg, "/api/owner/partners/unban")); pg.click("#pto-bans button:has-text('Unban')"); pg.wait_for_timeout(200); assert len(reqs(pg, "/api/owner/partners/unban")) == n, "cancelling asks nothing"
    pg.evaluate("window.__confirm = true"); pg.click("#pto-bans button:has-text('Unban')"); pg.wait_for_timeout(500)
    assert last(pg, "/api/owner/partners/unban")["body"] == {"user_id": "666666666666666666"}
    pg.locator("#pto-wss button:has-text('Manage')").first.click(); pg.wait_for_timeout(500)
    pg.fill("#pto-ws-reason", "Used it for his own server")
    rows = pg.locator("#pto-detail .own-list-item"); assert pg.locator("#pto-detail button:has-text('Ban')").count() == 2, "both the owner and the employee can be banned from here"
    pg.locator("#pto-detail button:has-text('Ban')").nth(1).click(); pg.wait_for_timeout(500)
    bb = last(pg, "/api/owner/partners/ban")["body"]; assert bb == {"user_id": "333333333333333333", "reason": "Used it for his own server"}, bb
    pg.screenshot(path=str(SHOTS / "ws_owner_bans.png"), full_page=True); print("owner bans ok"); ctx.close()

    # ---- 7. phones
    for w in (390, 320):
        for js in (ws(W1, W2), ws(W1), "Object.assign(window.__me, %s);" % json.dumps(ban)):
            ctx, pg = open_page(dict(premium=True, tier=""), w=w, h=800, js=js); go(pg); pg.wait_for_timeout(300); assert sideways(pg) <= 0, ("page", w, sideways(pg)); ctx.close()
        ctx, pg = open_page(dict(premium=True, owner=True, tier="owner"), w=w, h=800)
        pg.click("#shell-burger"); pg.wait_for_timeout(350); pg.locator('#shell-nav [data-go="page-owner"]').click(); pg.wait_for_timeout(500)
        pg.click('#own-groups button[data-group="members"]'); pg.wait_for_timeout(200); pg.click('#own-tabs button[data-tab="partners"]'); pg.wait_for_timeout(500); assert sideways(pg) <= 0, ("owner", w, sideways(pg))
        pg.locator("#pto-wss button:has-text('Manage')").first.click(); pg.wait_for_timeout(400); assert sideways(pg) <= 0, ("detail", w, sideways(pg))
        for sel in ("#pto-bans", "#pto-detail .own-list-item"):
            el = pg.locator(sel).first.bounding_box(); assert el and el["x"] >= 0 and el["x"] + el["width"] <= w + 1, (sel, w, el)
        if w == 390: pg.screenshot(path=str(SHOTS / "ws_owner_bans_phone.png"), full_page=True)
        ctx.close()
    print("phone ok")
    b.close()
print("WS MULTI BAN UI OK")

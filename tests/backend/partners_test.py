import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, threading, time
sys.path.insert(0, str(ROOT))
import mongomock, partners as P
S = P.store_from(mongomock.MongoClient().db); P.ensure_indexes(S)
A, B, C, D, E = "111111111111111111", "222222222222222222", "333333333333333333", "444444444444444444", "555555555555555555"
ADMIN, ADMIN2 = "900000000000000001", "900000000000000002"
FORM = {"name": "Ada Lovelace", "studio": "Analytical Studio", "services": "We build community servers for game studios.", "usage": "Free builds for our client servers every week.", "discord_username": "ada#0001"}
def err(fn, *a, code=None, text=None, **k):
    try: fn(*a, **k)
    except P.PartnerError as e:
        assert code is None or e.status == code, (e.message, e.status, code)
        assert text is None or text.lower() in e.message.lower(), (e.message, text); return e
    raise AssertionError("expected PartnerError: " + (text or str(code)))

# ---- applications: validation, duplicates, the race
err(P.submit_application, S, A, dict(FORM, name="x"), code=400, text="at least")
err(P.submit_application, S, "abc", FORM, code=401)
app = P.submit_application(S, A, FORM); assert app["status"] == "pending" and app["discord_id"] == A and app["thread"] == []
err(P.submit_application, S, A, FORM, code=409, text="waiting for review")
hits = []; barrier = threading.Barrier(8)
def go():
    barrier.wait()
    try: P.submit_application(S, B, FORM); hits.append("ok")
    except P.PartnerError as e: hits.append(e.status)
ts = [threading.Thread(target=go) for _ in range(8)]; [t.start() for t in ts]; [t.join() for t in ts]
assert hits.count("ok") == 1 and S.apps.count_documents({"user_id": B}) == 1, hits
# text is cleaned and bounded
long = P.submit_application(S, C, dict(FORM, services="x" * 5000, name="  Bob\x00\n  Smith  "))
assert len(long["services"]) == 800 and long["name"] == "Bob Smith", (len(long["services"]), long["name"])

# ---- two administrators cannot process the same application
claims = []; barrier = threading.Barrier(6)
def claim(who):
    barrier.wait()
    try: P.claim_application(S, app["_id"], who); claims.append(who)
    except P.PartnerError as e: claims.append(e.status)
ts = [threading.Thread(target=claim, args=(ADMIN if i % 2 else ADMIN2,)) for i in range(6)]; [t.start() for t in ts]; [t.join() for t in ts]
assert len([c for c in claims if isinstance(c, str)]) == 1 and claims.count(409) == 5, claims
err(P.approve_application, S, app["_id"], ADMIN2, code=409, text="another administrator")
P.release_claim(S, app["_id"])
# ---- approve: workspace + owner membership, then nothing else can decide it again
a2, ws = P.approve_application(S, app["_id"], ADMIN)
assert a2["status"] == "approved" and ws["status"] == "active" and ws["owner_id"] == A and a2["workspace_id"] == ws["_id"]
own = S.members.find_one({"_id": f"{ws['_id']}:{A}"}); assert own["role"] == "owner" and own["perms"] == P.OWNER_PERMS
err(P.deny_application, S, app["_id"], ADMIN2, code=409, text="already approved")
assert P.apply_status(S, A) == (True, ""), "owning a workspace no longer blocks applying for another"
WS = ws["_id"]
# ---- deny + cooldown
bapp = S.apps.find_one({"user_id": B}); den = P.deny_application(S, bapp["_id"], ADMIN, "Not a fit"); assert den["status"] == "denied" and den["deny_reason"] == "Not a fit"
err(P.submit_application, S, B, FORM, code=429, text="apply again")
S.apps.update_one({"_id": bapp["_id"]}, {"$set": {"reviewed_at": time.time() - 90000}})
assert P.submit_application(S, B, FORM)["status"] == "pending"        # a day later they may apply again
# ---- thread: admin question, applicant answer, closed after the decision
capp = S.apps.find_one({"user_id": C})
err(P.applicant_reply, S, C, capp["_id"], "hi", code=409, text="no question")
err(P.applicant_reply, S, D, capp["_id"], "hi", code=404)
P.add_thread_message(S, capp["_id"], "admin", "Which servers have you built?", title="A quick question", by=ADMIN)
P.applicant_reply(S, C, capp["_id"], "Three for esports teams.")
th = S.apps.find_one({"_id": capp["_id"]})["thread"]; assert [m["from"] for m in th] == ["admin", "applicant"] and th[0]["title"] == "A quick question"
err(P.add_thread_message, S, capp["_id"], "admin", "   ", code=400)
P.deny_application(S, capp["_id"], ADMIN); err(P.add_thread_message, S, capp["_id"], "admin", "late", code=409, text="closed")

# ---- free server building follows the workspace state
assert P.is_partner_free(S, A) and not P.is_partner_free(S, D) and not P.is_partner_free(S, "bad")
inv = P.invite_member(S, WS, A, D, {"free_build": True, "manage_projects": True})
err(P.invite_member, S, WS, A, D, code=409, text="pending invitation")
err(P.invite_member, S, WS, A, A, code=409, text="already in")
err(P.invite_member, S, WS, A, "12", code=400, text="valid discord id")
assert not P.is_partner_free(S, D)                                   # an invitation alone gives nothing
err(P.respond_invite, S, E, inv["_id"], True, code=404)              # somebody else's invitation
P.respond_invite(S, D, inv["_id"], True)
assert P.is_partner_free(S, D) and S.members.find_one({"_id": f"{WS}:{D}"})["role"] == "employee"
err(P.respond_invite, S, D, inv["_id"], True, code=409, text="already answered")
inv2 = P.invite_member(S, WS, A, E, {"free_build": False}); P.respond_invite(S, E, inv2["_id"], True)
assert not P.is_partner_free(S, E), "an employee without the free-build permission pays like everyone else"
P.set_member_perms(S, WS, E, {"free_build": True}, A); assert P.is_partner_free(S, E)
P.set_member_perms(S, WS, E, {"free_build": False, "bogus": True}, A); assert not P.is_partner_free(S, E) and "bogus" not in S.members.find_one({"_id": f"{WS}:{E}"})["perms"]
err(P.set_member_perms, S, WS, A, {"free_build": False}, A, code=409, text="owner")
for st, expect in (("suspended", False), ("active", True), ("closed", False)):
    if st == "active" and P.set_status(S, WS, "suspended", ADMIN) is None: pass
for step, free in (("suspended", False), ("active", True), ("closed", False), ("active", True)):
    cur = S.workspaces.find_one({"_id": WS})["status"]
    if cur != step: P.set_status(S, WS, step, ADMIN, "test")
    assert P.is_partner_free(S, A) == free and P.is_partner_free(S, D) == free, (step, free)
    assert P.get_access(S, A, WS)["state"] == ("ok" if free else step)
err(P.set_status, S, WS, "active", ADMIN, code=409, text="already active")
P.set_revoked(S, WS, True, ADMIN); assert not P.is_partner_free(S, A) and P.get_access(S, A)["state"] == "revoked"
err(P.set_revoked, S, WS, True, ADMIN, code=409); P.set_revoked(S, WS, False, ADMIN); assert P.is_partner_free(S, A)
assert P.role_targets(S, [A, D, "9"]) == {A: True, D: True}
P.set_status(S, WS, "suspended", ADMIN); assert P.role_targets(S, [A, D]) == {A: False, D: False}; P.set_status(S, WS, "active", ADMIN)
# invitations: revoke, expire, suspended workspace
inv3 = P.invite_member(S, WS, A, C); P.revoke_invite(S, WS, inv3["_id"], A); err(P.respond_invite, S, C, inv3["_id"], True, code=409)
inv4 = P.invite_member(S, WS, A, C); S.invites.update_one({"_id": inv4["_id"]}, {"$set": {"expires_at": time.time() - 5}})
err(P.respond_invite, S, C, inv4["_id"], True, code=409, text="expired"); assert P.my_invites(S, C) == []
inv5 = P.invite_member(S, WS, A, C); P.set_status(S, WS, "suspended", ADMIN)
err(P.respond_invite, S, C, inv5["_id"], True, code=409, text="not accepting"); err(P.invite_member, S, WS, A, B, code=403, text="not active"); P.set_status(S, WS, "active", ADMIN)
P.respond_invite(S, C, inv5["_id"], False); assert S.invites.find_one({"_id": inv5["_id"]})["status"] == "declined"

# ---- projects: isolation between workspaces and between employees
bapp = S.apps.find_one({"user_id": B, "status": "pending"}); _, ws_b = P.approve_application(S, bapp["_id"], ADMIN); WSB = ws_b["_id"]
mA, mB = P.get_access(S, A, WS)["member"], P.get_access(S, B, WSB)["member"]
pa = P.create_project(S, WS, mA, {"name": "Alpha server", "client": "Acme", "assignees": [D], "status": "active", "due": "2027-02-01"})
pb = P.create_project(S, WSB, mB, {"name": "Studio B secret", "client": "Zed"})
assert [p["name"] for p in P.list_projects(S, WS, mA)] == ["Alpha server"] and [p["name"] for p in P.list_projects(S, WSB, mB)] == ["Studio B secret"]
assert P.get_access(S, A, WSB)["state"] == "none" and P.get_access(S, B, WS)["state"] == "none", "partners never reach each other's workspace"
mD = P.get_access(S, D, WS)["member"]; mE = P.get_access(S, E, WS)["member"]
assert [p["name"] for p in P.list_projects(S, WS, mD)] == ["Alpha server"] and P.list_projects(S, WS, mE) == []
err(P.update_project, S, WS, mE, pa["_id"], {"name": "Hacked"}, code=403)            # no manage permission
err(P.update_project, S, WS, mD, pb["_id"], {"name": "Hacked"}, code=404)            # a project from another workspace is invisible even by id
err(P.delete_project, S, WS, mD, pb["_id"], code=404); assert S.projects.count_documents({"ws": WSB}) == 1
P.update_project(S, WS, mD, pa["_id"], {"status": "review"}); assert S.projects.find_one({"_id": pa["_id"]})["status"] == "review"
own_p = P.create_project(S, WS, mD, {"name": "Mine too"}); assert D in own_p["assignees"]     # a person who only sees assigned projects is added to what they create
err(P.create_project, S, WS, mE, {"name": "Nope"}, code=403)
err(P.create_project, S, WS, mA, {"name": "Bad", "assignees": [B]}, code=400, text="in this workspace")
err(P.create_project, S, WS, mA, {"name": "Bad", "due": "tomorrow"}, code=400, text="due date")
err(P.create_project, S, WS, mA, {"name": "Bad", "status": "nope"}, code=400, text="status")
P.set_member_perms(S, WS, D, {"all_projects": True, "manage_projects": True, "free_build": True}, A); mD = P.get_access(S, D, WS)["member"]
assert len(P.list_projects(S, WS, mD)) == 2
P.delete_project(S, WS, mD, own_p["_id"]); assert S.projects.count_documents({"ws": WS}) == 1
# ---- members and owners
P.remove_member(S, WS, E, A); assert S.members.find_one({"_id": f"{WS}:{E}"}) is None and not P.is_partner_free(S, E)
err(P.remove_member, S, WS, A, ADMIN, code=409, text="owner"); err(P.remove_member, S, WS, E, A, code=404)
P.remove_member(S, WS, D, A); assert S.projects.find_one({"_id": pa["_id"]})["assignees"] == []      # removed people leave their projects
err(P.leave_workspace, S, WS, A, code=409)
err(P.change_owner, S, WS, "x", ADMIN, code=400)
P.change_owner(S, WS, E, ADMIN); w = S.workspaces.find_one({"_id": WS})
assert w["owner_id"] == E and S.members.find_one({"_id": f"{WS}:{E}"})["role"] == "owner" and S.members.find_one({"_id": f"{WS}:{A}"})["role"] == "employee"
assert P.is_partner_free(S, E) and P.is_partner_free(S, A)           # the old owner stays as an employee with the default benefit
P.leave_workspace(S, WS, A); assert not P.is_partner_free(S, A)
# ---- administrator views and the activity log
ov = P.overview(S); assert ov["total"] == 2 and ov["active"] == 2 and ov["pending_applications"] == 0, ov
P.set_status(S, WSB, "closed", ADMIN, "closing"); ov = P.overview(S); assert ov["closed"] == 1 and ov["active"] == 1
lw = {w["_id"]: w for w in P.list_workspaces(S)}; assert lw[WS]["member_count"] == 1 and lw[WSB]["project_count"] == 1
det = P.workspace_detail(S, WSB); assert det["ws"]["status"] == "closed" and len(det["projects"]) == 1 and det["applications"][0]["status"] == "approved"
actions = {e["action"] for e in P.recent_log(S, limit=500)}
for need in ("apply", "approve_application", "deny_application", "invite", "accept_invite", "suspend", "reactivate", "close", "reopen", "revoke_access", "restore_access", "change_owner", "remove_member", "project_create", "project_update", "project_delete", "set_permissions"):
    assert need in actions, ("not logged", need)
assert all(e["actor"] for e in P.recent_log(S, limit=500)) and all(e["at"] for e in P.recent_log(S, limit=500))
assert P.set_channel(S, "1234567890123456789", ADMIN) and P.get_config(S)["channel_id"] == "1234567890123456789"; err(P.set_channel, S, "nope", ADMIN, code=400); assert P.set_channel(S, "", ADMIN) == ""
# ---- no database: every call says so instead of crashing, and free building simply says no
err(P.submit_application, None, A, FORM, code=503); assert P.is_partner_free(None, A) is False
print("PARTNERS TESTS PASSED")

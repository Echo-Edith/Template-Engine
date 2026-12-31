import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL", "OWNER_IDS"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock, keep_alive as K, partners as P
db = mongomock.MongoClient().db
K.db_settings, K.db_premium, K.db_owner_jobs, K.db_web_users = db.settings, db.premium, db.jobs, db.web
K.PS = P.store_from(db); P.ensure_indexes(K.PS); S = K.PS
K.OWNER_IDS.add("900"); K.wake.poke = lambda *a, **k: False
K.sec_wrong_access = lambda: None
K._names_fast = lambda ids: {str(i): f"name{i}" for i in ids}
A, B, EMP, STAFF, ADMIN = "111111111111111111", "222222222222222222", "333333333333333333", "444444444444444444", "900"
FORM = {"name": "Alex Doe", "studio": "Alex Studio", "services": "We build community servers for clients.", "usage": "To build client servers quickly.", "discord_username": "alex"}
def err(fn, *a, code=None, text=None, **k):
    try: fn(*a, **k)
    except P.PartnerError as e:
        assert code is None or e.status == code, (e.status, e.message)
        assert text is None or text in e.message, e.message
        return e
    raise AssertionError("expected PartnerError: " + (text or str(code)))
def client(uid=None):
    c = K.app.test_client()
    if uid:
        with c.session_transaction() as s: s["user"] = {"id": uid, "username": "u" + uid[:3], "avatar": "a"}
    return c
def jobs(t=None): return [j for j in db.jobs.find({}) if t is None or j["type"] == t]
def make_ws(uid, studio):
    form = dict(FORM, studio=studio)
    app = P.submit_application(S, uid, form); _, ws = P.approve_application(S, app["_id"], ADMIN); return ws

# ---- 1. several workspaces for one person, each from its own application
w1 = make_ws(A, "Alex One"); w2 = make_ws(A, "Alex Two")
assert w1["_id"] != w2["_id"] and w1["name"] == "Alex One" and w2["name"] == "Alex Two" and w2["owner_id"] == A
assert len(P.my_workspaces(S, A)) == 2 and P.apply_status(S, A) == (True, "")
assert P.get_access(S, A, w2["_id"])["ws"]["_id"] == w2["_id"], "a workspace is found by its id"
# approving the same application again is refused and never duplicates the workspace
err(P.approve_application, S, w2["app_id"], ADMIN, code=409)
assert S.workspaces.count_documents({"owner_id": A}) == 2
# only one application can wait at a time, even with workspaces already
P.submit_application(S, A, dict(FORM, studio="Alex Three")); err(P.submit_application, S, A, FORM, code=409, text="waiting")
S.apps.update_many({"user_id": A, "status": "pending"}, {"$set": {"status": "denied", "reviewed_at": 0}})
# the cap
for i in range(P.MAX_OWNED - 2): make_ws(A, f"Alex Extra {i}")
assert S.workspaces.count_documents({"owner_id": A}) == P.MAX_OWNED
can, why = P.apply_status(S, A); assert not can and str(P.MAX_OWNED) in why, why
err(P.submit_application, S, A, FORM, code=409, text="up to")
# change_owner allows a person who already owns one, up to the cap
wb = make_ws(B, "Bee Studio"); P.change_owner(S, w1["_id"], B, ADMIN); assert S.workspaces.find_one({"_id": w1["_id"]})["owner_id"] == B
assert S.workspaces.count_documents({"owner_id": B}) == 2
print("multiple workspaces ok")

# ---- 2. ban: effects
P.invite_member(S, wb["_id"], B, EMP); inv = S.invites.find_one({"ws": wb["_id"], "user_id": EMP}); P.respond_invite(S, EMP, inv["_id"], True)
P.invite_member(S, w1["_id"], B, EMP); inv2 = S.invites.find_one({"ws": w1["_id"], "user_id": EMP, "status": "pending"})
proj = P.create_project(S, wb["_id"], S.members.find_one({"_id": f"{wb['_id']}:{B}"}), {"name": "Job", "assignees": [B, EMP]})
bapp = P.submit_application(S, EMP, dict(FORM, studio="Emp Studio"))
P.invite_member(S, w2["_id"], A, B); inv_b = S.invites.find_one({"ws": w2["_id"], "user_id": B, "status": "pending"})
assert P.is_workspace_member(S, EMP) and P.is_partner_free(S, EMP) is True
err(P.ban_user, S, "x", ADMIN, code=400); err(P.ban_user, S, "99999999999999999", "99999999999999999", code=409, text="yourself")
res = P.ban_user(S, B, ADMIN, "Sold access to a workspace")
assert set(res["suspended"]) == {wb["_id"], w1["_id"]}, res
assert EMP in res["users"] and B in res["users"], "everyone whose role may change is returned"
assert P.is_banned(S, B) and P.get_ban(S, B)["reason"] == "Sold access to a workspace" and P.overview(S)["banned"] == 1
assert S.workspaces.find_one({"_id": wb["_id"]})["status"] == "suspended" and S.workspaces.find_one({"_id": w1["_id"]})["status"] == "suspended"
assert P.get_access(S, B)["state"] == "none" and P.my_workspaces(S, B) == [] and not P.is_workspace_member(S, B)
assert S.members.find_one({"_id": f"{wb['_id']}:{B}"})["status"] == "banned"
assert S.projects.find_one({"_id": proj["_id"]})["assignees"] == [EMP], "the banned person leaves projects"
assert not P.is_workspace_member(S, EMP) and not P.is_partner_free(S, EMP), "an employee of a suspended workspace has no active workspace left"
err(P.ban_user, S, B, ADMIN, code=409, text="already")
print("ban effects ok")

# ---- 3. ban: enforcement everywhere
can, why = P.apply_status(S, B); assert not can and "banned" in why and "Sold access" in why, why
err(P.submit_application, S, B, FORM, code=403, text="banned")
cb = P.submit_application(S, A.replace("1", "7"), FORM)
S.apps.update_one({"_id": cb["_id"]}, {"$set": {"user_id": B}})
err(P.approve_application, S, cb["_id"], ADMIN, code=403, text="banned")
assert S.apps.find_one({"_id": cb["_id"]})["status"] == "pending" and S.apps.find_one({"_id": cb["_id"]})["claimed_by"] == ""
assert S.apps.find_one({"_id": bapp["_id"]})["status"] == "pending", "other people are untouched"
w3 = make_ws(A, "Not Banned Co") if S.workspaces.count_documents({"owner_id": A}) < P.MAX_OWNED else S.workspaces.find_one({"owner_id": A})
err(P.invite_member, S, w3["_id"], A, B, code=403, text="banned")
err(P.change_owner, S, w3["_id"], B, ADMIN, code=403, text="banned")
err(P.respond_invite, S, B, inv_b["_id"], True, code=403)
assert S.invites.find_one({"_id": inv_b["_id"]})["status"] == "revoked", "invitations to them were cancelled"
assert S.invites.find_one({"_id": inv2["_id"]})["status"] == "pending", "other people's invitations are untouched"
S.invites.insert_one({"_id": "late", "ws": w3["_id"], "user_id": B, "status": "pending", "expires_at": 9e12, "perms": {}, "invited_by": A, "created_at": 1})
err(P.respond_invite, S, B, "late", True, code=403); assert S.invites.find_one({"_id": "late"})["status"] == "pending", "the invite is not consumed by a refused accept"
err(P._put_member, S, w3["_id"], B, "employee", {}, A, code=403)
print("ban enforcement ok")

# ---- 4. unban restores places, but workspaces stay suspended until reactivated
err(P.unban_user, S, A, ADMIN, code=404); err(P.unban_user, S, "x", ADMIN, code=400)
res = P.unban_user(S, B, ADMIN); assert res["users"] == [B] and not P.is_banned(S, B) and P.overview(S)["banned"] == 0
assert S.members.find_one({"_id": f"{wb['_id']}:{B}"})["status"] == "active"
assert S.workspaces.find_one({"_id": wb["_id"]})["status"] == "suspended" and P.get_access(S, B)["state"] == "suspended"
P.set_status(S, wb["_id"], "active", ADMIN); assert P.get_access(S, B)["state"] == "ok"
actions = [e["action"] for e in S.logs.find({})]; assert "ban_user" in actions and "unban_user" in actions
print("unban ok")

# ---- 5. website routes
P.ban_user(S, EMP, ADMIN, "Spam")
me = client(EMP).get("/api/partner/me").get_json()
assert me["banned"] is True and me["can_apply"] is False and "Spam" in me["apply_reason"] and me["workspaces"] == [], me
assert client(EMP).post("/api/partner/apply", json=FORM).status_code == 403
assert client(EMP).get(f"/api/partner/ws/{wb['_id']}").status_code == 404
snap = client(ADMIN).get("/api/owner/partners").get_json(); assert [b["user_id"] for b in snap["bans"]] == [EMP] and snap["bans"][0]["reason"] == "Spam" and snap["bans"][0]["name"] == f"name{EMP}", snap["bans"]
assert snap["overview"]["banned"] == 1
assert client(A).post("/api/owner/partners/ban", json={"user_id": STAFF}).status_code == 404, "owner only"
assert client(A).post("/api/owner/partners/unban", json={"user_id": EMP}).status_code == 404
r = client(ADMIN).post("/api/owner/partners/ban", json={"user_id": ADMIN}); assert r.status_code == 409 and "Owners and staff" in r.get_json()["error"], r.get_json()
db.premium.insert_one({"discord_id": STAFF, "staff": True})
r = client(ADMIN).post("/api/owner/partners/ban", json={"user_id": STAFF}); assert r.status_code == 409 and "staff" in r.get_json()["error"], r.get_json()
r = client(ADMIN).post("/api/owner/partners/ban", json={"user_id": "nope"}); assert r.status_code == 400
r = client(ADMIN).post("/api/owner/partners/ban", json={"user_id": B, "reason": "x" * 400}); j = r.get_json()
assert r.status_code == 200 and j["success"] and j["suspended"] == 1, j
assert len(P.get_ban(S, B)["reason"]) <= 300 and jobs("partner_roles")[-1]["params"]["user_ids"].count(B) == 1
assert client(ADMIN).post("/api/owner/partners/ban", json={"user_id": B}).status_code == 409
r = client(ADMIN).post("/api/owner/partners/unban", json={"user_id": B}); assert r.status_code == 200 and not P.is_banned(S, B)
assert B in jobs("partner_roles")[-1]["params"]["user_ids"]
assert client(ADMIN).post("/api/owner/partners/unban", json={"user_id": B}).status_code == 404
assert client(ADMIN).post("/api/owner/partners/ban", data="x", content_type="text/plain").status_code == 400
print("routes ok")
print("WS MULTI BAN TESTS PASSED")

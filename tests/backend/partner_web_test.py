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
K.PS = P.store_from(db); P.ensure_indexes(K.PS)
K.OWNER_IDS.add("900"); K.wake.poke = lambda *a, **k: False
WRONG = []; K.sec_wrong_access = lambda: WRONG.append(1)
K._names_fast = lambda ids: {str(i): f"name{i}" for i in ids}
db.settings.insert_one({"_id": "antiraid", "lists": {"channels": [{"id": "100000000000000001", "name": "applications", "category": "x"}]}})
A, B, EMP, EMP2, NOBODY = "111111111111111111", "222222222222222222", "333333333333333333", "444444444444444444", "555555555555555555"
FORM = {"name": "Alex Doe", "studio": "Alex Studio", "services": "We build community servers for clients.", "usage": "To build client servers quickly.", "discord_username": "alex"}

def client(uid=None):
    c = K.app.test_client()
    if uid:
        with c.session_transaction() as s: s["user"] = {"id": uid, "username": "u" + uid[:3], "avatar": "a"}
    return c
def jobs(t=None): return [j for j in db.jobs.find({}) if t is None or j["type"] == t]

# ---- 1. login is required for every partner route; owner routes are owner-only (404 like the rest of the panel)
assert client().get("/api/partner/me").status_code == 401
assert client().post("/api/partner/apply", json=FORM).status_code == 401
for url in ("/api/owner/partners", "/api/owner/partners/ws/x"):
    assert client().get(url).status_code == 404 and client(A).get(url).status_code == 404, url
assert client(A).post("/api/owner/partners/config", json={"channel_id": ""}).status_code == 404
assert client(A).post("/api/owner/partners/app/x/decide", json={"decision": "approve"}).status_code == 404
print("access ok")

# ---- 2. a visitor sees the public state, applies once, and cannot apply twice
me = client(A).get("/api/partner/me").get_json()
assert me["success"] and me["application"] is None and me["can_apply"] and me["workspaces"] == [] and me["invites"] == [], me
r = client(A).post("/api/partner/apply", json=dict(FORM, discord_id="999999999999999999", user_id="999999999999999999"))
j = r.get_json(); assert r.status_code == 200 and j["success"] and j["application"]["status"] == "pending", j
stored = db.partner_applications.find_one({"user_id": A}); assert stored["discord_id"] == A and stored["user_id"] == A, "the id comes from the login"
assert len(jobs("partner_notify")) == 1 and jobs("partner_notify")[0]["params"]["app_id"] == stored["_id"]
assert client(A).post("/api/partner/apply", json=FORM).status_code == 409 and db.partner_applications.count_documents({}) == 1
me = client(A).get("/api/partner/me").get_json(); assert not me["can_apply"] and "waiting" in me["apply_reason"] and me["application"]["status"] == "pending"
assert "reviewed_by" not in me["application"] and "notify_error" not in me["application"]
assert client(A).post("/api/partner/apply", json=dict(FORM, name="x")).status_code in (409, 400)
bad = client(B).post("/api/partner/apply", json=dict(FORM, services="short")); assert bad.status_code == 400 and "characters" in bad.get_json()["error"]
print("apply ok")

# ---- 3. the owner sees it, asks nothing yet, then approves: workspace + jobs
o = client("900").get("/api/owner/partners").get_json()
assert o["success"] and o["overview"]["pending_applications"] == 1 and o["applications"][0]["studio"] == "Alex Studio" and o["channels"][0]["name"] == "applications"
assert o["role_id"] == "1587088862591721542" and o["main_guild_id"] == "1284513257574629458"
assert client("900").post("/api/owner/partners/config", json={"channel_id": "abc"}).status_code == 400
assert client("900").post("/api/owner/partners/config", json={"channel_id": "100000000000000001"}).get_json()["channel_id"] == "100000000000000001"
aid = stored["_id"]
assert client("900").post(f"/api/owner/partners/app/{aid}/decide", json={"decision": "maybe"}).status_code == 400
r = client("900").post(f"/api/owner/partners/app/{aid}/decide", json={"decision": "approve"}).get_json(); assert r["success"] and r["job"]
assert db.partner_applications.find_one({"_id": aid})["status"] == "approved" and len(jobs("partner_decision")) == 1
assert client("900").post(f"/api/owner/partners/app/{aid}/decide", json={"decision": "approve"}).status_code in (409, 400), "no second decision"
ws = db.partner_workspaces.find_one({"owner_id": A}); WS = ws["_id"]; assert ws["status"] == "active"
me = client(A).get("/api/partner/me").get_json(); assert me["workspaces"][0]["id"] == WS and me["workspaces"][0]["role"] == "owner" and me["can_apply"]
print("approve ok")

# ---- 4. the owner of a workspace manages it; others cannot
d = client(A).get(f"/api/partner/ws/{WS}").get_json()
assert d["success"] and d["state"] == "active" and d["can"]["owner"] and d["free_build"] and [m["user_id"] for m in d["members"]] == [A]
assert client(B).get(f"/api/partner/ws/{WS}").status_code == 404 and client().get(f"/api/partner/ws/{WS}").status_code == 401
r = client(A).post(f"/api/partner/ws/{WS}/invite", json={"user_id": EMP, "perms": {"manage_projects": True, "evil": True}}); assert r.status_code == 200, r.get_json()
inv = r.get_json()["invite"]; assert inv["perms"].get("manage_projects") is True and "evil" not in inv["perms"] and len(jobs("partner_invite_dm")) == 1
assert client(A).post(f"/api/partner/ws/{WS}/invite", json={"user_id": EMP}).status_code == 409, "duplicate invitation"
assert client(A).post(f"/api/partner/ws/{WS}/invite", json={"user_id": "abc"}).status_code == 400
assert client(A).post(f"/api/partner/ws/{WS}/invite", json={"user_id": A}).status_code == 409, "already in"
d = client(A).get(f"/api/partner/ws/{WS}").get_json(); assert len(d["invites"]) == 1
# the invited person sees it, an outsider cannot answer it
me = client(EMP).get("/api/partner/me").get_json(); assert len(me["invites"]) == 1 and me["invites"][0]["workspace"] == "Alex Studio"
assert client(NOBODY).post("/api/partner/invite/respond", json={"id": inv["id"], "accept": True}).status_code == 404
assert client(EMP).post("/api/partner/invite/respond", json={"id": inv["id"], "accept": True}).get_json()["accepted"]
assert client(EMP).post("/api/partner/invite/respond", json={"id": inv["id"], "accept": True}).status_code == 409, "answered once"
assert any(EMP in j["params"].get("user_ids", []) for j in jobs("partner_roles"))
# the employee: sees the workspace, no owner powers
e = client(EMP).get(f"/api/partner/ws/{WS}").get_json(); assert e["success"] and not e["can"]["owner"] and e["invites"] == [] and e["can"]["manage_projects"]
for act, body in (("invite", {"user_id": EMP2}), ("remove_member", {"user_id": A}), ("set_perms", {"user_id": EMP, "perms": {"all_projects": True}}), ("revoke_invite", {"id": "x"})):
    assert client(EMP).post(f"/api/partner/ws/{WS}/{act}", json=body).status_code == 403, act
assert client(EMP).post(f"/api/partner/ws/{WS}/nonsense", json={}).status_code == 404
print("invites ok")

# ---- 5. permissions and projects
assert client(A).post(f"/api/partner/ws/{WS}/set_perms", json={"user_id": EMP, "perms": {"manage_projects": False}}).get_json()["perms"]["manage_projects"] is False
assert client(EMP).post(f"/api/partner/ws/{WS}/project_create", json={"name": "Shop server", "client": "Bob"}).status_code == 403
client(A).post(f"/api/partner/ws/{WS}/set_perms", json={"user_id": EMP, "perms": {"manage_projects": True}})
r = client(EMP).post(f"/api/partner/ws/{WS}/project_create", json={"name": "Shop server", "client": "Bob", "description": "x"}); assert r.status_code == 200, r.get_json()
pid = r.get_json()["project"]["id"]
rA = client(A).post(f"/api/partner/ws/{WS}/project_create", json={"name": "Owner only project", "client": "Carl"}); pidA = rA.get_json()["project"]["id"]
seen = [p["id"] for p in client(EMP).get(f"/api/partner/ws/{WS}").get_json()["projects"]]; assert seen == [pid], "an employee only sees what they are on"
assert sorted(p["id"] for p in client(A).get(f"/api/partner/ws/{WS}").get_json()["projects"]) == sorted([pid, pidA])
assert client(EMP).post(f"/api/partner/ws/{WS}/project_update", json={"id": pidA, "name": "hijack"}).status_code in (403, 404)
assert client(EMP).post(f"/api/partner/ws/{WS}/project_update", json={"id": pid, "status": "active"}).get_json()["project"]["status"] == "active"
assert client(EMP).post(f"/api/partner/ws/{WS}/project_update", json={"id": pid, "status": "bogus"}).status_code == 400
print("projects ok")

# ---- 6. a second partner is fully isolated
db.partner_applications.insert_one({"_id": "appb", "user_id": B, "discord_id": B, "status": "pending", "name": "Bea", "studio": "Bea Studio", "thread": [], "created_at": 1.0})
client("900").post("/api/owner/partners/app/appb/decide", json={"decision": "approve"})
WSB = db.partner_workspaces.find_one({"owner_id": B})["_id"]; assert WSB != WS
assert client(B).post(f"/api/partner/ws/{WS}/project_create", json={"name": "x"}).status_code == 404, "B cannot touch A's workspace"
assert client(A).get(f"/api/partner/ws/{WSB}").status_code == 404 and client(EMP).get(f"/api/partner/ws/{WSB}").status_code == 404
assert client(EMP).post(f"/api/partner/ws/{WSB}/project_update", json={"id": pid, "name": "x"}).status_code == 404
pb = client(B).post(f"/api/partner/ws/{WSB}/project_create", json={"name": "B project"}).get_json()["project"]["id"]
assert client(B).post(f"/api/partner/ws/{WSB}/project_update", json={"id": pid, "name": "steal"}).status_code in (403, 404), "an id from another workspace is refused"
assert db.partner_projects.find_one({"_id": pid})["name"] == "Shop server"
assert client(B).post(f"/api/partner/ws/{WSB}/project_delete", json={"id": pid}).status_code in (403, 404) and db.partner_projects.find_one({"_id": pid})
print("isolation ok")

# ---- 7. pricing exemption follows the workspace state, immediately
assert P.is_partner_free(K.PS, A) and P.is_partner_free(K.PS, EMP) and not P.is_partner_free(K.PS, NOBODY)
def act(action, **kw): return client("900").post(f"/api/owner/partners/ws/{WS}/action", json=dict(action=action, **kw))
assert act("suspend", reason="check").get_json()["success"] and not P.is_partner_free(K.PS, A) and not P.is_partner_free(K.PS, EMP)
d = client(A).get(f"/api/partner/ws/{WS}").get_json(); assert d["state"] == "suspended" and "suspended" in d["message"] and "members" not in d and "projects" not in d
assert client(A).post(f"/api/partner/ws/{WS}/project_create", json={"name": "x"}).status_code == 403
assert client(A).post(f"/api/partner/ws/{WS}/invite", json={"user_id": EMP2}).status_code == 403
assert act("suspend").status_code == 409
assert act("reactivate").get_json()["success"] and P.is_partner_free(K.PS, A) and P.is_partner_free(K.PS, EMP)
assert act("close").get_json()["success"] and not P.is_partner_free(K.PS, A)
d = client(A).get(f"/api/partner/ws/{WS}").get_json(); assert d["state"] == "closed" and "projects" not in d
assert db.partner_projects.count_documents({"ws": WS}) == 2, "closing keeps the data"
assert act("reopen").get_json()["success"] and P.is_partner_free(K.PS, A)
assert act("revoke").get_json()["success"] and not P.is_partner_free(K.PS, A) and client(A).get(f"/api/partner/ws/{WS}").get_json()["state"] == "revoked"
assert act("restore").get_json()["success"] and P.is_partner_free(K.PS, EMP)
assert act("explode").status_code == 400
print("states ok")

# ---- 8. owner changes the owner and removes people; roles are queued from the database
r = act("change_owner", user_id=EMP2); assert r.get_json()["success"], r.get_json()
assert db.partner_workspaces.find_one({"_id": WS})["owner_id"] == EMP2 and db.partner_members.find_one({"_id": f"{WS}:{A}"})["role"] == "employee"
assert client(A).post(f"/api/partner/ws/{WS}/invite", json={"user_id": NOBODY}).status_code == 403, "the old owner lost owner powers"
assert act("change_owner", user_id="x").status_code == 400, "a bad id is refused"
assert act("remove_member", user_id=EMP2).status_code == 409, "the owner cannot be removed"
assert act("remove_member", user_id=EMP).get_json()["success"] and client(EMP).get(f"/api/partner/ws/{WS}").status_code == 404
last = jobs("partner_roles")[-1]; assert last["params"]["ws_id"] == WS and EMP in last["params"]["user_ids"]
assert client(A).post(f"/api/partner/ws/{WS}/leave", json={}).get_json()["success"] and client(A).get(f"/api/partner/ws/{WS}").status_code == 404
assert client(EMP2).post(f"/api/partner/ws/{WS}/leave", json={}).status_code == 409, "the owner cannot leave"
det = client("900").get(f"/api/owner/partners/ws/{WS}").get_json(); assert det["success"] and det["workspace"]["owner_id"] == EMP2 and det["log"]
assert [x["action"] for x in det["log"]][:1] and all(x["actor"] for x in det["log"])
print("owner actions ok")

# ---- 9. applicant conversation and denial
C = "666666666666666666"
assert client(C).post("/api/partner/reply", json={"text": "hello"}).status_code == 409
client(C).post("/api/partner/apply", json=FORM); capp = db.partner_applications.find_one({"user_id": C})
assert client(C).post("/api/partner/reply", json={"text": "hi"}).status_code == 409, "no question yet"
P.add_thread_message(K.PS, capp["_id"], "admin", "Which servers do you build?", title="A question", by="900")
me = client(C).get("/api/partner/me").get_json(); assert me["application"]["awaiting_answer"] and me["application"]["thread"][0]["title"] == "A question"
assert client(C).post("/api/partner/reply", json={"text": "Gaming servers."}).get_json()["success"] and len(jobs("partner_reply")) == 1
assert not client(C).get("/api/partner/me").get_json()["application"]["awaiting_answer"]
assert client("900").post(f"/api/owner/partners/app/{capp['_id']}/decide", json={"decision": "deny", "reason": "Not now"}).get_json()["success"]
me = client(C).get("/api/partner/me").get_json(); assert me["application"]["status"] == "denied" and not me["can_apply"] and "declined" in me["apply_reason"]
assert client(C).post("/api/partner/apply", json=FORM).status_code == 429
assert client("900").post(f"/api/owner/partners/app/{capp['_id']}/resend", json={}).status_code == 409
print("conversation ok")

# ---- 10. no database: clean errors, never a crash
K.PS = None
r = client(A).get("/api/partner/me"); assert r.status_code == 503 and "database" in r.get_json()["error"]
assert client("900").get("/api/owner/partners").status_code == 503
print("PARTNER WEB TESTS PASSED")

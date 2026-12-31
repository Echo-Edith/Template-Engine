import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, json
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL", "OWNER_IDS"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock, keep_alive as K, partners as P
db = mongomock.MongoClient().db
K.db_settings, K.db_premium, K.db_owner_jobs, K.db_web_users = db.settings, db.premium, db.jobs, db.web
K.PS = P.store_from(db); P.ensure_indexes(K.PS)
K.OWNER_IDS.add("900"); K.wake.poke = lambda *a, **k: False
K._names_fast = lambda ids: {str(i): f"name{i}" for i in ids}
K.DISCORD_BOT_TOKEN = "token"
A, EMP, EMP2, NOBODY = "111111111111111111", "333333333333333333", "444444444444444444", "555555555555555555"
TARGET = "123456789012345678"
FORM = {"name": "Alex Doe", "studio": "Alex Studio", "services": "We build community servers for clients.", "usage": "To build client servers quickly.", "discord_username": "alex"}
LAYOUT = {"categories": [{"name": "SECRETLAYOUTMARK", "channels": [{"name": "general"}]}], "roles": []}
def client(uid=None):
    c = K.app.test_client()
    if uid:
        with c.session_transaction() as s: s["user"] = {"id": uid, "username": "u" + uid[:3], "avatar": "a"}
    return c
def jobs(t=None): return [j for j in db.jobs.find({}) if t is None or j["type"] == t]

# a workspace with an owner, one builder, one person who may not build
K.PS.apps.insert_one  # (store is ready)
app = P.submit_application(K.PS, A, FORM); _, ws = P.approve_application(K.PS, app["_id"], "900"); WS = ws["_id"]
for uid, perms in ((EMP, {"free_build": True}), (EMP2, {"free_build": False})):
    inv = P.invite_member(K.PS, WS, A, uid, perms); P.respond_invite(K.PS, uid, inv["_id"], True)

# stand-ins for Discord and the cooldown
posts = []; refunds = []; mode = {"fail": False, "n": 0}
class Resp:
    def __init__(s, code, body): s.status_code = code; s._b = body; s.text = json.dumps(body)
    def json(s): return s._b
def fake_post(url, headers=None, files=None, timeout=None):
    posts.append({"url": url, "payload": json.loads(files["payload_json"][1]), "blueprint": json.loads(files["files[0]"][1])})
    if mode["fail"]: return Resp(500, {"message": "no"})
    mode["n"] += 1; return Resp(200, {"id": str(880000000000000000 + mode["n"])})
K.requests.post = fake_post
K.cooldown_take = lambda uid: (True, 123.0); K.cooldown_refund = lambda uid, stamp: refunds.append(uid)
def body(**kw): return dict({"target_server_id": TARGET, "server_name": "Client Hub", "prompt": "a hub", "layout": LAYOUT, "categories_count": 1, "channels_count": 1, "roles_count": 0}, **kw)
def post(uid, ws, action, data): return client(uid).post(f"/api/partner/ws/{ws}/{action}", json=data)

# ---- 1. access
assert client().post(f"/api/partner/ws/{WS}/build", json=body()).status_code == 401
assert post(NOBODY, WS, "build", body()).status_code == 404 and not posts
r = post(EMP2, WS, "build", body()); assert r.status_code == 403 and "not allowed" in r.get_json()["error"] and not posts
d = client(EMP2).get(f"/api/partner/ws/{WS}").get_json(); assert d["can"]["build"] is False and "not allowed" in d["build_note"]
d = client(EMP).get(f"/api/partner/ws/{WS}").get_json(); assert d["can"]["build"] is True and d["can"]["approve_builds"] is False and d["settings"] == {"require_approval": False, "require_client": False} and d["builds"] == []
d = client(A).get(f"/api/partner/ws/{WS}").get_json(); assert d["can"]["approve_builds"] is True and d["can"]["owner"] is True
print("access ok")

# ---- 2. approval off: queued and logged in the design channel with the workspace named
r = post(EMP, WS, "build", body()); j = r.get_json()
assert r.status_code == 200 and j["success"] and j["awaiting_approval"] is False and j["build_id"].startswith("88"), j
p = posts[-1]; assert p["url"].endswith(f"/channels/{K.NON_PREMIUM_DESIGN_CHANNEL_ID}/messages")
assert p["payload"]["embeds"][0]["title"] == "Workspace Build Submitted" and "Alex Studio" in p["payload"]["embeds"][0]["description"] and "Not required" in p["payload"]["embeds"][0]["description"]
bp = p["blueprint"]; assert bp["workspace_id"] == WS and bp["workspace_build_id"] == j["workspace_build_id"] and bp["submitting_user_id"] == EMP and bp["target_server_id"] == TARGET and bp["layout"] == LAYOUT
doc = db.partner_builds.find_one({"_id": j["workspace_build_id"]}); assert doc["status"] == "queued" and doc["message_id"] == j["build_id"] and doc["channel_id"] == str(K.NON_PREMIUM_DESIGN_CHANNEL_ID)
assert not jobs("partner_build_notify") and not refunds
d = client(EMP).get(f"/api/partner/ws/{WS}").get_json(); assert len(d["builds"]) == 1 and d["builds"][0]["name"] == f"name{EMP}" and d["builds"][0]["status"] == "queued"
assert "SECRETLAYOUTMARK" not in json.dumps(d) and "blueprint" not in json.dumps(d), "the saved design never goes to the browser"
print("submit ok")

# ---- 3. only the owner changes the setting
assert post(EMP, WS, "settings", {"require_approval": True}).status_code == 403
r = post(A, WS, "settings", {"require_approval": True}).get_json(); assert r["settings"]["require_approval"] is True
assert client(EMP).get(f"/api/partner/ws/{WS}").get_json()["settings"]["require_approval"] is True

# ---- 4. approval on: the employee waits, the owner does not, approvers are told by a job
r = post(EMP, WS, "build", body(server_name="Second")); j = r.get_json(); assert j["awaiting_approval"] is True and "approval" in j["message"].lower(), j
assert "Waiting for approval" in posts[-1]["payload"]["embeds"][0]["description"]
wid = j["workspace_build_id"]; assert db.partner_builds.find_one({"_id": wid})["status"] == "awaiting_approval"
assert [x["params"]["build_id"] for x in jobs("partner_build_notify")] == [wid]
jo = post(A, WS, "build", body(server_name="Owner build")).get_json(); assert jo["awaiting_approval"] is False
assert "Approved automatically" in posts[-1]["payload"]["embeds"][0]["description"] and len(jobs("partner_build_notify")) == 1
# the employee sees only their own, the owner sees everything
mine = client(EMP).get(f"/api/partner/ws/{WS}").get_json()["builds"]; alls = client(A).get(f"/api/partner/ws/{WS}").get_json()["builds"]
assert {b["user_id"] for b in mine} == {EMP} and {b["user_id"] for b in alls} == {EMP, A} and len(alls) == 3
print("approval ok")

# ---- 5. deciding
assert post(EMP, WS, "build_decide", {"id": wid, "approve": True}).status_code == 403
assert post(NOBODY, WS, "build_decide", {"id": wid, "approve": True}).status_code == 404
assert post(A, WS, "build_decide", {"id": "nope", "approve": True}).status_code == 404
db.partner_builds.update_one({"_id": wid}, {"$set": {"message_id": ""}})
r = post(A, WS, "build_decide", {"id": wid, "approve": True}); assert r.status_code == 409 and "still being sent" in r.get_json()["error"]
db.partner_builds.update_one({"_id": wid}, {"$set": {"message_id": "880000000000000002"}})
r = post(A, WS, "build_decide", {"id": wid, "approve": True, "note": "ok"}).get_json(); assert r["success"] and r["build"]["status"] == "approved" and "blueprint" not in json.dumps(r)
assert [x["params"]["build_id"] for x in jobs("partner_build_decision")] == [wid]
assert post(A, WS, "build_decide", {"id": wid, "approve": False}).status_code == 409 and len(jobs("partner_build_decision")) == 1
print("decide ok")

# ---- 6. cancelling
r = post(EMP, WS, "build", body(server_name="Third")).get_json(); cid = r["workspace_build_id"]
assert post(EMP2, WS, "build_cancel", {"id": cid}).status_code == 403 or post(EMP2, WS, "build_cancel", {"id": cid}).status_code == 404
assert post(EMP, WS, "build_cancel", {"id": cid}).get_json()["build"]["status"] == "cancelled"
assert post(EMP, WS, "build_cancel", {"id": cid}).status_code == 409
print("cancel ok")

# ---- 7. validation and blocked servers do not use up a submission; a failed delivery gives it back
refunds.clear()
r = post(EMP, WS, "build", body(target_server_id="12")); assert r.status_code == 400 and refunds == [EMP], refunds
r = post(EMP, WS, "build", body(layout="nope")); assert r.status_code == 400
K.get_blacklist = lambda: {"guilds": [TARGET], "users": []}
r = post(EMP, WS, "build", body()); assert r.status_code == 403 and "blocked" in r.get_json()["error"]
K.get_blacklist = lambda: {"guilds": [], "users": []}
refunds.clear(); mode["fail"] = True; before = db.partner_builds.count_documents({"status": "failed"})
r = post(A, WS, "build", body()); assert r.status_code == 502 and refunds == [A], (r.status_code, refunds)
assert db.partner_builds.count_documents({"status": "failed"}) == before + 1; mode["fail"] = False
print("failures ok")

# ---- 8. a suspended workspace cannot build or decide
P.set_status(K.PS, WS, "suspended", "900")
assert post(EMP, WS, "build", body()).status_code == 403 and post(A, WS, "build", body()).status_code == 403
assert post(A, WS, "build_decide", {"id": wid, "approve": True}).status_code == 403
P.set_status(K.PS, WS, "active", "900")

# ---- 9. owner panel sees the log, without designs
o = client("900").get(f"/api/owner/partners/ws/{WS}").get_json(); assert o["success"] and len(o["builds"]) >= 4 and o["builds"][0]["name"].startswith("name") and "blueprint" not in json.dumps(o) and "SECRETLAYOUTMARK" not in json.dumps(o)
assert client(A).get(f"/api/owner/partners/ws/{WS}").status_code == 404


# ---- client or project name
d = client(EMP).get(f"/api/partner/ws/{WS}").get_json(); assert d["settings"] == {"require_approval": True, "require_client": False}
r = post(A, WS, "build", body(client="Nova Gaming")).get_json(); assert r["success"]
assert "Nova Gaming" in posts[-1]["payload"]["embeds"][0]["description"] and "**Client**" in posts[-1]["payload"]["embeds"][0]["description"]
assert db.partner_builds.find_one({"_id": r["workspace_build_id"]})["client"] == "Nova Gaming"
assert "**Client**" not in (post(A, WS, "build", body()) and posts[-1]["payload"]["embeds"][0]["description"]), "no Client line when none was given"
assert post(EMP, WS, "settings", {"require_client": True}).status_code == 403                      # owner only
s1 = post(A, WS, "settings", {"require_client": True}).get_json()["settings"]; assert s1 == {"require_approval": True, "require_client": True}, s1   # the approval switch is left alone
refunds.clear(); n = len(posts); r = post(EMP, WS, "build", body()); assert r.status_code == 400 and "which client" in r.get_json()["error"] and refunds == [EMP] and len(posts) == n
r = post(EMP, WS, "build", body(client="Nova Gaming")).get_json(); assert r["success"] and r["awaiting_approval"] is True
b = [x for x in client(A).get(f"/api/partner/ws/{WS}").get_json()["builds"] if x["id"] == r["workspace_build_id"]][0]; assert b["client"] == "Nova Gaming"
o = client("900").get(f"/api/owner/partners/ws/{WS}").get_json(); assert any(x["client"] == "Nova Gaming" for x in o["builds"])
s2 = post(A, WS, "settings", {"require_approval": False}).get_json()["settings"]; assert s2 == {"require_approval": False, "require_client": True}, s2
post(A, WS, "settings", {"require_client": False}); post(A, WS, "settings", {"require_approval": True})
print("client name ok")

# ---- 10. the personal generator still works the old way through the shared helper
posts.clear(); mode["n"] = 0
r = client(NOBODY).post("/api/submit-design", json=body()); j = r.get_json(); assert r.status_code == 200 and j["success"] and j["build_id"] == "880000000000000001", (r.status_code, j)
assert posts[-1]["payload"]["embeds"][0]["title"] == "Standard Design Submitted" and "workspace_id" not in posts[-1]["blueprint"] and posts[-1]["blueprint"]["submitting_user_id"] == NOBODY
mode["fail"] = True; r = client(NOBODY).post("/api/submit-design", json=body()); assert r.status_code == 502 and "was not sent" in r.get_json()["error"]
mode["fail"] = False; K.DISCORD_BOT_TOKEN = ""; r = client(NOBODY).post("/api/submit-design", json=body()); assert r.status_code == 502 and "token" in r.get_json()["error"]
print("personal submit ok")
print("PARTNER BUILD WEB TESTS PASSED")

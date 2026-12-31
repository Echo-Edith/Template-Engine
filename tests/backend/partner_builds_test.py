import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, threading
sys.path.insert(0, str(ROOT))
import mongomock, partners as P
S = P.store_from(mongomock.MongoClient().db); P.ensure_indexes(S)
OWN, EMP, EMP2, OUT, ADM = "111111111111111111", "222222222222222222", "333333333333333333", "444444444444444444", "900000000000000001"
TARGET = "123456789012345678"
FORM = {"name": "Ada Lovelace", "studio": "Analytical Studio", "services": "We build community servers for game studios.", "usage": "Free builds for our client servers every week.", "discord_username": "ada"}
def err(fn, *a, code=None, text=None, **k):
    try: fn(*a, **k)
    except P.PartnerError as e:
        assert code is None or e.status == code, (e.message, e.status, code)
        assert text is None or text.lower() in e.message.lower(), (e.message, text); return e
    raise AssertionError("expected PartnerError: " + (text or str(code)))
app = P.submit_application(S, OWN, FORM); _, ws = P.approve_application(S, app["_id"], ADM); WS = ws["_id"]
def join(uid, perms):
    inv = P.invite_member(S, WS, OWN, uid, perms); P.respond_invite(S, uid, inv["_id"], True)
join(EMP, {"free_build": True}); join(EMP2, {"free_build": False})
BP = {"layout": {"categories": [{"name": "Info", "channels": [{"name": "rules"}]}], "roles": []}}
def data(**kw): return dict({"target_server_id": TARGET, "blueprint": BP, "server_name": "Client Hub", "prompt": "a hub", "categories": 1, "channels": 1, "roles": 0}, **kw)

# permission labels and defaults
assert "approve_builds" in P.OWNER_PERMS and P.OWNER_PERMS["approve_builds"] is True and P.EMPLOYEE_PERMS["approve_builds"] is False
assert P.require_approval(S.workspaces.find_one({"_id": WS})) is False

# no approval needed: queued, logged, never held
b1 = P.create_build(S, EMP, WS, data()); assert b1["status"] == "queued" and not b1["needs_approval"] and not b1["auto_approved"]
assert S.activity.count_documents({"ws": WS, "action": "build_submitted"}) == 1 if hasattr(S, "activity") else True
# access rules
err(P.create_build, S, OUT, WS, data(), code=404)                         # not in the workspace
err(P.create_build, S, EMP2, WS, data(), code=403, text="not allowed")    # no free_build right
err(P.create_build, S, EMP, WS, data(target_server_id="12"), code=400, text="server id")
err(P.create_build, S, EMP, WS, data(blueprint={}), code=400, text="no design")
err(P.create_build, S, EMP, WS, data(blueprint={"layout": {"x": "y" * 600_000}}), code=413)
err(P.create_build, S, EMP, WS, data(blueprint="nope"), code=400)

# approval on: employees wait, the owner and approvers do not
P.set_require_approval(S, WS, True, OWN); assert P.require_approval(S.workspaces.find_one({"_id": WS}))
b2 = P.create_build(S, EMP, WS, data()); assert b2["status"] == "awaiting_approval" and b2["needs_approval"]
b3 = P.create_build(S, OWN, WS, data()); assert b3["status"] == "queued" and b3["auto_approved"] and not b3["needs_approval"]
P.set_member_perms(S, WS, EMP2, {"free_build": True, "approve_builds": True}, OWN)
b4 = P.create_build(S, EMP2, WS, data()); assert b4["status"] == "queued" and b4["auto_approved"]
assert set(P.approver_ids(S, WS)) == {OWN, EMP2}
err(P.set_require_approval, S, "nope", True, OWN, code=404)

# per-person and per-workspace caps
for _ in range(P.MAX_AWAITING_USER - 1): P.create_build(S, EMP, WS, data())
err(P.create_build, S, EMP, WS, data(), code=429, text="waiting for approval")

# the gate holds, rejects mismatches, and lets approved builds through exactly once
v, text, _ = P.build_gate(S, b2["_id"], EMP, TARGET); assert v == "hold" and "approver" in text
assert P.build_gate(S, b2["_id"], OUT, TARGET)[0] == "reject"             # somebody else's id
assert P.build_gate(S, b2["_id"], EMP, "999999999999999999")[0] == "reject"  # different target server
assert P.build_gate(S, "nope", EMP, TARGET)[0] == "reject"
# only approvers decide
err(P.decide_build, S, WS, b2["_id"], EMP, True, code=403)
err(P.decide_build, S, WS, b2["_id"], OUT, True, code=404)
err(P.decide_build, S, WS, "nope", OWN, True, code=404)
d = P.decide_build(S, WS, b2["_id"], EMP2, True, "ok"); assert d["status"] == "approved" and d["decided_by"] == EMP2
err(P.decide_build, S, WS, b2["_id"], OWN, False, code=409, text="already")
err(P.cancel_build, S, WS, b2["_id"], EMP, code=409)                       # too late to cancel
# two approvers at once: exactly one wins, and exactly one build starts
b5 = P.create_build(S, EMP, WS, data()); res = []; barrier = threading.Barrier(6)
def decide(who, yes):
    barrier.wait()
    try: P.decide_build(S, WS, b5["_id"], who, yes); res.append("ok")
    except P.PartnerError as e: res.append(e.status)
ts = [threading.Thread(target=decide, args=(OWN if i % 2 else EMP2, bool(i % 2))) for i in range(6)]; [t.start() for t in ts]; [t.join() for t in ts]
assert res.count("ok") == 1 and res.count(409) == 5, res
runs = []; barrier2 = threading.Barrier(6)
def gate():
    barrier2.wait(); runs.append(P.build_gate(S, b2["_id"], EMP, TARGET)[0])
ts = [threading.Thread(target=gate) for _ in range(6)]; [t.start() for t in ts]; [t.join() for t in ts]
assert runs.count("run") == 1 and runs.count("reject") == 5, runs
assert S.builds.find_one({"_id": b2["_id"]})["status"] == "building"
assert P.build_gate(S, b2["_id"], EMP, TARGET)[0] == "reject"              # a second try never runs it again
# the bot reports back and the log follows
P.build_progress(S, b2["_id"], "done", "Server built"); x = S.builds.find_one({"_id": b2["_id"]}); assert x["status"] == "done" and x["detail"] == "Server built" and x["finished_at"]
P.build_progress(S, b2["_id"], "failed", "late"); assert S.builds.find_one({"_id": b2["_id"]})["status"] == "done"   # a finished build does not flip
P.build_progress(None, "x", "done"); P.build_progress(S, "missing", "done"); P.build_progress(S, b2["_id"], "bogus")  # never raises
# declined builds never run
b6 = P.create_build(S, EMP, WS, data()); P.decide_build(S, WS, b6["_id"], OWN, False, "not now")
assert S.builds.find_one({"_id": b6["_id"]})["status"] == "rejected" and P.build_gate(S, b6["_id"], EMP, TARGET)[0] == "reject"
# cancel: own build only while waiting
b7 = P.create_build(S, EMP, WS, data()); err(P.cancel_build, S, WS, b7["_id"], OUT, code=404)
err(P.cancel_build, S, WS, "nope", EMP, code=404)
assert P.cancel_build(S, WS, b7["_id"], EMP)["status"] == "cancelled"
err(P.cancel_build, S, WS, b7["_id"], EMP, code=409)
# a build that was approved loses its right when the workspace is suspended or the person loses free_build
b8 = P.create_build(S, EMP, WS, data()); P.decide_build(S, WS, b8["_id"], OWN, True)
P.set_status(S, WS, "suspended", ADM)
v, text, _ = P.build_gate(S, b8["_id"], EMP, TARGET); assert v == "reject" and S.builds.find_one({"_id": b8["_id"]})["status"] == "rejected"
err(P.create_build, S, EMP, WS, data(), code=403)
err(P.decide_build, S, WS, P.create_build.__name__ and b2["_id"], OWN, True, code=403)
P.set_status(S, WS, "active", ADM)
b9 = P.create_build(S, EMP, WS, data()); P.decide_build(S, WS, b9["_id"], OWN, True)
P.set_member_perms(S, WS, EMP, {"free_build": False}, OWN)
assert P.build_gate(S, b9["_id"], EMP, TARGET)[0] == "reject"
P.set_member_perms(S, WS, EMP, {"free_build": True}, OWN)
# delivery failure
b10 = P.create_build(S, OWN, WS, data()); P.attach_delivery(S, b10["_id"], 5, 6); assert S.builds.find_one({"_id": b10["_id"]})["message_id"] == "6"
P.fail_delivery(S, b10["_id"], "Discord said no"); assert S.builds.find_one({"_id": b10["_id"]})["status"] == "failed"
P.fail_delivery(S, b2["_id"], "x"); assert S.builds.find_one({"_id": b2["_id"]})["status"] == "done"   # does not touch finished builds
# release payload names the workspace
rp = P.release_payload(S.builds.find_one({"_id": b9["_id"]})); assert rp["workspace_id"] == WS and rp["workspace_build_id"] == b9["_id"] and "layout" in rp
# visibility: approvers see all, employees see only their own, and no blueprint leaks
mine = P.list_builds(S, WS, S.members.find_one({"_id": f"{WS}:{EMP}"})); alls = P.list_builds(S, WS, S.members.find_one({"_id": f"{WS}:{OWN}"}))
assert mine and all(b["user_id"] == EMP for b in mine) and len(alls) > len(mine) and all("blueprint" not in b for b in alls)
assert set(P.pub_build(alls[0])) >= {"id", "status", "label", "server_name", "target_server_id", "created", "user_id"} and "blueprint" not in P.pub_build(alls[0])
det = P.workspace_detail(S, WS); assert "builds" in det and all("blueprint" not in b for b in det["builds"])
assert P.pub_ws(S.workspaces.find_one({"_id": WS}))["require_approval"] is True
# the free-build right never leaks to personal use: is_partner_free still reflects membership only
assert P.is_partner_free(S, EMP) and not P.is_partner_free(S, OUT)

# client or project name: optional by default, required when the owner says so
P.set_require_approval(S, WS, False, OWN)
assert P.require_client(S.workspaces.find_one({"_id": WS})) is False and P.pub_ws(S.workspaces.find_one({"_id": WS}))["require_client"] is False
bc = P.create_build(S, EMP, WS, data(client="  Nova   Gaming  ")); assert bc["client"] == "Nova Gaming" and P.pub_build(bc)["client"] == "Nova Gaming"
assert P.create_build(S, EMP, WS, data())["client"] == ""                                   # optional while the switch is off
assert P.create_build(S, EMP, WS, data(client="x" * 500))["client"] == "x" * 80             # never longer than 80
assert P.set_require_client(S, WS, True, OWN) is True and P.require_client(S.workspaces.find_one({"_id": WS})) is True
err(P.create_build, S, EMP, WS, data(), code=400, text="which client")
err(P.create_build, S, EMP, WS, data(client="   "), code=400, text="which client")
err(P.create_build, S, OWN, WS, data(client=""), code=400, text="which client")             # the owner is asked too
assert P.create_build(S, EMP, WS, data(client="Nova Gaming"))["client"] == "Nova Gaming" and P.create_build(S, OWN, WS, data(client="Own site"))["client"] == "Own site"
assert S.activity.count_documents({"ws": WS, "action": "set_require_client"}) == 1 if hasattr(S, "activity") else True
err(P.set_require_client, S, "nope", True, OWN, code=404)
assert P.set_require_client(S, WS, False, OWN) is False and P.create_build(S, EMP, WS, data())["client"] == ""
assert P.require_approval(S.workspaces.find_one({"_id": WS})) is False                      # the two switches do not touch each other
print("PARTNER BUILDS TESTS PASSED")

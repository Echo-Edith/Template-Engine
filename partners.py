"""Workspaces: studios and teams apply, get their own workspace, invite employees and manage client projects.

The database is the only source of truth. The website (keep_alive.py) and the bot (cogs/partner.py,
cogs/features.py) both use these functions, so they always agree about who owns what, who is a member
and what state a workspace is in. A Discord role is only a label that the bot keeps in sync with this data.
"""
import re
import json
import time
import uuid
from datetime import datetime, timezone

try:
    from pymongo import ReturnDocument
except Exception:                                    # tests without pymongo still import this file
    class ReturnDocument:                            # pragma: no cover
        AFTER = True

MAIN_GUILD_ID = 1284513257574629458
WORKSPACE_ROLE_ID = 1587088862591721542

WS_STATUSES = ("pending", "active", "suspended", "closed")
PROJECT_STATUSES = ("planning", "active", "review", "done", "archived")
INVITE_DAYS = 7
CLAIM_SECONDS = 90                 # while one administrator is processing an application nobody else can
DENY_COOLDOWN = 24 * 3600          # a declined applicant waits a day before applying again
MAX_MEMBERS = 50
MAX_OWNED = 5                       # workspaces one person can own at the same time
BAN_KIND = "ws_ban"                 # bans live in the settings collection as documents with this kind
MAX_PENDING_INVITES = 25
MAX_PROJECTS = 200
MAX_THREAD = 40

MAX_BUILD_BYTES = 500_000          # the biggest blueprint a workspace build may hold
MAX_AWAITING = 30                  # builds waiting for approval, per workspace
MAX_AWAITING_USER = 5              # builds waiting for approval, per person
BUILD_STATUSES = ("awaiting_approval", "queued", "approved", "building", "done", "failed", "rejected", "cancelled")
BUILD_LABELS = {"awaiting_approval": "Awaiting approval", "queued": "Queued", "approved": "Approved", "building": "Building",
                "done": "Built", "failed": "Failed", "rejected": "Declined", "cancelled": "Cancelled"}

OWNER_PERMS = {"all_projects": True, "manage_projects": True, "free_build": True, "approve_builds": True}
EMPLOYEE_PERMS = {"all_projects": False, "manage_projects": False, "free_build": True, "approve_builds": False}
PERM_LABELS = {"all_projects": "See every project", "manage_projects": "Create and edit projects", "free_build": "Build servers in the workspace",
               "approve_builds": "Approve builds"}

ID_RE = re.compile(r"^\d{17,20}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
APP_FIELDS = {                      # field: (label, minimum length, maximum length)
    "name": ("Your name", 2, 80),
    "studio": ("Studio or organization", 2, 80),
    "services": ("What you offer", 10, 800),
    "usage": ("What you will use Tobi for", 10, 800),
    "discord_username": ("Discord username", 2, 40),
}


class PartnerError(Exception):
    """Something the person can fix or should be told about. `status` is the HTTP code the website answers with."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


class Store:
    def __init__(self, apps, workspaces, members, invites, projects, log, settings, builds=None):
        self.apps, self.workspaces, self.members = apps, workspaces, members
        self.invites, self.projects, self.logs, self.settings, self.builds = invites, projects, log, settings, builds

    @property
    def ready(self):
        return all(c is not None for c in (self.apps, self.workspaces, self.members, self.invites, self.projects, self.logs, self.settings, self.builds))


def store_from(db):
    """Builds the store from a pymongo Database."""
    return Store(db["partner_applications"], db["partner_workspaces"], db["partner_members"], db["partner_invites"],
                 db["partner_projects"], db["partner_log"], db["settings"], db["partner_builds"])


def ensure_indexes(S):
    try:
        S.apps.create_index([("user_id", 1), ("status", 1)])
        S.apps.create_index([("created_at", -1)])
        S.workspaces.create_index([("owner_id", 1)])
        S.members.create_index([("user_id", 1), ("status", 1)])
        S.members.create_index([("ws", 1)])
        S.invites.create_index([("ws", 1), ("user_id", 1), ("status", 1)])
        S.invites.create_index([("user_id", 1), ("status", 1)])
        S.projects.create_index([("ws", 1), ("updated_at", -1)])
        S.logs.create_index([("at", -1)])
        S.logs.create_index([("ws", 1), ("at", -1)])
        S.builds.create_index([("ws", 1), ("created_at", -1)])
        S.builds.create_index([("user_id", 1), ("status", 1)])
    except Exception as e:
        print(f"[Partner Index Error] {e}")


# ------------------------------------------------------------------ small helpers
def now():
    return time.time()


def valid_id(value):
    return bool(ID_RE.match(str(value or "")))


def clean(value, limit, multiline=False):
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(value if value is not None else ""))
    if multiline:
        s = re.sub(r"[ \t]+\n", "\n", s)
        s = re.sub(r"\n{3,}", "\n\n", s)
    else:
        s = re.sub(r"\s+", " ", s)
    return s.strip()[:limit]


def require(S):
    if S is None or not S.ready:
        raise PartnerError("The workspace system needs the database, which is not connected right now.", 503)


def log(S, ws_id, actor, action, target="", detail=""):
    """Every administrative action is written here with who did it and when. It never stops the action itself."""
    try:
        S.logs.insert_one({"at": now(), "ws": str(ws_id or ""), "actor": str(actor or ""), "action": str(action),
                           "target": str(target or ""), "detail": clean(detail, 300)})
    except Exception as e:
        print(f"[Partner Log Error] {e}")


def _sanitize_perms(perms):
    base = dict(EMPLOYEE_PERMS)
    if isinstance(perms, dict):
        for key in EMPLOYEE_PERMS:
            if key in perms:
                base[key] = bool(perms[key])
    return base


# ------------------------------------------------------------------ settings
def get_config(S):
    try:
        doc = S.settings.find_one({"_id": "partner_config"}) or {}
    except Exception:
        doc = {}
    return {"channel_id": str(doc.get("channel_id") or "")}


def set_channel(S, channel_id, actor):
    require(S)
    cid = str(channel_id or "").strip()
    if cid and not valid_id(cid):
        raise PartnerError("Enter a valid channel ID, or leave it empty to turn notifications off.")
    S.settings.update_one({"_id": "partner_config"}, {"$set": {"channel_id": cid, "by": str(actor), "at": now()}}, upsert=True)
    log(S, "", actor, "set_channel", cid, "Application channel changed")
    return cid


# ------------------------------------------------------------------ bans from workspaces
def _ban_id(user_id):
    return f"{BAN_KIND}:{user_id}"


def get_ban(S, user_id):
    """The ban record for this person, or None."""
    if S is None or not S.ready or not valid_id(user_id):
        return None
    return S.settings.find_one({"_id": _ban_id(str(user_id))})


def is_banned(S, user_id):
    return get_ban(S, user_id) is not None


def _banned_text(ban):
    reason = clean((ban or {}).get("reason"), 300)
    return "You are banned from workspaces for breaking the workspace rules." + (f" Reason: {reason}" if reason else "")


def _refuse_if_banned(S, user_id, who="You"):
    ban = get_ban(S, user_id)
    if ban is not None:
        raise PartnerError(_banned_text(ban) if who == "You" else "That person is banned from workspaces.", 403)


def list_bans(S, limit=200):
    require(S)
    return list(S.settings.find({"kind": BAN_KIND}).sort("at", -1).limit(limit))


def ban_user(S, user_id, actor, reason=""):
    """Bans one person from every workspace feature. They lose their place in every workspace, any waiting
    application is declined, invitations to them are cancelled and the workspaces they own are suspended
    (an administrator can reactivate them or give them to someone else). Returns who needs a role update."""
    require(S)
    uid = str(user_id or "").strip()
    if not valid_id(uid):
        raise PartnerError("Enter a valid Discord ID (a number with 17 to 20 digits).")
    if uid == str(actor):
        raise PartnerError("You cannot ban yourself.", 409)
    reason = clean(reason, 300)
    t = now()
    doc = {"_id": _ban_id(uid), "kind": BAN_KIND, "user_id": uid, "reason": reason, "by": str(actor), "at": t}
    res = S.settings.update_one({"_id": doc["_id"]}, {"$setOnInsert": doc}, upsert=True)      # atomic: two clicks cannot double-ban
    if res.upserted_id is None:
        raise PartnerError("That person is already banned from workspaces.", 409)
    owned = list(S.workspaces.find({"owner_id": uid}))
    affected_ws = set(m["ws"] for m in S.members.find({"user_id": uid}))
    S.members.update_many({"user_id": uid, "status": "active"}, {"$set": {"status": "banned"}})
    suspended = []
    for w in owned:
        affected_ws.add(w["_id"])
        if w.get("status") == "active":
            S.workspaces.update_one({"_id": w["_id"]}, {"$set": {"status": "suspended", "updated_at": t, "status_by": str(actor),
                                                                 "status_reason": "The owner was banned from workspaces."}})
            suspended.append(w["_id"])
            log(S, w["_id"], actor, "suspend", uid, "The owner was banned from workspaces.")
    S.invites.update_many({"user_id": uid, "status": "pending"}, {"$set": {"status": "revoked"}})
    S.apps.update_many({"user_id": uid, "status": "pending"},
                       {"$set": {"status": "denied", "reviewed_by": str(actor), "reviewed_at": t, "deny_reason": "Banned from workspaces.",
                                 "claimed_by": "", "claim_until": 0.0}})
    for ws_id in affected_ws:
        for p in S.projects.find({"ws": ws_id, "assignees": uid}):
            S.projects.update_one({"_id": p["_id"]}, {"$pull": {"assignees": uid}})
    log(S, "", actor, "ban_user", uid, reason)
    people = {uid}
    for ws_id in suspended:
        people.update(member_ids(S, ws_id))
    return {"ban": doc, "suspended": suspended, "users": sorted(people)}


def unban_user(S, user_id, actor):
    """Lifts the ban and gives back the places the person had. Workspaces that were suspended because of the ban stay
    suspended until an administrator reactivates them."""
    require(S)
    uid = str(user_id or "").strip()
    if not valid_id(uid):
        raise PartnerError("Enter a valid Discord ID (a number with 17 to 20 digits).")
    gone = S.settings.delete_one({"_id": _ban_id(uid)})
    if gone.deleted_count == 0:
        raise PartnerError("That person is not banned from workspaces.", 404)
    S.members.update_many({"user_id": uid, "status": "banned"}, {"$set": {"status": "active"}})
    log(S, "", actor, "unban_user", uid)
    return {"users": [uid]}


# ------------------------------------------------------------------ applications
def latest_application(S, user_id):
    require(S)
    return S.apps.find_one({"user_id": str(user_id)}, sort=[("created_at", -1)])


def submit_application(S, user_id, form):
    require(S)
    uid = str(user_id)
    if not valid_id(uid):
        raise PartnerError("Log in with Discord first.", 401)
    form = form if isinstance(form, dict) else {}
    vals = {}
    for key, (label, lo, hi) in APP_FIELDS.items():
        v = clean(form.get(key), hi, multiline=key in ("services", "usage"))
        if len(v) < lo:
            raise PartnerError(f"{label} needs at least {lo} characters.")
        vals[key] = v
    _refuse_if_banned(S, uid)
    if S.workspaces.count_documents({"owner_id": uid}) >= MAX_OWNED:
        raise PartnerError(f"You can own up to {MAX_OWNED} workspaces.", 409)
    last = S.apps.find_one({"user_id": uid, "status": "denied"}, sort=[("reviewed_at", -1)])
    if last and now() - float(last.get("reviewed_at") or 0) < DENY_COOLDOWN:
        wait = int((DENY_COOLDOWN - (now() - float(last.get("reviewed_at") or 0))) // 3600) + 1
        raise PartnerError(f"Your last application was declined. You can apply again in about {wait} hour{'s' if wait != 1 else ''}.", 429)
    app_id = uuid.uuid4().hex[:12]
    fields = dict(vals, discord_id=uid, created_at=now(), thread=[], claimed_by="", claim_until=0.0, notify_error="", dm_failed=False)
    fields["_id"] = app_id
    # one atomic step: it only inserts when this person has no pending application, so two clicks cannot create two
    res = S.apps.update_one({"user_id": uid, "status": "pending"}, {"$setOnInsert": fields}, upsert=True)
    if res.upserted_id is None:
        raise PartnerError("You already have an application waiting for review.", 409)
    log(S, "", uid, "apply", app_id, vals["studio"])
    return S.apps.find_one({"_id": app_id})


def claim_application(S, app_id, actor):
    """Gives one administrator the exclusive right to decide an application for a short time."""
    require(S)
    t = now()
    doc = S.apps.find_one_and_update(
        {"_id": str(app_id), "status": "pending", "claim_until": {"$not": {"$gt": t}}},
        {"$set": {"claimed_by": str(actor), "claim_until": t + CLAIM_SECONDS}}, return_document=ReturnDocument.AFTER)
    if doc is not None:
        return doc
    cur = S.apps.find_one({"_id": str(app_id)})
    if cur is None:
        raise PartnerError("That application no longer exists.", 404)
    if cur.get("status") != "pending":
        raise PartnerError(f"This application was already {cur.get('status')}.", 409)
    raise PartnerError("Another administrator is processing this application right now. Try again in a moment.", 409)


def release_claim(S, app_id):
    try:
        S.apps.update_one({"_id": str(app_id)}, {"$set": {"claimed_by": "", "claim_until": 0.0}})
    except Exception as e:
        print(f"[Partner Claim Release Error] {e}")


def approve_application(S, app_id, actor):
    waiting = S.apps.find_one({"_id": str(app_id)})
    if waiting is not None:
        _refuse_if_banned(S, waiting.get("user_id"), who="That person")
    app = claim_application(S, app_id, actor)
    try:
        ws = _activate_workspace_for(S, app, actor)
        S.apps.update_one({"_id": app["_id"]}, {"$set": {"status": "approved", "reviewed_by": str(actor), "reviewed_at": now(),
                                                        "workspace_id": ws["_id"], "claimed_by": "", "claim_until": 0.0}})
    except Exception:
        release_claim(S, app["_id"])
        raise
    log(S, ws["_id"], actor, "approve_application", app["user_id"], app.get("studio", ""))
    return S.apps.find_one({"_id": app["_id"]}), ws


def deny_application(S, app_id, actor, reason=""):
    app = claim_application(S, app_id, actor)
    try:
        S.apps.update_one({"_id": app["_id"]}, {"$set": {"status": "denied", "reviewed_by": str(actor), "reviewed_at": now(),
                                                        "deny_reason": clean(reason, 300), "claimed_by": "", "claim_until": 0.0}})
    except Exception:
        release_claim(S, app["_id"])
        raise
    log(S, "", actor, "deny_application", app["user_id"], clean(reason, 200))
    return S.apps.find_one({"_id": app["_id"]})


def _activate_workspace_for(S, app, actor):
    uid = str(app["user_id"])
    t = now()
    ws = S.workspaces.find_one({"app_id": app["_id"]})                   # each application makes its own workspace
    if ws is None and S.workspaces.count_documents({"owner_id": uid}) >= MAX_OWNED:
        raise PartnerError(f"That person already owns {MAX_OWNED} workspaces.", 409)
    if ws is None:
        ws = {"_id": uuid.uuid4().hex[:12], "name": clean(app.get("studio"), 80) or "Workspace", "owner_id": uid, "status": "active",
              "revoked": False, "created_at": t, "updated_at": t, "app_id": app["_id"], "created_by": str(actor)}
        S.workspaces.insert_one(ws)
    else:
        S.workspaces.update_one({"_id": ws["_id"]}, {"$set": {"status": "active", "revoked": False, "updated_at": t}})
        ws = S.workspaces.find_one({"_id": ws["_id"]})
    _put_member(S, ws["_id"], uid, "owner", dict(OWNER_PERMS), actor)
    return ws


def _put_member(S, ws_id, uid, role, perms, actor):
    _refuse_if_banned(S, uid, who="That person")
    S.members.update_one({"_id": f"{ws_id}:{uid}"},
                         {"$set": {"ws": str(ws_id), "user_id": str(uid), "role": role, "perms": perms, "status": "active"},
                          "$setOnInsert": {"added_at": now(), "added_by": str(actor)}}, upsert=True)


def add_thread_message(S, app_id, who, text, title="", by=""):
    """Questions from an administrator and answers from the applicant. `who` is 'admin' or 'applicant'."""
    require(S)
    entry = {"from": who, "title": clean(title, 100), "text": clean(text, 1500, multiline=True), "by": str(by), "at": now()}
    if not entry["text"]:
        raise PartnerError("The message is empty.")
    cur = S.apps.find_one({"_id": str(app_id)})
    if cur is None:
        raise PartnerError("That application no longer exists.", 404)
    if cur.get("status") != "pending":
        raise PartnerError("This application is closed to new messages.", 409)
    if len(cur.get("thread", [])) >= MAX_THREAD:
        raise PartnerError("This conversation is full.", 409)
    S.apps.update_one({"_id": str(app_id), "status": "pending"}, {"$push": {"thread": entry}})
    return entry


def applicant_reply(S, user_id, app_id, text):
    require(S)
    app = S.apps.find_one({"_id": str(app_id), "user_id": str(user_id)})
    if app is None:
        raise PartnerError("That application is not yours.", 404)
    if not any(m.get("from") == "admin" for m in app.get("thread", [])):
        raise PartnerError("There is no question to answer.", 409)
    return add_thread_message(S, app_id, "applicant", text, by=user_id)


def set_notify_state(S, app_id, **fields):
    allowed = {k: v for k, v in fields.items() if k in ("channel_id", "message_id", "notify_error", "dm_failed")}
    if allowed:
        S.apps.update_one({"_id": str(app_id)}, {"$set": allowed})


# ------------------------------------------------------------------ workspaces and access
def get_access(S, user_id, ws_id=None):
    """What may this person do with workspaces? Returns {state, ws, member}. state is 'ok' only when the workspace is active."""
    require(S)
    uid = str(user_id)
    members = list(S.members.find({"user_id": uid, "status": "active"}).limit(20))
    if ws_id is not None:
        members = [m for m in members if m["ws"] == str(ws_id)]
    if not members:
        return {"state": "none", "ws": None, "member": None}
    wss = {w["_id"]: w for w in S.workspaces.find({"_id": {"$in": [m["ws"] for m in members]}})}
    best = None
    for m in members:
        ws = wss.get(m["ws"])
        if ws is None:
            continue
        state = effective_status(ws)
        item = {"state": "ok" if state == "active" else state, "ws": ws, "member": m}
        if state == "active":
            return item
        best = best or item
    return best or {"state": "none", "ws": None, "member": None}


def apply_status(S, user_id):
    """Can this person send an application right now? Returns (can_apply, reason)."""
    require(S)
    uid = str(user_id)
    ban = get_ban(S, uid)
    if ban is not None:
        return False, _banned_text(ban)
    if S.workspaces.count_documents({"owner_id": uid}) >= MAX_OWNED:
        return False, f"You can own up to {MAX_OWNED} workspaces."
    if S.apps.find_one({"user_id": uid, "status": "pending"}):
        return False, "Your application is waiting for review."
    last = S.apps.find_one({"user_id": uid, "status": "denied"}, sort=[("reviewed_at", -1)])
    if last and now() - float(last.get("reviewed_at") or 0) < DENY_COOLDOWN:
        wait = int((DENY_COOLDOWN - (now() - float(last.get("reviewed_at") or 0))) // 3600) + 1
        return False, f"Your last application was declined. You can apply again in about {wait} hour{'s' if wait != 1 else ''}."
    return True, ""


def my_workspaces(S, user_id):
    """Every workspace this person belongs to, with their membership: [(workspace, member)]."""
    require(S)
    members = list(S.members.find({"user_id": str(user_id), "status": "active"}).limit(20))
    wss = {w["_id"]: w for w in S.workspaces.find({"_id": {"$in": [m["ws"] for m in members]}})}
    return [(wss[m["ws"]], m) for m in members if m["ws"] in wss]


STATE_MESSAGES = {
    "active": "",
    "suspended": "This workspace is suspended. Management and free server building are paused until an administrator reactivates it.",
    "closed": "This workspace is closed. Management and free server building are off. Your data is kept.",
    "revoked": "Access for this workspace was revoked by an administrator. Management and free server building are off.",
    "pending": "This workspace is not active yet.",
}


def list_members(S, ws_id):
    require(S)
    return list(S.members.find({"ws": str(ws_id), "status": "active"}).sort("added_at", 1).limit(MAX_MEMBERS + 5))


def list_invites(S, ws_id):
    require(S)
    _expire_invites(S)
    return list(S.invites.find({"ws": str(ws_id), "status": "pending"}).sort("created_at", -1).limit(MAX_PENDING_INVITES + 5))


def effective_status(ws):
    if ws.get("revoked"):
        return "revoked"
    return ws.get("status", "pending")


def is_partner_free(S, user_id):
    """True when this person builds servers for free through a partner workspace. Checked fresh each time, so
    suspending or closing a workspace takes effect on the very next build."""
    if S is None or not S.ready or not valid_id(user_id):
        return False
    members = list(S.members.find({"user_id": str(user_id), "status": "active"}).limit(20))
    members = [m for m in members if m.get("role") == "owner" or (m.get("perms") or {}).get("free_build")]
    if not members:
        return False
    return S.workspaces.count_documents({"_id": {"$in": [m["ws"] for m in members]}, "status": "active", "revoked": {"$ne": True}}) > 0


def role_targets(S, user_ids):
    """For each person: should they carry the workspace role right now? Worked out from the database every time."""
    out = {}
    for uid in dict.fromkeys(str(u) for u in user_ids if valid_id(u)):
        out[uid] = is_workspace_member(S, uid)
    return out


def is_workspace_member(S, uid):
    members = list(S.members.find({"user_id": str(uid), "status": "active"}).limit(20))
    if not members:
        return False
    return S.workspaces.count_documents({"_id": {"$in": [m["ws"] for m in members]}, "status": "active", "revoked": {"$ne": True}}) > 0


def member_ids(S, ws_id):
    return [m["user_id"] for m in S.members.find({"ws": str(ws_id)})]


def set_status(S, ws_id, new_status, actor, reason=""):
    require(S)
    ws = S.workspaces.find_one({"_id": str(ws_id)})
    if ws is None:
        raise PartnerError("That workspace does not exist.", 404)
    if new_status not in ("active", "suspended", "closed"):
        raise PartnerError("Unknown status.")
    old = ws.get("status")
    allowed = {"active": {"suspended", "closed"}, "suspended": {"active", "closed"}, "closed": {"active"}, "pending": {"active", "closed"}}
    if new_status == old:
        raise PartnerError(f"This workspace is already {old}.", 409)
    if new_status not in allowed.get(old, set()):
        raise PartnerError(f"A {old} workspace cannot become {new_status}.", 409)
    S.workspaces.update_one({"_id": ws["_id"]}, {"$set": {"status": new_status, "updated_at": now(), "status_by": str(actor), "status_reason": clean(reason, 300)}})
    verb = {"suspended": "suspend", "closed": "close"}.get(new_status, "reactivate" if old == "suspended" else "reopen")
    log(S, ws["_id"], actor, verb, ws["owner_id"], reason)
    return S.workspaces.find_one({"_id": ws["_id"]})


def set_revoked(S, ws_id, revoked, actor, reason=""):
    require(S)
    ws = S.workspaces.find_one({"_id": str(ws_id)})
    if ws is None:
        raise PartnerError("That workspace does not exist.", 404)
    if bool(ws.get("revoked")) == bool(revoked):
        raise PartnerError("Workspace access is already " + ("revoked." if revoked else "in place."), 409)
    S.workspaces.update_one({"_id": ws["_id"]}, {"$set": {"revoked": bool(revoked), "updated_at": now()}})
    log(S, ws["_id"], actor, "revoke_access" if revoked else "restore_access", ws["owner_id"], reason)
    return S.workspaces.find_one({"_id": ws["_id"]})


def change_owner(S, ws_id, new_owner_id, actor):
    require(S)
    nid = str(new_owner_id or "").strip()
    if not valid_id(nid):
        raise PartnerError("Enter a valid Discord ID (a number with 17 to 20 digits).")
    ws = S.workspaces.find_one({"_id": str(ws_id)})
    if ws is None:
        raise PartnerError("That workspace does not exist.", 404)
    if ws["owner_id"] == nid:
        raise PartnerError("That person already owns this workspace.", 409)
    _refuse_if_banned(S, nid, who="That person")
    if S.workspaces.count_documents({"owner_id": nid}) >= MAX_OWNED:
        raise PartnerError(f"That person already owns {MAX_OWNED} workspaces.", 409)
    old = ws["owner_id"]
    S.workspaces.update_one({"_id": ws["_id"]}, {"$set": {"owner_id": nid, "updated_at": now()}})
    _put_member(S, ws["_id"], nid, "owner", dict(OWNER_PERMS), actor)
    S.members.update_one({"_id": f"{ws['_id']}:{old}"}, {"$set": {"role": "employee", "perms": dict(EMPLOYEE_PERMS)}})
    S.invites.update_many({"ws": ws["_id"], "user_id": nid, "status": "pending"}, {"$set": {"status": "revoked"}})
    log(S, ws["_id"], actor, "change_owner", nid, f"from {old}")
    return S.workspaces.find_one({"_id": ws["_id"]})


def remove_member(S, ws_id, user_id, actor):
    require(S)
    uid = str(user_id)
    m = S.members.find_one({"_id": f"{ws_id}:{uid}"})
    if m is None:
        raise PartnerError("That person is not in this workspace.", 404)
    if m.get("role") == "owner":
        raise PartnerError("The owner cannot be removed. Change the owner first.", 409)
    S.members.delete_one({"_id": m["_id"]})
    for p in S.projects.find({"ws": str(ws_id), "assignees": uid}):
        S.projects.update_one({"_id": p["_id"]}, {"$pull": {"assignees": uid}})
    log(S, ws_id, actor, "remove_member", uid)
    return True


def set_member_perms(S, ws_id, user_id, perms, actor):
    require(S)
    m = S.members.find_one({"_id": f"{ws_id}:{user_id}"})
    if m is None:
        raise PartnerError("That person is not in this workspace.", 404)
    if m.get("role") == "owner":
        raise PartnerError("The owner always has every permission.", 409)
    clean_perms = _sanitize_perms(perms)
    S.members.update_one({"_id": m["_id"]}, {"$set": {"perms": clean_perms}})
    log(S, ws_id, actor, "set_permissions", str(user_id), ", ".join(k for k, v in clean_perms.items() if v))
    return clean_perms


# ------------------------------------------------------------------ invitations
def _expire_invites(S):
    S.invites.update_many({"status": "pending", "expires_at": {"$lte": now()}}, {"$set": {"status": "expired"}})


def invite_member(S, ws_id, actor, target_id, perms=None):
    """Only the workspace owner reaches this (the caller checks). One pending invitation per person, enforced atomically."""
    require(S)
    tid = str(target_id or "").strip()
    if not valid_id(tid):
        raise PartnerError("Enter a valid Discord ID (a number with 17 to 20 digits).")
    ws = S.workspaces.find_one({"_id": str(ws_id)})
    if ws is None or effective_status(ws) != "active":
        raise PartnerError("This workspace is not active.", 403)
    _refuse_if_banned(S, tid, who="That person")
    if S.members.find_one({"_id": f"{ws['_id']}:{tid}", "status": "active"}):
        raise PartnerError("That person is already in this workspace.", 409)
    _expire_invites(S)
    if S.members.count_documents({"ws": ws["_id"]}) >= MAX_MEMBERS:
        raise PartnerError(f"A workspace can have up to {MAX_MEMBERS} people.", 409)
    if S.invites.count_documents({"ws": ws["_id"], "status": "pending"}) >= MAX_PENDING_INVITES:
        raise PartnerError("Too many pending invitations. Revoke some first.", 409)
    iid = uuid.uuid4().hex[:12]
    doc = {"_id": iid, "invited_by": str(actor), "perms": _sanitize_perms(perms), "created_at": now(), "expires_at": now() + INVITE_DAYS * 86400}
    res = S.invites.update_one({"ws": ws["_id"], "user_id": tid, "status": "pending"}, {"$setOnInsert": doc}, upsert=True)
    if res.upserted_id is None:
        raise PartnerError("That person already has a pending invitation.", 409)
    log(S, ws["_id"], actor, "invite", tid)
    return S.invites.find_one({"_id": iid})


def revoke_invite(S, ws_id, invite_id, actor):
    require(S)
    res = S.invites.update_one({"_id": str(invite_id), "ws": str(ws_id), "status": "pending"}, {"$set": {"status": "revoked"}})
    if res.matched_count == 0:
        raise PartnerError("That invitation is not pending any more.", 404)
    log(S, ws_id, actor, "revoke_invite", str(invite_id))
    return True


def my_invites(S, user_id):
    require(S)
    _expire_invites(S)
    invs = list(S.invites.find({"user_id": str(user_id), "status": "pending"}).sort("created_at", -1).limit(20))
    wss = {w["_id"]: w for w in S.workspaces.find({"_id": {"$in": [i["ws"] for i in invs]}})}
    return [(i, wss[i["ws"]]) for i in invs if i["ws"] in wss and effective_status(wss[i["ws"]]) == "active"]


def respond_invite(S, user_id, invite_id, accept):
    require(S)
    uid = str(user_id)
    if accept:
        _refuse_if_banned(S, uid)
    inv = S.invites.find_one({"_id": str(invite_id), "user_id": uid})
    if inv is None:
        raise PartnerError("That invitation does not exist.", 404)
    ws = S.workspaces.find_one({"_id": inv["ws"]})
    if accept and (ws is None or effective_status(ws) != "active"):
        raise PartnerError("This workspace is not accepting new people right now.", 409)
    # one atomic step: only a pending, unexpired invitation that belongs to this person can be answered
    done = S.invites.find_one_and_update({"_id": inv["_id"], "user_id": uid, "status": "pending", "expires_at": {"$gt": now()}},
                                         {"$set": {"status": "accepted" if accept else "declined", "responded_at": now()}},
                                         return_document=ReturnDocument.AFTER)
    if done is None:
        raise PartnerError("This invitation has expired or was already answered.", 409)
    if accept:
        if S.members.count_documents({"ws": inv["ws"]}) >= MAX_MEMBERS:
            raise PartnerError("This workspace is full.", 409)
        _put_member(S, inv["ws"], uid, "employee", _sanitize_perms(inv.get("perms")), inv.get("invited_by", ""))
        log(S, inv["ws"], uid, "accept_invite", uid)
    else:
        log(S, inv["ws"], uid, "decline_invite", uid)
    return ws


def leave_workspace(S, ws_id, user_id):
    require(S)
    m = S.members.find_one({"_id": f"{ws_id}:{user_id}"})
    if m is None:
        raise PartnerError("You are not in this workspace.", 404)
    if m.get("role") == "owner":
        raise PartnerError("The owner cannot leave. Ask the administrators to change the owner.", 409)
    remove_member(S, ws_id, user_id, user_id)
    return True


# ------------------------------------------------------------------ projects
def _can_see_all(member):
    return member.get("role") == "owner" or bool((member.get("perms") or {}).get("all_projects"))


def _can_manage(member):
    return member.get("role") == "owner" or bool((member.get("perms") or {}).get("manage_projects"))


def list_projects(S, ws_id, member):
    require(S)
    q = {"ws": str(ws_id)}                                      # the workspace always comes from the verified membership
    if not _can_see_all(member):
        q["assignees"] = member["user_id"]
    return list(S.projects.find(q).sort("updated_at", -1).limit(MAX_PROJECTS))


def _project_fields(S, ws_id, form, partial=False):
    out = {}
    if not partial or "name" in form:
        name = clean(form.get("name"), 80)
        if len(name) < 2:
            raise PartnerError("The project name needs at least 2 characters.")
        out["name"] = name
    if not partial or "client" in form:
        out["client"] = clean(form.get("client"), 80)
    if not partial or "description" in form:
        out["description"] = clean(form.get("description"), 1000, multiline=True)
    if not partial or "status" in form:
        st = str(form.get("status") or "planning")
        if st not in PROJECT_STATUSES:
            raise PartnerError("Pick a valid project status.")
        out["status"] = st
    if not partial or "due" in form:
        due = clean(form.get("due"), 10)
        if due and not DATE_RE.match(due):
            raise PartnerError("The due date must look like 2027-01-31.")
        out["due"] = due
    if not partial or "assignees" in form:
        raw = form.get("assignees") or []
        if not isinstance(raw, list):
            raise PartnerError("Assignees must be a list.")
        ids = list(dict.fromkeys(str(x) for x in raw))[:20]
        ok = {m["user_id"] for m in S.members.find({"ws": str(ws_id), "status": "active"})}
        if any(i not in ok for i in ids):
            raise PartnerError("You can only assign people who are in this workspace.")
        out["assignees"] = ids
    return out


def create_project(S, ws_id, member, form):
    require(S)
    if not _can_manage(member):
        raise PartnerError("You do not have permission to create projects.", 403)
    if S.projects.count_documents({"ws": str(ws_id)}) >= MAX_PROJECTS:
        raise PartnerError(f"A workspace can have up to {MAX_PROJECTS} projects. Archive or delete some.", 409)
    fields = _project_fields(S, ws_id, form if isinstance(form, dict) else {})
    t = now()
    if not _can_see_all(member) and member["user_id"] not in fields["assignees"]:
        fields["assignees"].append(member["user_id"])           # a person who can only see their own projects must be on the one they make
    doc = dict(fields, _id=uuid.uuid4().hex[:12], ws=str(ws_id), created_by=member["user_id"], created_at=t, updated_at=t)
    S.projects.insert_one(doc)
    log(S, ws_id, member["user_id"], "project_create", doc["_id"], doc["name"])
    return doc


def _visible_project(S, ws_id, member, project_id):
    q = {"_id": str(project_id), "ws": str(ws_id)}
    if not _can_see_all(member):
        q["assignees"] = member["user_id"]
    p = S.projects.find_one(q)
    if p is None:
        raise PartnerError("That project does not exist.", 404)
    return p


def update_project(S, ws_id, member, project_id, form):
    require(S)
    if not _can_manage(member):
        raise PartnerError("You do not have permission to edit projects.", 403)
    p = _visible_project(S, ws_id, member, project_id)
    fields = _project_fields(S, ws_id, form if isinstance(form, dict) else {}, partial=True)
    if not fields:
        raise PartnerError("Nothing to change.")
    fields["updated_at"] = now()
    S.projects.update_one({"_id": p["_id"], "ws": str(ws_id)}, {"$set": fields})
    log(S, ws_id, member["user_id"], "project_update", p["_id"], p.get("name", ""))
    return S.projects.find_one({"_id": p["_id"]})


def delete_project(S, ws_id, member, project_id):
    require(S)
    if not _can_manage(member):
        raise PartnerError("You do not have permission to delete projects.", 403)
    p = _visible_project(S, ws_id, member, project_id)
    S.projects.delete_one({"_id": p["_id"], "ws": str(ws_id)})
    log(S, ws_id, member["user_id"], "project_delete", p["_id"], p.get("name", ""))
    return True


# ------------------------------------------------------------------ administrator views
# ------------------------------------------------------------------ workspace builds
# Servers built from a workspace are free, logged here, and (when the owner turns it on) held until an approver says yes.
# The blueprint is kept in the database, so an approved build never depends on a Discord message still being there.
def require_approval(ws):
    return bool((ws.get("settings") or {}).get("require_approval"))


def set_require_approval(S, ws_id, value, actor):
    require(S)
    res = S.workspaces.update_one({"_id": str(ws_id)}, {"$set": {"settings.require_approval": bool(value)}})
    if res.matched_count == 0:
        raise PartnerError("That workspace does not exist.", 404)
    log(S, ws_id, actor, "set_require_approval", "", "on" if value else "off")
    return bool(value)


def require_client(ws):
    return bool((ws.get("settings") or {}).get("require_client"))


def set_require_client(S, ws_id, value, actor):
    require(S)
    res = S.workspaces.update_one({"_id": str(ws_id)}, {"$set": {"settings.require_client": bool(value)}})
    if res.matched_count == 0:
        raise PartnerError("That workspace does not exist.", 404)
    log(S, ws_id, actor, "set_require_client", "", "on" if value else "off")
    return bool(value)


def is_approver(member):
    return bool(member) and (member.get("role") == "owner" or bool((member.get("perms") or {}).get("approve_builds")))


def build_access(S, user_id, ws_id):
    """May this person build a server for this workspace right now? Returns (ok, reason, workspace, member)."""
    acc = get_access(S, user_id, str(ws_id))
    ws, m = acc["ws"], acc["member"]
    if acc["state"] == "none":
        return False, "You are not part of this workspace.", None, None
    if acc["state"] != "ok":
        return False, STATE_MESSAGES.get(effective_status(ws)) or "This workspace is not active.", ws, m
    if m.get("role") != "owner" and not (m.get("perms") or {}).get("free_build"):
        return False, "The workspace owner has not allowed you to build servers here.", ws, m
    return True, "", ws, m


def approver_ids(S, ws_id):
    require(S)
    ids = [m["user_id"] for m in S.members.find({"ws": str(ws_id), "status": "active"}) if is_approver(m)]
    return ids[:10]


def create_build(S, user_id, ws_id, data):
    """Saves a build request. Returns the document; its status says whether it waits for approval."""
    require(S)
    uid = str(user_id)
    ok, why, ws, m = build_access(S, uid, ws_id)
    if not ok:
        raise PartnerError(why, 403 if ws is not None else 404)
    target = str((data or {}).get("target_server_id", "")).strip()
    if not valid_id(target):
        raise PartnerError("Enter the Server ID (a number with 17 to 20 digits) before submitting.")
    blueprint = (data or {}).get("blueprint")
    if not isinstance(blueprint, dict) or not isinstance(blueprint.get("layout"), dict):
        raise PartnerError("There is no design to build.")
    try:
        size = len(json.dumps(blueprint))
    except (TypeError, ValueError):
        raise PartnerError("That design could not be read.")
    if size > MAX_BUILD_BYTES:
        raise PartnerError("That design is too big to send.", 413)
    client = clean((data or {}).get("client"), 80)
    if require_client(ws) and not client:
        raise PartnerError("Say which client or project this build is for.")
    approver = is_approver(m)
    needs = require_approval(ws) and not approver
    if needs:
        if S.builds.count_documents({"ws": ws["_id"], "status": "awaiting_approval"}) >= MAX_AWAITING:
            raise PartnerError("Too many builds are waiting for approval in this workspace. Ask an approver to clear some.", 429)
        if S.builds.count_documents({"ws": ws["_id"], "user_id": uid, "status": "awaiting_approval"}) >= MAX_AWAITING_USER:
            raise PartnerError(f"You already have {MAX_AWAITING_USER} builds waiting for approval. Wait for an answer or cancel one.", 429)
    doc = {"_id": uuid.uuid4().hex[:12], "ws": ws["_id"], "user_id": uid,
           "server_name": clean(data.get("server_name") or "Custom Server", 80) or "Custom Server",
           "target_server_id": target, "client": client, "prompt": clean(data.get("prompt"), 300, multiline=True), "build_mode": str(data.get("build_mode") or "rebuild"),
           "counts": {k: max(0, int(data.get(k) or 0)) for k in ("categories", "channels", "roles")},
           "status": "awaiting_approval" if needs else "queued", "needs_approval": needs,
           "auto_approved": bool(require_approval(ws) and approver), "created_at": now(), "blueprint": blueprint,
           "channel_id": "", "message_id": "", "detail": ""}
    S.builds.insert_one(doc)
    log(S, ws["_id"], uid, "build_submitted", doc["_id"], f"{doc['server_name']} in {target}" + (f" for {client}" if client else "") + (" (waiting for approval)" if needs else ""))
    return doc


def attach_delivery(S, build_id, channel_id, message_id):
    require(S)
    S.builds.update_one({"_id": str(build_id)}, {"$set": {"channel_id": str(channel_id), "message_id": str(message_id)}})


def fail_delivery(S, build_id, text):
    """The log message never reached Discord, so nothing will ever read this request."""
    require(S)
    S.builds.update_one({"_id": str(build_id), "status": {"$in": ["awaiting_approval", "queued"]}},
                        {"$set": {"status": "failed", "detail": clean(text, 200), "finished_at": now()}})


def release_payload(doc):
    """The blueprint the bot builds from, with the workspace named so the bot checks it again."""
    return dict(doc.get("blueprint") or {}, workspace_id=doc["ws"], workspace_build_id=doc["_id"])


def build_gate(S, build_id, submitting_user_id, target_server_id):
    """The bot asks this before it builds anything that names a workspace build.
    Returns (verdict, text, doc): 'run', 'hold' (waiting for approval) or 'reject'."""
    require(S)
    b = S.builds.find_one({"_id": str(build_id)})
    if b is None:
        return "reject", "This workspace build does not exist.", None
    if str(submitting_user_id) != b["user_id"] or str(target_server_id).strip() != b["target_server_id"]:
        return "reject", "This build does not match the request that was saved.", b
    if b["status"] == "awaiting_approval":
        return "hold", "Waiting for a workspace approver to approve this build.", b
    if b["status"] not in ("queued", "approved"):
        return "reject", f"This build is already {BUILD_LABELS.get(b['status'], b['status']).lower()}.", b
    ok, why, _ws, _m = build_access(S, b["user_id"], b["ws"])
    if not ok:                                                     # suspended, closed, revoked or the person lost the right while it waited
        S.builds.update_one({"_id": b["_id"], "status": b["status"]}, {"$set": {"status": "rejected", "detail": clean(why, 200), "finished_at": now()}})
        return "reject", why, b
    res = S.builds.find_one_and_update({"_id": b["_id"], "status": b["status"]}, {"$set": {"status": "building", "started_at": now()}}, return_document=ReturnDocument.AFTER)
    if res is None:
        return "reject", "This build was already started.", b
    return "run", "", res


def decide_build(S, ws_id, build_id, actor, approve, note=""):
    require(S)
    acc = get_access(S, actor, str(ws_id))
    if acc["state"] == "none":
        raise PartnerError("You are not part of this workspace.", 404)
    if acc["state"] != "ok":
        raise PartnerError(STATE_MESSAGES.get(effective_status(acc["ws"])) or "This workspace is not active.", 403)
    if not is_approver(acc["member"]):
        raise PartnerError("Only the owner and people allowed to approve builds can do that.", 403)
    status = "approved" if approve else "rejected"
    b = S.builds.find_one_and_update({"_id": str(build_id), "ws": str(ws_id), "status": "awaiting_approval"},
                                     {"$set": {"status": status, "decided_by": str(actor), "decided_at": now(), "note": clean(note, 200)}},
                                     return_document=ReturnDocument.AFTER)
    if b is None:
        if S.builds.find_one({"_id": str(build_id), "ws": str(ws_id)}) is None:
            raise PartnerError("That build does not exist.", 404)
        raise PartnerError("That build was already answered or cancelled.", 409)
    log(S, ws_id, actor, "build_approved" if approve else "build_declined", b["_id"], f"{b['server_name']} by {b['user_id']}" + (f": {clean(note, 120)}" if note else ""))
    return b


def cancel_build(S, ws_id, build_id, actor):
    """The person who asked can take back a build that is still waiting."""
    require(S)
    acc = get_access(S, actor, str(ws_id))
    if acc["state"] == "none":
        raise PartnerError("You are not part of this workspace.", 404)
    b = S.builds.find_one({"_id": str(build_id), "ws": str(ws_id)})
    if b is None:
        raise PartnerError("That build does not exist.", 404)
    if b["user_id"] != str(actor) and not (acc["state"] == "ok" and is_approver(acc["member"])):
        raise PartnerError("You can only cancel your own builds.", 403)
    res = S.builds.find_one_and_update({"_id": b["_id"], "status": "awaiting_approval"}, {"$set": {"status": "cancelled", "decided_by": str(actor), "decided_at": now(), "finished_at": now()}},
                                       return_document=ReturnDocument.AFTER)
    if res is None:
        raise PartnerError("Only a build that is still waiting can be cancelled.", 409)
    log(S, ws_id, actor, "build_cancelled", b["_id"], b["server_name"])
    return res


def build_progress(S, build_id, stage, detail=""):
    """Keeps the workspace's build log in step with what the bot reports. Never raises."""
    try:
        status = {"building": "building", "done": "done", "failed": "failed"}.get(stage)
        if S is None or not S.ready or status is None:
            return
        fields = {"status": status, "detail": clean(detail, 200)}
        if status != "building":
            fields["finished_at"] = now()
        S.builds.update_one({"_id": str(build_id), "status": {"$in": ["building", "approved", "queued"]}}, {"$set": fields})
    except Exception as e:
        print(f"[Partner Build Progress Error] {e}")


def list_builds(S, ws_id, member, limit=60):
    """Owners and approvers see every build of the workspace. Everyone else sees their own."""
    require(S)
    q = {"ws": str(ws_id)}
    if not is_approver(member):
        q["user_id"] = member["user_id"]
    return list(S.builds.find(q, {"blueprint": 0}).sort("created_at", -1).limit(limit))


def pub_build(b):
    return {"id": b["_id"], "ws": b.get("ws", ""), "user_id": b.get("user_id", ""), "server_name": b.get("server_name", ""),
            "target_server_id": b.get("target_server_id", ""), "client": b.get("client", ""), "prompt": b.get("prompt", ""), "build_mode": b.get("build_mode", ""),
            "counts": b.get("counts") or {}, "status": b.get("status", ""), "label": BUILD_LABELS.get(b.get("status", ""), b.get("status", "")),
            "needs_approval": bool(b.get("needs_approval")), "auto_approved": bool(b.get("auto_approved")), "created": iso(b.get("created_at")),
            "decided_by": b.get("decided_by", ""), "decided": iso(b.get("decided_at")), "note": b.get("note", ""), "detail": b.get("detail", ""),
            "finished": iso(b.get("finished_at"))}


def overview(S):
    require(S)
    out = {"total": S.workspaces.count_documents({}), "pending_applications": S.apps.count_documents({"status": "pending"})}
    for st in ("active", "suspended", "closed"):
        out[st] = S.workspaces.count_documents({"status": st})
    out["revoked"] = S.workspaces.count_documents({"revoked": True})
    out["banned"] = S.settings.count_documents({"kind": BAN_KIND})
    return out


def _counts(coll, key="ws"):
    try:
        return {r["_id"]: r["n"] for r in coll.aggregate([{"$group": {"_id": "$" + key, "n": {"$sum": 1}}}])}
    except Exception:
        return {}


def list_workspaces(S, limit=200):
    require(S)
    wss = list(S.workspaces.find({}).sort("created_at", -1).limit(limit))
    members, projects = _counts(S.members), _counts(S.projects)
    return [dict(w, member_count=members.get(w["_id"], 0), project_count=projects.get(w["_id"], 0)) for w in wss]


def workspace_detail(S, ws_id):
    require(S)
    ws = S.workspaces.find_one({"_id": str(ws_id)})
    if ws is None:
        raise PartnerError("That workspace does not exist.", 404)
    _expire_invites(S)
    return {"ws": ws,
            "members": list(S.members.find({"ws": ws["_id"]}).sort("added_at", 1)),
            "invites": list(S.invites.find({"ws": ws["_id"], "status": "pending"}).sort("created_at", -1)),
            "projects": list(S.projects.find({"ws": ws["_id"]}).sort("updated_at", -1).limit(MAX_PROJECTS)),
            "builds": list(S.builds.find({"ws": ws["_id"]}, {"blueprint": 0}).sort("created_at", -1).limit(40)),
            "applications": list(S.apps.find({"user_id": ws["owner_id"]}).sort("created_at", -1).limit(10)),
            "log": list(S.logs.find({"ws": ws["_id"]}).sort("at", -1).limit(40))}


def list_applications(S, status=None, limit=100):
    require(S)
    q = {"status": status} if status in ("pending", "approved", "denied") else {}
    return list(S.apps.find(q).sort("created_at", -1).limit(limit))


def recent_log(S, ws_id=None, limit=60):
    require(S)
    q = {"ws": str(ws_id)} if ws_id else {}
    return list(S.logs.find(q).sort("at", -1).limit(limit))


# ------------------------------------------------------------------ plain data for JSON
def iso(ts):
    try:
        return datetime.fromtimestamp(float(ts), timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if ts else ""
    except Exception:
        return ""


def pub_app(a):
    return {"id": a["_id"], "user_id": a.get("user_id"), "status": a.get("status"), "name": a.get("name", ""), "studio": a.get("studio", ""),
            "services": a.get("services", ""), "usage": a.get("usage", ""), "discord_username": a.get("discord_username", ""),
            "created_at": a.get("created_at", 0), "created": iso(a.get("created_at")), "reviewed_by": a.get("reviewed_by", ""),
            "reviewed": iso(a.get("reviewed_at")), "workspace_id": a.get("workspace_id", ""), "deny_reason": a.get("deny_reason", ""),
            "notify_error": a.get("notify_error", ""), "dm_failed": bool(a.get("dm_failed")), "posted": bool(a.get("message_id")),
            "thread": [{"from": m.get("from"), "title": m.get("title", ""), "text": m.get("text", ""), "at": iso(m.get("at"))} for m in a.get("thread", [])]}


def pub_ws(w, **extra):
    return dict({"id": w["_id"], "name": w.get("name", ""), "owner_id": w.get("owner_id"), "status": w.get("status"), "revoked": bool(w.get("revoked")),
                 "state": effective_status(w), "created": iso(w.get("created_at")), "status_reason": w.get("status_reason", ""),
                 "require_approval": bool((w.get("settings") or {}).get("require_approval")),
                 "require_client": bool((w.get("settings") or {}).get("require_client"))}, **extra)


def pub_member(m):
    return {"user_id": m["user_id"], "role": m.get("role", "employee"), "perms": m.get("perms") or {}, "added": iso(m.get("added_at"))}


def pub_invite(i):
    return {"id": i["_id"], "user_id": i.get("user_id"), "perms": i.get("perms") or {}, "created": iso(i.get("created_at")),
            "expires": iso(i.get("expires_at")), "invited_by": i.get("invited_by", "")}


def pub_project(p):
    return {"id": p["_id"], "name": p.get("name", ""), "client": p.get("client", ""), "description": p.get("description", ""),
            "status": p.get("status", "planning"), "due": p.get("due", ""), "assignees": p.get("assignees", []),
            "created_by": p.get("created_by", ""), "updated": iso(p.get("updated_at"))}


def pub_ban(b, name=""):
    return {"user_id": b.get("user_id", ""), "name": name, "reason": b.get("reason", ""), "by": b.get("by", ""), "at": iso(b.get("at"))}


def pub_log(e):
    return {"at": iso(e.get("at")), "ws": e.get("ws", ""), "actor": e.get("actor", ""), "action": e.get("action", ""),
            "target": e.get("target", ""), "detail": e.get("detail", "")}

import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio, time
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
import mongomock, discord
import partners as P
from cogs import features as F
from cogs import partner as C

db = mongomock.MongoClient().db
S = P.store_from(db); P.ensure_indexes(S); F.PARTNER_STORE = S
F.db_settings = db.settings; F.db_owner_jobs = db.owner_jobs
OWNER = next(iter(F.OWNER_IDS)); PLAIN = "333333333333333333"
APPLICANT, EMP, OTHER = "111111111111111111", "222222222222222222", "444444444444444444"
CHAN = 777000000000000001
FORM = {"name": "Ada", "studio": "Analytical Studio", "services": "We build community servers for studios.", "usage": "Free builds for our client servers weekly.", "discord_username": "ada"}
class Resp: status = 403; reason = "x"
def forbidden(): return discord.Forbidden(Resp(), "no")
def notfound(): r = Resp(); r.status = 404; return discord.NotFound(r, "no")
class Role:
    def __init__(s): s.id = P.WORKSPACE_ROLE_ID
class Member:
    def __init__(s, uid): s.id = uid; s.roles = []; s.fail = False
    async def add_roles(s, role, reason=None):
        if s.fail: raise forbidden()
        s.roles.append(role)
    async def remove_roles(s, role, reason=None):
        if s.fail: raise forbidden()
        s.roles.remove(role)
class Guild:
    def __init__(s): s.role = Role(); s.members = {}; s.no_role = False
    def get_role(s, rid): return None if s.no_role else s.role
    def get_member(s, uid): return s.members.get(uid)
    async def fetch_member(s, uid): raise notfound()
class Msg:
    _n = 0
    def __init__(s, embed, view): Msg._n += 1; s.id = 880000000000000000 + Msg._n; s.embed = embed; s.view = view; s.edits = 0; s.replies = []
    async def edit(s, embed=None, view=None): s.embed = embed; s.view = view; s.edits += 1
    async def reply(s, **k): s.replies.append(k)
class Chan:
    def __init__(s): s.id = CHAN; s.msgs = {}; s.fail = None
    async def send(s, embed=None, view=None, **k):
        if s.fail: raise s.fail
        m = Msg(embed, view); s.msgs[m.id] = m; return m
    async def fetch_message(s, mid):
        if mid not in s.msgs: raise notfound()
        return s.msgs[mid]
class User:
    def __init__(s): s.dm_ok = True; s.dms = []
    async def send(s, embed=None, view=None, **k):
        if not s.dm_ok: raise forbidden()
        s.dms.append((embed, view))
class Bot:
    def __init__(s):
        s.guild = Guild(); s.chan = Chan(); s.users = {}
    def get_guild(s, gid): return s.guild if gid == P.MAIN_GUILD_ID else None
    def get_channel(s, cid): return s.chan if cid == CHAN else None
    async def fetch_channel(s, cid): raise notfound()
    def get_user(s, uid): return s.users.setdefault(str(uid), User())
    async def fetch_user(s, uid): return s.get_user(uid)
bot = Bot(); bot.guild.members[int(APPLICANT)] = Member(int(APPLICANT)); bot.guild.members[int(EMP)] = Member(int(EMP))

class Interaction:
    def __init__(s, uid, bot): s.user = type("U", (), {"id": int(uid)})(); s.client = bot; s.out = []; s.modal = None; s.deferred = False; s.response = s; s.followup = s
    async def send_message(s, **k): s.out.append(k)
    async def defer(s, **k): s.deferred = True
    async def send_modal(s, m): s.modal = m
    async def send(s, **k): s.out.append(k)
    def text(s): return " ".join(str(getattr(k.get("embed"), "title", "")) + " " + str(getattr(k.get("embed"), "description", "") or "") for k in s.out)
def run(coro): return asyncio.run(coro)
def new_app(uid=APPLICANT):
    return P.submit_application(S, uid, dict(FORM, name="Ada " + uid[:3]))

# ---- 1. posting: no channel yet, then a channel, then Discord refusing
app = new_app()
res = run(C.post_application(bot, app["_id"])); assert "No application channel" in res
assert "No application channel" in S.apps.find_one({"_id": app["_id"]})["notify_error"]
P.set_channel(S, str(CHAN), OWNER)
bot.chan.fail = forbidden(); res = run(C.post_application(bot, app["_id"])); assert "cannot post" in res and not S.apps.find_one({"_id": app["_id"]}).get("message_id"); bot.chan.fail = None
assert run(C.post_application(bot, app["_id"])) == "Posted."
doc = S.apps.find_one({"_id": app["_id"]}); assert doc["message_id"] and doc["channel_id"] == str(CHAN) and doc["notify_error"] == ""
msg = bot.chan.msgs[int(doc["message_id"])]
async def children(view): return [c.custom_id for c in view.children]
ids = run(children(msg.view)); assert ids == [f"partner:allow:{app['_id']}", f"partner:deny:{app['_id']}", f"partner:ask:{app['_id']}"], ids
fields = {f.name: f.value for f in msg.embed.fields}
assert APPLICANT in fields["Applicant"] and fields["Studio or organization"] == "Analytical Studio" and "client servers" in fields["What they will use Tobi for"]
assert run(C.post_application(bot, app["_id"])) == "Already posted."          # pressing Resend twice does not post twice
assert len(bot.chan.msgs) == 1

# ---- 2. buttons: only the owner may press them
async def press(act, uid, aid):
    it = Interaction(uid, bot); await C.PartnerReviewButton(act, aid).callback(it); return it
it = run(press("allow", PLAIN, app["_id"])); assert "Not allowed" in it.text() and S.apps.find_one({"_id": app["_id"]})["status"] == "pending"
it = run(press("ask", PLAIN, app["_id"])); assert it.modal is None and "Not allowed" in it.text()
# ---- 3. two administrators press Allow at once: exactly one decision is made
async def both():
    a, b = Interaction(OWNER, bot), Interaction(next(iter(C.F.COMMAND_ADMINS - {OWNER}), OWNER), bot)
    await asyncio.gather(C.PartnerReviewButton("allow", app["_id"]).callback(a), C.PartnerReviewButton("allow", app["_id"]).callback(b)); return a, b
a, b = run(both())
texts = [a.text(), b.text()]
assert sum("Application approved" in t for t in texts) == 1 and sum("Not processed" in t for t in texts) == 1, texts
good = a if "Application approved" in a.text() else b
assert "role added" in good.text() and "notified by DM" in good.text(), good.text()
done = S.apps.find_one({"_id": app["_id"]}); ws = S.workspaces.find_one({"owner_id": APPLICANT})
assert done["status"] == "approved" and ws["status"] == "active" and S.workspaces.count_documents({"owner_id": APPLICANT}) == 1
assert bot.guild.role in bot.guild.members[int(APPLICANT)].roles
embed, view = bot.users[APPLICANT].dms[-1]; assert "ready" in embed.title.lower() and "Workspace" in embed.description
assert msg.edits >= 1 and run(children(msg.view)) == [] and "Approved" in msg.embed.description, "the message shows the decision and loses its buttons"
it = run(press("deny", OWNER, app["_id"])); assert "already approved" in it.text()          # a second press after the decision says so

# ---- 4. approval when things go wrong: role refused, not in the server, DMs closed
for label, setup, expect in (("refused", lambda: setattr(bot.guild.members[int(EMP)], "fail", True), "Discord refused"),
                             ("absent", lambda: bot.guild.members.pop(int(EMP)), "not in the main server"),
                             ("dm closed", lambda: setattr(bot.get_user(EMP), "dm_ok", False), "Could not DM")):
    app2 = new_app(EMP) if label == "refused" else S.apps.find_one({"user_id": EMP})
    if label != "refused":
        S.workspaces.delete_many({"owner_id": EMP}); S.members.delete_many({"user_id": EMP}); S.apps.update_one({"_id": app2["_id"]}, {"$set": {"status": "pending", "claim_until": 0.0, "claimed_by": ""}})
        S.apps.update_one({"_id": app2["_id"]}, {"$unset": {"message_id": ""}})
    setup()
    if label == "dm closed": bot.guild.members[int(EMP)] = Member(int(EMP))
    run(C.post_application(bot, app2["_id"], force=True))
    it = run(press("allow", OWNER, app2["_id"])); assert expect in it.text(), (label, it.text())
    assert S.apps.find_one({"_id": app2["_id"]})["status"] == "approved", "a Discord problem never undoes the decision"
assert S.apps.find_one({"user_id": EMP})["dm_failed"] is True
assert any(e["action"] == "role_sync_failed" for e in P.recent_log(S, limit=100))

# ---- 5. deny, with the applicant told
app3 = new_app(OTHER); run(C.post_application(bot, app3["_id"]))
it = run(press("deny", OWNER, app3["_id"])); assert "Application denied" in it.text()
embed, _ = bot.users[OTHER].dms[-1]; assert "not approved" in embed.description and S.apps.find_one({"_id": app3["_id"]})["status"] == "denied"
assert not P.is_partner_free(S, OTHER) and S.workspaces.count_documents({"owner_id": OTHER}) == 0

# ---- 6. Ask: modal, DM with an Answer button, the answer comes back
PEND = "555555555555555555"; app4 = new_app(PEND); run(C.post_application(bot, app4["_id"]))
it = run(press("ask", OWNER, app4["_id"])); assert isinstance(it.modal, C.AskModal)
async def ask(app_id, uid=OWNER):
    m = C.AskModal(app_id); m.qtitle._value = "Quick question"; m.qtext._value = "Which servers have you built before?"
    it = Interaction(uid, bot); await m.on_submit(it); return it
it = asyncio.run(ask(app4["_id"])); assert "Question saved" in it.text() and "sent to the applicant" in it.text(), it.text()
q_embed, q_view = bot.users[PEND].dms[-1]; assert q_embed.title == "Quick question" and "Which servers" in q_embed.description
assert any(getattr(c, "custom_id", "") == f"partner:reply:{app4['_id']}" for c in q_view.children)
th = S.apps.find_one({"_id": app4["_id"]})["thread"]; assert th[0]["from"] == "admin" and th[0]["title"] == "Quick question"
m4 = bot.chan.msgs[int(S.apps.find_one({"_id": app4["_id"]})["message_id"])]; assert "Conversation" in [f.name for f in m4.embed.fields]
async def answer(uid, text):
    btn = C.PartnerReplyButton(app4["_id"]); it = Interaction(uid, bot); await btn.callback(it)
    if it.modal is None: return it
    it.modal.answer._value = text; it2 = Interaction(uid, bot); await it.modal.on_submit(it2); return it2
it = run(answer(OTHER, "hi")); assert "Not yours" in it.text()                                    # somebody else's question
it = run(answer(PEND, "Three servers for esports teams.")); assert "Answer sent" in it.text()
th = S.apps.find_one({"_id": app4["_id"]})["thread"]; assert [m["from"] for m in th] == ["admin", "applicant"] and th[1]["text"].startswith("Three servers")
assert m4.replies and "answered" in m4.replies[-1]["embed"].title, "reviewers see the answer under the application"
bot.get_user(PEND).dm_ok = False
it = asyncio.run(ask(app4["_id"])); assert "Could not DM" in it.text() and "Workspace page" in it.text(), it.text()
assert S.apps.find_one({"_id": app4["_id"]})["dm_failed"] is True and len(S.apps.find_one({"_id": app4["_id"]})["thread"]) == 3
it = asyncio.run(ask(app4["_id"], PLAIN)); assert "Not allowed" in it.text() and len(S.apps.find_one({"_id": app4["_id"]})["thread"]) == 3
P.deny_application(S, app4["_id"], OWNER); it = run(answer(PEND, "late")); assert "Closed" in it.text()

# ---- 7. website jobs: decisions, roles that follow the workspace state, invitation DMs, no database
WS = S.workspaces.find_one({"owner_id": APPLICANT})["_id"]
am = bot.guild.members[int(APPLICANT)]; assert bot.guild.role in am.roles
P.set_status(S, WS, "suspended", OWNER)
r = run(C.run_partner_job(bot, {"type": "partner_roles", "by": OWNER, "params": {"ws_id": WS}})); assert "role removed" in r and bot.guild.role not in am.roles, r
P.set_status(S, WS, "active", OWNER)
r = run(C.run_partner_job(bot, {"type": "partner_roles", "by": OWNER, "params": {"ws_id": WS}})); assert "role added" in r and bot.guild.role in am.roles, r
r = run(C.run_partner_job(bot, {"type": "partner_roles", "by": OWNER, "params": {"user_ids": [APPLICANT]}})); assert "already correct" in r
bot.guild.no_role = True; assert "role was not found" in run(C.run_partner_job(bot, {"type": "partner_roles", "by": OWNER, "params": {"ws_id": WS}})); bot.guild.no_role = False
inv = P.invite_member(S, WS, APPLICANT, PLAIN); bot.get_user(PLAIN)
r = run(C.run_partner_job(bot, {"type": "partner_invite_dm", "by": APPLICANT, "params": {"invite_id": inv["_id"]}})); assert "sent by DM" in r and "invited" in bot.users[PLAIN].dms[-1][0].title.lower()
bot.get_user(PLAIN).dm_ok = False; assert "Could not DM" in run(C.run_partner_job(bot, {"type": "partner_invite_dm", "by": APPLICANT, "params": {"invite_id": inv["_id"]}}))
P.revoke_invite(S, WS, inv["_id"], APPLICANT); assert "no longer pending" in run(C.run_partner_job(bot, {"type": "partner_invite_dm", "by": APPLICANT, "params": {"invite_id": inv["_id"]}}))
app5 = new_app("666666666666666666"); r = run(C.run_partner_job(bot, {"type": "partner_notify", "by": "666666666666666666", "params": {"app_id": app5["_id"]}})); assert r == "Posted."
P.approve_application(S, app5["_id"], OWNER); r = run(C.run_partner_job(bot, {"type": "partner_decision", "by": OWNER, "params": {"app_id": app5["_id"]}})); assert "notified by DM" in r, r
try: run(C.run_partner_job(bot, {"type": "partner_bogus", "by": OWNER, "params": {}})); raise SystemExit("unknown job accepted")
except ValueError: pass
# ---- 8. the bot's own job runner hands partner_ jobs over without asking for an owner (they only name records)
r = run(F.run_owner_job(bot, {"type": "partner_notify", "by": "666666666666666666", "params": {"app_id": app5["_id"]}})); assert r == "Already posted.", r
# ---- 9. pricing: being in a workspace no longer makes personal builds free. Only a build made from the Workspace tab is (see partner_build_bot_test)
assert not hasattr(F, "partner_free"), "membership alone must not skip payment"
assert P.is_partner_free(S, APPLICANT) is True and P.is_partner_free(S, PLAIN) is False      # still true for the Owner Panel's own view
src = open("cogs/features.py", encoding="utf-8").read()
assert "partner = is_standard and not exempt and not is_free_mode() and ws_build is not None" in src
assert "if is_standard and not is_free_mode() and not exempt and not partner:" in src, "regular users keep the existing payment flow"
print("PARTNER COG TESTS PASSED")

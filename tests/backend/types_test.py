import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio, types
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
import discord
from cogs import features as F

_ids = iter(range(900000000000000000, 999999999999999999))
class Perms:
    def __init__(s, **kw): s.__dict__.update(dict(administrator=False, manage_channels=False, manage_roles=False, view_channel=True, send_messages=True, embed_links=True, attach_files=True), **kw)
class Role:
    def __init__(s, name, default=False, managed=False): s.id=next(_ids); s.name=name; s._d=default; s.managed=managed; s.mention=f"<@&{s.id}>"; s.position=1; s.color=discord.Color.default()
    def is_default(s): return s._d
class Member:
    def __init__(s, name, roles=(), **perm): s.id=next(_ids); s.name=name; s.roles=list(roles); s.guild_permissions=Perms(**perm); s.mention=f"<@{s.id}>"; s.bot=False
    def __str__(s): return s.name
class Msg:
    def __init__(s): s.id=next(_ids); s.embeds=[discord.Embed(title="t")]; s.edited=None
    async def edit(s, **kw): s.edited=kw
class Cat(discord.CategoryChannel):
    def __init__(s, name): s.id=next(_ids); s.name=name
class Chan(discord.TextChannel):
    def __init__(s, name, cat=None): s.id=next(_ids); s.name=name; s._cat=cat; s.sent=[]; s._guild=None; s.last_message_id=None
    @property
    def category_id(s): return s._cat.id if s._cat else None
    @property
    def guild(s): return s._guild
    def permissions_for(s, who): return Perms()
    async def send(s, **kw): m=Msg(); s.sent.append(kw); return m
    async def fetch_message(s, i): return Msg()
class Guild:
    def __init__(s, name="Test Server"):
        s.id=next(_ids); s.name=name; s.owner_id=1; s.default_role=Role("@everyone", default=True); s.members={}; s.roles_=[s.default_role]; s.chans={}; s.created=[]
        s.me=Member("bot", manage_channels=True, manage_roles=True); s.icon=None
    def get_channel(s,i): return s.chans.get(i)
    def get_role(s,i): return next((r for r in s.roles_ if r.id==i), None)
    def get_member(s,i): return s.members.get(i)
    async def fetch_member(s,i): raise discord.NotFound(types.SimpleNamespace(status=404, reason="x"), "no")
    @property
    def roles(s): return s.roles_
    @property
    def categories(s): return [c for c in s.chans.values() if isinstance(c, Cat)]
    @property
    def text_channels(s): return [c for c in s.chans.values() if isinstance(c, Chan)]
    async def create_role(s, name, reason=None): r=Role(name); s.roles_.append(r); s.created.append(("role", name)); return r
    async def create_category(s, name, overwrites=None, reason=None): c=Cat(name); s.chans[c.id]=c; s.created.append(("category", name)); return c
    async def create_text_channel(s, name, category=None, overwrites=None, topic=None, reason=None):
        c=Chan(name, category); c._guild=s; s.chans[c.id]=c; s.created.append(("channel", name, category.name if category else None)); return c


from cogs import commands as C
cog_cls = [v for v in vars(C).values() if isinstance(v, type) and hasattr(v, "tickettype_add")][0]
cog = cog_cls.__new__(cog_cls)

class Resp:
    def __init__(s): s.sent=[]; s.modal=None; s.deferred=False
    async def send_message(s, **k): s.sent.append(k)
    async def defer(s, **k): s.deferred=True
    async def send_modal(s, m): s.modal=m
class FU:
    def __init__(s): s.sent=[]
    async def send(s, **k): s.sent.append(k)
def inter(g, user, values=None, message=None):
    i = types.SimpleNamespace(guild=g, user=user, response=Resp(), followup=FU(), data={"values": values or []}, message=message, namespace=types.SimpleNamespace())
    return i
def last_title(i):
    m = (i.followup.sent or i.response.sent)[-1]; return m["embed"].title
def last_desc(i):
    m = (i.followup.sent or i.response.sent)[-1]; return m["embed"].description or ""

async def main():
    g = Guild(); staff = Role("Staff"); billing = Role("Billing"); g.roles_ += [staff, billing]
    cat = Cat("Tickets"); bcat = Cat("Billing tickets"); g.chans[cat.id] = cat; g.chans[bcat.id] = bcat
    lc = Chan("panel-channel"); lc._guild = g; g.chans[lc.id] = lc
    cfg = F.get_guild_config(g.id); cfg["tickets"] = {"category_id": cat.id, "staff_role_id": staff.id, "log_channel_id": 1, "limit": 5}
    admin = Member("admin", administrator=True); user = Member("alice")

    # ---- question format
    qs, err = F.parse_questions("Order id? | *Describe the problem | ?Anything else"); assert not err
    assert qs == [{"q": "Order id?", "long": False, "req": True}, {"q": "Describe the problem", "long": True, "req": True}, {"q": "Anything else", "long": False, "req": False}], qs
    assert F.parse_questions("?*Both")[0] == [{"q": "Both", "long": True, "req": False}]
    assert F.parse_questions("")[0] == [] and F.parse_questions(" | | ")[0] == []
    assert "45 characters" in F.parse_questions("x" * 46)[1] and "at most 5" in F.parse_questions("|".join("q%d" % i for i in range(6)))[1]
    print("parse OK")

    # ---- a panel is a single button until it gets types
    pid = F.new_panel_id(); panel = {"title": "Help", "channel_id": lc.id, "button_label": "Open a ticket"}
    msg = await F.post_panel(lc, pid, panel); panel["message_id"] = msg.id
    async def _fm(i): return msg
    lc.fetch_message = _fm
    cfg["tickets"]["panels"] = {pid: panel}
    items = lc.sent[-1]["view"].children; assert len(items) == 1 and isinstance(items[0], F.TicketPanelButton)
    assert "button below" in F.build_panel_embed(panel).description

    # ---- /tickettype add (admin command; the access level itself is tested elsewhere)
    i = inter(g, admin); await cog.tickettype_add.callback(cog, i, "nope", "Billing"); assert last_title(i) == "No Such Panel"
    i = inter(g, admin); await cog.tickettype_add.callback(cog, i, pid, "x" * 41); assert last_title(i) == "Topic Name"
    i = inter(g, admin); await cog.tickettype_add.callback(cog, i, pid, "Billing", questions="y" * 50); assert last_title(i) == "Check The Questions"
    i = inter(g, admin); await cog.tickettype_add.callback(cog, i, pid, "Billing", "💳", "Payments and refunds", bcat, billing, "Order id? | *What happened?")
    assert last_title(i) == "Topic Added" and "updated" in last_desc(i), last_desc(i)
    i = inter(g, admin); await cog.tickettype_add.callback(cog, i, pid, "billing"); assert last_title(i) == "Already Exists"
    i = inter(g, admin); await cog.tickettype_add.callback(cog, i, pid, "General help"); assert last_title(i) == "Topic Added"
    ptypes = F.ticket_cfg(g.id)["panels"][pid]["types"]; assert [t["label"] for t in ptypes] == ["Billing", "General help"]
    bill, gen = ptypes
    assert bill["category_id"] == bcat.id and bill["staff_role_id"] == billing.id and bill["emoji"] == "💳" and len(bill["questions"]) == 2
    # the posted message was edited: now a dropdown with both topics
    sel = msg.edited["view"].children[0]; assert isinstance(sel, F.TicketTypeSelect)
    assert [o.label for o in sel.item.options] == ["Billing", "General help"] and sel.item.options[0].description == "Payments and refunds" and str(sel.item.options[0].emoji) == "💳"
    assert "Pick a topic" in msg.edited["embed"].description
    # panel limit
    for n in range(8): i = inter(g, admin); await cog.tickettype_add.callback(cog, i, pid, f"Topic {n}")
    i = inter(g, admin); await cog.tickettype_add.callback(cog, i, pid, "One too many"); assert last_title(i) == "Too Many Topics"
    for t in list(F.ticket_cfg(g.id)["panels"][pid]["types"])[2:]:
        i = inter(g, admin); await cog.tickettype_remove.callback(cog, i, pid, t["id"]); assert last_title(i) == "Topic Removed"
    print("add OK")

    # ---- picking a topic opens that topic's form
    cog_sel = F.TicketTypeSelect(pid, F.ticket_cfg(g.id)["panels"][pid]); cog_sel.item.options  # builds
    m = Msg()
    i = inter(g, user, values=[bill["id"]], message=m); await cog_sel.callback(i)
    form = i.response.modal; assert isinstance(form, F.TicketTypeModal) and form.title == "Billing"
    assert [b.label for _, b in form.boxes] == ["Order id?", "What happened?"] and [b.style for _, b in form.boxes] == [discord.TextStyle.short, discord.TextStyle.paragraph]
    assert [b.max_length for _, b in form.boxes] == [F.TICKET_ANSWER_SHORT, F.TICKET_ANSWER_LONG] and all(b.required for _, b in form.boxes)
    assert m.edited and isinstance(m.edited["view"].children[0], F.TicketTypeSelect)          # dropdown reset so the topic can be picked again
    i = inter(g, user, values=["zzzz"], message=Msg()); await cog_sel.callback(i); assert i.response.sent[-1]["embed"].title == "Topic Removed" and i.response.modal is None
    i = inter(g, user, values=[], message=Msg()); await cog_sel.callback(i); assert i.response.sent[-1]["embed"].title == "Topic Removed"

    # ---- submitting the form: own category, own staff role, channel name, answers in the opening message
    for (q, box), text in zip(form.boxes, ["A-1234", "Charged twice\nthis month"]): box._value = text
    i = inter(g, user); await form.on_submit(i)
    assert i.followup.sent[-1]["embed"].title == "Ticket Opened", i.followup.sent[-1]["embed"].description
    ch = g.created[-1]; assert ch[0] == "channel" and ch[1].startswith("billing-0001-alice") and ch[2] == "Billing tickets", ch
    chan = [c for c in g.text_channels if c.name.startswith("billing-")][0]
    emb = chan.sent[0]["embed"]; fields = {f.name: (f.value, f.inline) for f in emb.fields}
    assert fields["Type"][0] == "`Billing`" and emb.title == "Ticket #0001 | Billing" and fields["Subject"][0] == "`Billing`"
    assert fields["Order id?"] == ("A-1234", True) and fields["What happened?"] == ("Charged twice\nthis month", False)
    assert billing.mention in chan.sent[0]["content"] and staff.mention not in chan.sent[0]["content"], chan.sent[0]["content"]
    t = F.get_ticket_by_channel(chan.id); assert t["type_id"] == bill["id"] and t["type_label"] == "Billing" and t["kind"] == "support" and t["panel_id"] == pid
    # empty optional answers are left out
    qs2 = F.find_panel_type(F.ticket_cfg(g.id)["panels"][pid], bill["id"])
    qs2["questions"].append({"q": "Anything else", "long": False, "req": False})
    form = F.TicketTypeModal(pid, qs2); assert [b.required for _, b in form.boxes] == [True, True, False]
    for (q, box), text in zip(form.boxes, ["B-9", "Refund please", ""]): box._value = text
    i = inter(g, Member("bob")); await form.on_submit(i); chan2 = [c for c in g.text_channels if c.name.startswith("billing-0002")][0]
    assert "Anything else" not in {f.name for f in chan2.sent[0]["embed"].fields}

    # ---- a topic without questions asks for subject and details, and falls back to the panel category and staff role
    gen = F.find_panel_type(F.ticket_cfg(g.id)["panels"][pid], gen["id"])
    form = F.TicketTypeModal(pid, gen); assert [b.label for _, b in form.boxes] == ["Subject", "Details"] and form.boxes[0][1].required and not form.boxes[1][1].required
    form.boxes[0][1]._value = "Cannot log in"; form.boxes[1][1]._value = "Error 42"
    i = inter(g, Member("carol")); await form.on_submit(i)
    chan3 = [c for c in g.text_channels if c.name.startswith("general-help-0003")][0]
    e3 = {f.name: f.value for f in chan3.sent[0]["embed"].fields}; assert e3["Subject"] == "`Cannot log in`" and e3["Details"] == "Error 42" and e3["Type"] == "`General help`"
    assert g.created[-1][2] == "Tickets" and staff.mention in chan3.sent[0]["content"]

    # ---- the form of a topic that was removed in the meantime
    form = F.TicketTypeModal(pid, bill)
    for (q, box) in form.boxes: box._value = "x"
    cog_remove = F.ticket_cfg(g.id)["panels"][pid]["types"]; keep = list(cog_remove); cog_remove.clear()
    i = inter(g, user); await form.on_submit(i); assert i.followup.sent[-1]["embed"].title == "Topic Removed"
    cog_remove.extend(keep)

    # ---- edit, list, and removing the last topic puts the single button back
    i = inter(g, admin); await cog.tickettype_edit.callback(cog, i, pid, gen["id"], label="Support", description="Anything else", questions="*Tell us more"); assert last_title(i) == "Topic Updated"
    g_ = F.find_panel_type(F.ticket_cfg(g.id)["panels"][pid], gen["id"]); assert g_["label"] == "Support" and g_["questions"] == [{"q": "Tell us more", "long": True, "req": True}]
    i = inter(g, admin); await cog.tickettype_edit.callback(cog, i, pid, gen["id"], label="Billing"); assert last_title(i) == "Already Exists"
    i = inter(g, admin); await cog.tickettype_edit.callback(cog, i, pid, "none-such", label="X"); assert last_title(i) == "No Such Topic"
    i = inter(g, admin); await cog.tickettype_edit.callback(cog, i, pid, gen["id"], questions="none"); assert F.find_panel_type(F.ticket_cfg(g.id)["panels"][pid], gen["id"])["questions"] == []
    i = inter(g, admin); await cog.tickettype_list.callback(cog, i, None); assert "Billing" in last_desc(i) and "Support" in last_desc(i) and "Order id?" in last_desc(i)
    for t in list(F.ticket_cfg(g.id)["panels"][pid]["types"]):
        i = inter(g, admin); await cog.tickettype_remove.callback(cog, i, pid, t["id"])
    assert "types" not in F.ticket_cfg(g.id)["panels"][pid] and isinstance(msg.edited["view"].children[0], F.TicketPanelButton)
    assert "last" not in last_desc(i) and "single button" in last_desc(i)
    i = inter(g, admin); await cog.tickettype_list.callback(cog, i, None); assert "it is one button" in last_desc(i)
    # a deleted panel message must not break editing topics
    lc.fetch_message = None
    print("topics OK")

    # ---- reopening keeps the topic
    F.ticket_cfg(g.id)["panels"][pid]["types"] = [bill]
    old = F.get_ticket_by_channel(chan.id); old["status"] = "closed"
    alice = [m for m in [user]][0]; g.members[user.id] = user
    reopened, note = await F.reopen_ticket(g, old, admin); assert reopened is not None, note
    assert reopened.name.startswith("billing-0001-alice") and g.created[-1][2] == "Billing tickets"
    assert {f.name: f.value for f in reopened.sent[0]["embed"].fields}["Type"] == "`Billing`"
    print("reopen OK")
    print("ALL TICKET TYPE TESTS PASSED")

asyncio.run(main())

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

async def main():
    # ---- staff / roles
    g = Guild(); staff = Role("Staff"); extra = Role("Helpers"); g.roles_ += [staff, extra]
    cat = Cat("Tickets"); g.chans[cat.id] = cat
    cfg = F.get_guild_config(g.id); cfg["tickets"] = {"category_id": cat.id, "staff_role_id": staff.id, "log_channel_id": 1}
    helper = Member("helper", roles=[extra]); plain = Member("plain")
    assert not F.is_ticket_staff(helper, F.ticket_cfg(g.id))
    cfg["tickets"]["support_roles"] = [extra.id]
    assert F.is_ticket_staff(helper, F.ticket_cfg(g.id)) and not F.is_ticket_staff(plain, F.ticket_cfg(g.id))
    assert not F.is_ticket_admin(helper, F.ticket_cfg(g.id))
    print("staff roles OK")

    # ---- create_ticket: limit, blacklist
    async def create_ch(name, category=None, overwrites=None, topic=None, reason=None):
        c = Chan(name, category); c._guild = g; g.chans[c.id] = c; return c
    g.create_text_channel = create_ch
    g.members.update({helper.id: helper, plain.id: plain})
    plain.mention = "<@p>"
    class U(Member): pass
    ch1, note = await F.create_ticket(g, plain, "support", "help")
    assert ch1 is not None and note == "", note
    again, note = await F.create_ticket(g, plain, "support", "help2")
    assert note == "exists" and again.id == ch1.id
    F.get_guild_config(g.id)["tickets"]["limit"] = 2
    ch2, note = await F.create_ticket(g, plain, "support", "second")
    assert ch2 is not None and ch2.id != ch1.id, note
    third, note = await F.create_ticket(g, plain, "support", "third")
    assert third is None and "limit" in note, note
    purchase, note = await F.create_ticket(g, plain, "purchase", "buy")   # purchases are not limited
    assert purchase is not None
    F.get_guild_config(g.id)["tickets"]["blacklist"] = [plain.id]
    blocked, note = await F.create_ticket(g, plain, "support", "x")
    assert blocked is None and "not allowed" in note
    F.get_guild_config(g.id)["tickets"]["blacklist"] = []
    print("limit / blacklist OK; ticket numbers:", [F.get_ticket_by_channel(c.id)["ticket_id"] for c in (ch1, ch2)])

    # ---- claiming
    helper2 = Member("helper2", roles=[extra]); admin = Member("admin", administrator=True)
    ok, t = await F.do_claim(ch1, plain);   assert not ok and "staff" in t.lower()
    ok, t = await F.do_claim(ch1, helper);  assert ok, t
    ok, t = await F.do_claim(ch1, helper2); assert not ok and "already claimed" in t
    ok, t = await F.do_claim(ch1, helper);  assert not ok and "already" in t
    ok, t = await F.do_unclaim(ch1, helper2); assert not ok
    ok, t = await F.do_transfer(ch1, helper2, helper); assert not ok          # not the claimer, not admin
    ok, t = await F.do_transfer(ch1, admin, helper2); assert ok, t           # admin can transfer
    assert F.get_ticket_by_channel(ch1.id)["claimed_by"] == helper2.id
    ok, t = await F.do_transfer(ch1, helper2, plain); assert not ok          # target must be staff
    ok, t = await F.do_unclaim(ch1, helper2); assert ok
    F.get_guild_config(g.id)["tickets"]["claim"] = False
    ok, t = await F.do_claim(ch1, helper); assert not ok and "off" in t.lower()
    print("claim / unclaim / transfer OK")

    # ---- dashboard authorization + apply
    class Bot:
        def __init__(s, guilds): s.g = {x.id: x for x in guilds}
        def get_guild(s, i): return s.g.get(i)
    bot = Bot([g])
    g.members[admin.id] = admin
    for who, expect in ((plain, False), (admin, True)):
        try:
            await F._dash_guild(bot, {"guild_id": str(g.id)}, str(who.id)); got = True
        except ValueError as e: got = False
        assert got == expect, who.name
    g.owner_id = plain.id                                                    # the server owner is allowed too
    await F._dash_guild(bot, {"guild_id": str(g.id)}, str(plain.id))
    try: await F._dash_guild(bot, {"guild_id": "123456789012345678"}, str(admin.id)); assert False
    except ValueError as e: assert "not in that server" in str(e)
    # a normal user can only queue the two dashboard jobs
    try: await F.run_owner_job(bot, {"type": "panel", "params": {}, "by": str(admin.id)}); assert False
    except ValueError as e: assert "owner" in str(e)
    print("dashboard authorization OK")

    g2 = Guild("Fresh Server"); a2 = Member("a2", administrator=True); g2.members[a2.id] = a2
    bot.g[g2.id] = g2
    res = await F._dash_apply(bot, {"guild_id": str(g2.id), "by": "x",
        "category": {"mode": "new", "name": "Support Tickets"}, "staff_role": {"mode": "new", "name": "Ticket Crew"},
        "log_channel": {"mode": "new", "name": "Ticket Logs!!", "parent": {"mode": "new", "name": "Staff Only"}},
        "settings": {"welcome": "Hi {user}", "limit": 3, "claim": True, "autoclose_hours": 48, "user_close": False},
        "panel": {"post": True, "title": "Help", "channel": {"mode": "new", "name": "open-ticket", "parent": {"mode": "none"}}, "button_label": "Open"}}, str(a2.id))
    c2 = F.ticket_cfg(g2.id)
    print("created:", g2.created); print("result:", res)
    assert [x[0] for x in g2.created] == ["role", "category", "category", "channel", "channel"]
    assert c2["limit"] == 3 and c2["autoclose_hours"] == 48 and c2["user_close"] is False and c2["welcome"] == "Hi {user}"
    assert len(c2["panels"]) == 1 and next(iter(c2["panels"].values()))["message_id"]
    assert any(x == ("channel", "ticket-logs", "Staff Only") for x in g2.created), g2.created   # name was cleaned, placed in the new category
    # existing picks, and bad picks stop before anything is created
    g3 = Guild("Existing"); g3.me.guild_permissions = Perms(); a3 = Member("a3", administrator=True); g3.members[a3.id] = a3; bot.g[g3.id] = g3
    cat3 = Cat("Old"); g3.chans[cat3.id] = cat3; log3 = Chan("logs", cat3); log3._guild = g3; g3.chans[log3.id] = log3; r3 = Role("Mods"); g3.roles_.append(r3)
    res = await F._dash_apply(bot, {"guild_id": str(g3.id), "category": {"mode": "existing", "id": str(cat3.id)}, "staff_role": {"mode": "existing", "id": str(r3.id)},
        "log_channel": {"mode": "existing", "id": str(log3.id)}, "settings": {"limit": 99}, "panel": {"post": False}}, str(a3.id))
    assert F.ticket_cfg(g3.id)["category_id"] == cat3.id and F.ticket_cfg(g3.id)["limit"] == 10 and not g3.created, (res, g3.created)
    for bad, msg in (({"category": {"mode": "existing", "id": "111111111111111111"}, "staff_role": {"mode": "existing", "id": str(r3.id)}, "log_channel": {"mode": "existing", "id": str(log3.id)}}, "category"),
                     ({"category": {"mode": "existing", "id": str(cat3.id)}, "staff_role": {"mode": "existing", "id": str(g3.default_role.id)}, "log_channel": {"mode": "existing", "id": str(log3.id)}}, "staff role"),
                     ({"category": {"mode": "existing", "id": str(cat3.id)}, "staff_role": {"mode": "new", "name": "X"}, "log_channel": {"mode": "existing", "id": str(log3.id)}}, "Manage Roles")):
        try: await F._dash_apply(bot, {"guild_id": str(g3.id), **bad}, str(a3.id)); assert False, msg
        except ValueError as e: assert msg.lower() in str(e).lower(), (msg, str(e))
    assert not g3.created
    print("dashboard apply OK:", res[:90])

    # ---- reopen
    t = F.get_ticket_by_channel(ch2.id); t["status"] = "closed"; F.save_ticket(t)
    F.get_guild_config(g.id)["tickets"]["limit"] = 1
    assert F.get_closed_ticket_by_number(g.id, t["ticket_id"]) is not None
    newch, note = await F.reopen_ticket(g, t, admin)
    assert newch is not None and F.get_ticket_by_channel(newch.id)["ticket_id"] == t["ticket_id"], note
    assert F.get_closed_ticket_by_number(g.id, t["ticket_id"]) is None
    print("reopen OK")
asyncio.run(main())
print("ALL LOGIC TESTS PASSED")

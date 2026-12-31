import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio, types
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
import discord, mongomock
from cogs import features as F
F.db_settings = mongomock.MongoClient().db["settings"]

_ids = iter(range(800000000000000000, 899999999999999999))
class Role:
    def __init__(s, name, pos=1, default=False, managed=False, **perm):
        s.id=next(_ids); s.name=name; s.position=pos; s._d=default; s.managed=managed; s.permissions=discord.Permissions(**perm); s.mention=f"<@&{s.id}>"; s.color=discord.Color.default()
    def is_default(s): return s._d
class Perms:
    def __init__(s, **k): s.__dict__.update(dict(manage_channels=True, manage_roles=True, view_channel=True, send_messages=True, embed_links=True), **k)
class Member:
    def __init__(s, name, bot=False): s.id=next(_ids); s.name=name; s.bot=bot; s.roles=[]; s.mention=f"<@{s.id}>"; s.guild_permissions=Perms(administrator=True); s.sent=[]
    async def add_roles(s, *r, reason=None): s.roles += [x for x in r if x not in s.roles]
    async def remove_roles(s, *r, reason=None): s.roles = [x for x in s.roles if x not in r]
    async def send(s, text): s.sent.append(text)
class Msg:
    def __init__(s): s.id=next(_ids)
    async def delete(s): s.deleted=True
class Cat(discord.CategoryChannel):
    def __init__(s, name): s.id=next(_ids); s.name=name
class Chan(discord.TextChannel):
    def __init__(s, name): s.id=next(_ids); s.name=name; s.sent=[]; s.last_view=None; s.category_id=None
    def permissions_for(s, who): return Perms()
    async def send(s, **kw): s.sent.append(kw); s.last_view = kw.get("view"); return Msg()
    async def fetch_message(s, i): return Msg()
class Guild:
    def __init__(s, name="G"):
        s.id=next(_ids); s.name=name; s.owner_id=1; s.default_role=Role("@everyone", 0, default=True); s.top=Role("Bot", 50, managed=True); s.roles_=[s.default_role, s.top]
        s.chans={}; s.created=[]; s.members={}; s.member_count=10; s.icon=None
        s.me=Me(s.top)
    def get_role(s,i): return next((r for r in s.roles_ if r.id==i), None)
    def get_channel(s,i): return s.chans.get(i)
    def get_member(s,i): return s.members.get(i)
    async def fetch_member(s,i): raise discord.NotFound(types.SimpleNamespace(status=404, reason="x"), "no")
    @property
    def roles(s): return s.roles_
    @property
    def categories(s): return [c for c in s.chans.values() if isinstance(c, Cat)]
    @property
    def text_channels(s): return [c for c in s.chans.values() if isinstance(c, Chan)]
    async def create_category(s, name, **k): c=Cat(name); s.chans[c.id]=c; s.created.append(("category", name)); return c
    async def create_text_channel(s, name, category=None, overwrites=None, reason=None):
        c=Chan(name); s.chans[c.id]=c; s.created.append(("channel", name, category.name if category else None)); return c
class Me:
    id = 1
    def __init__(s, top): s.top_role = top; s.guild_permissions = Perms()
class Resp:
    def __init__(s): s.out=None
    async def send_message(s, **kw): s.out=kw

async def click(btn, g, member):
    i = types.SimpleNamespace(guild=g, user=member, response=Resp()); await btn.callback(i); return i.response.out["embed"].title

async def main():
    g = Guild(); plain = g.top and Role("Gamer", 5); mod = Role("Mod", 6, kick_members=True); adm = Role("Boss", 7, administrator=True); high = Role("TooHigh", 60); verified = Role("Verified", 4)
    g.roles_ += [plain, mod, adm, high, verified]
    # who can be handed out
    assert F.role_problem(g, plain) == "" and F.role_problem(g, verified) == ""
    for bad, word in ((g.default_role, "everyone"), (g.top, "Bot"), (high, "above"), (mod, "staff"), (adm, "staff"), (None, "exist")):
        assert word.lower() in F.role_problem(g, bad).lower(), (bad, F.role_problem(g, bad))
    print("role_problem OK")

    # auto roles on join
    F.get_guild_config(g.id)["autoroles"] = [plain.id, mod.id, 123]          # the staff role and the unknown role are skipped
    m = Member("new"); m.guild = g; await F.apply_autoroles(m); assert m.roles == [plain], m.roles
    b = Member("robot", bot=True); b.guild = g; await F.apply_autoroles(b); assert b.roles == []
    print("auto roles OK")

    # dashboard apply: welcome + autoroles + role buttons (new channel in a new category)
    admin = Member("admin"); g.members[admin.id] = admin
    bot = types.SimpleNamespace(get_guild=lambda i: g if i == g.id else None)
    res = await F._dash_server_apply(bot, {"guild_id": str(g.id),
        "welcome": {"join": {"on": True, "message": "Hi {user}", "channel": {"mode": "new", "name": "Welcome!", "parent": {"mode": "new", "name": "Start here"}}},
                    "leave": {"on": False}, "dm": "Welcome to {server}"},
        "autoroles": [str(plain.id)],
        "panel": {"post": True, "title": "Pick", "mode": "toggle", "channel": {"mode": "new", "name": "roles", "parent": {"mode": "none"}},
                  "roles": [{"id": str(plain.id), "label": "Gamer", "emoji": "🎮"}, {"id": str(verified.id), "label": ""}]}}, str(admin.id))
    cfg = F.get_guild_config(g.id)
    print("result:", res)
    assert cfg["join"]["enabled"] and cfg["join"]["message"] == "Hi {user}" and cfg["autoroles"] == [plain.id] and cfg["join_dm"] == "Welcome to {server}"
    assert ("category", "Start here") in g.created and ("channel", "welcome", "Start here") in g.created and ("channel", "roles", None) in g.created, g.created
    (pid, panel), = cfg["role_panels"].items()
    assert [r["label"] for r in panel["roles"]] == ["Gamer", "Verified"] and panel["message_id"]
    posted = [c for c in g.chans.values() if isinstance(c, Chan) and c.last_view][0]
    ids = [c.custom_id for c in posted.last_view.children]; print("button ids:", ids)
    assert ids == [f"rr:{pid}:{plain.id}", f"rr:{pid}:{verified.id}"] and all(F.RolePanelButton.__discord_ui_compiled_template__.fullmatch(i) for i in ids)

    # clicking: toggle on, toggle off, guard against changed roles and removed panels
    user = Member("sam"); b1 = F.RolePanelButton(pid, plain.id, "Gamer")
    assert await click(b1, g, user) == "Role Added" and plain in user.roles
    assert await click(b1, g, user) == "Role Removed" and plain not in user.roles
    plain.permissions = discord.Permissions(administrator=True)                  # an admin later gives the role staff powers
    assert await click(b1, g, user) == "Cannot Give This Role" and plain not in user.roles
    plain.permissions = discord.Permissions.none()
    ghost = F.RolePanelButton(pid, mod.id, "x");  assert await click(ghost, g, user) == "Panel Removed" and mod not in user.roles   # a role that is not on the panel
    assert await click(F.RolePanelButton("zzzz11", plain.id, "x"), g, user) == "Panel Removed"
    print("clicks OK")

    # verify mode: gives the role once, never removes it
    res = await F._dash_server_apply(bot, {"guild_id": str(g.id), "panel": {"post": True, "mode": "verify", "channel": {"mode": "existing", "id": str(posted.id)}, "roles": [{"id": str(verified.id)}]}}, str(admin.id))
    vpid = [k for k, v in cfg["role_panels"].items() if v["mode"] == "verify"][0]
    vb = F.RolePanelButton(vpid, verified.id, "Verify", style=discord.ButtonStyle.success)
    assert await click(vb, g, user) == "Verified" and await click(vb, g, user) == "Already Verified" and verified in user.roles
    print("verify OK")

    # bad choices stop the job and change nothing
    snapshot = dict(cfg); n_created = len(g.created)
    for params, word in (({"autoroles": [str(adm.id)]}, "staff"), ({"autoroles": [str(high.id)]}, "above"),
                         ({"panel": {"post": True, "mode": "verify", "channel": {"mode": "existing", "id": str(posted.id)}, "roles": [{"id": str(plain.id)}, {"id": str(verified.id)}]}}, "exactly one"),
                         ({"panel": {"post": True, "channel": {"mode": "existing", "id": str(posted.id)}, "roles": []}}, "at least one"),
                         ({"welcome": {"join": {"on": True, "channel": {"mode": "existing", "id": "111111111111111111"}}}}, "does not exist")):
        try: await F._dash_server_apply(bot, {"guild_id": str(g.id), **params}, str(admin.id)); assert False, word
        except ValueError as e: assert word in str(e), (word, str(e))
    assert len(g.created) == n_created and cfg["autoroles"] == [plain.id]
    g.me.guild_permissions = Perms(manage_roles=False)
    try: await F._dash_server_apply(bot, {"guild_id": str(g.id), "autoroles": [str(plain.id)]}, str(admin.id)); assert False
    except ValueError as e: assert "Manage Roles" in str(e)
    g.me.guild_permissions = Perms()
    # a normal member cannot use it; delete a panel; turn welcome off
    try: await F._dash_server_apply(bot, {"guild_id": str(g.id)}, str(user.id)); assert False
    except ValueError as e: assert "Administrator" in str(e)
    await F._dash_server_apply(bot, {"guild_id": str(g.id), "delete_panels": [pid], "welcome": {"join": {"on": False}}, "autoroles": []}, str(admin.id))
    assert pid not in cfg["role_panels"] and cfg["join"]["enabled"] is False and cfg["autoroles"] == []
    print("guards, delete and turn-off OK")

    # scan reports what can be handed out and the current settings
    snap_msg = await F._dash_scan(bot, {"guild_id": str(g.id)}, str(admin.id))
    snap = F.db_settings.find_one({"_id": f"ticketscan:{g.id}"})
    probs = {r["name"]: bool(r["problem"]) for r in snap["roles"]}
    assert probs["Gamer"] is False and probs["Mod"] is True and probs["Boss"] is True and probs["TooHigh"] is True, probs
    assert snap["server"]["join"]["on"] is False and snap["server"]["dm"] == "Welcome to {server}" and len(snap["server"]["panels"]) == 1
    print("scan OK:", snap_msg)
asyncio.run(main()); print("ROLES TESTS PASSED")

import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, time, asyncio
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test")
import discord
from discord.ext import commands
import guard_rules as G
from cogs import features as F
from cogs import guard as GD

# ---------- fakes that pass isinstance checks
class Role:
    def __init__(s, id, name="r"): s.id = id; s.name = name; s.mention = f"<@&{id}>"
class FMember(discord.Member):
    def __init__(s, id, perms=None, roles=(), bot=False):
        s._id = id; s._perms = perms or discord.Permissions.none(); s._roles = list(roles); s._bot = bot
    id = property(lambda s: s._id); bot = property(lambda s: s._bot); roles = property(lambda s: s._roles)
    guild_permissions = property(lambda s: s._perms)
    mention = property(lambda s: f"<@{s._id}>")
    def __str__(s): return f"user{s._id}"
class FChan(discord.TextChannel):
    def __init__(s, id, guild, name="pics", slow=0, can=True):
        s._id = id; s.guild = guild; s._name = name; s.slowmode_delay = slow; s.sent = []; s.edits = []; s.can = can; s.fail = None
    id = property(lambda s: s._id); name = property(lambda s: s._name); mention = property(lambda s: f"<#{s._id}>")
    def permissions_for(s, m): return discord.Permissions(view_channel=s.can, manage_messages=s.can, manage_channels=s.can)
    async def edit(s, **kw):
        if s.fail: raise s.fail
        s.edits.append(kw); s.slowmode_delay = kw["slowmode_delay"]
    async def send(s, text, **kw): s.sent.append((text, kw))
class FGuild:
    def __init__(s): s.id = 777; s.name = "G"; s.chans = {}; s.roles = {}; s.me = FMember(1, discord.Permissions(manage_messages=True, manage_channels=True))
    def get_channel(s, i): return s.chans.get(i)
    def get_role(s, i): return s.roles.get(i)
class Att:
    def __init__(s, ct, fn): s.content_type = ct; s.filename = fn
class Emb:
    def __init__(s, t): s.type = t
class Msg:
    def __init__(s, guild, chan, author, content="", atts=(), stickers=(), embeds=(), webhook=None, mtype=discord.MessageType.default):
        s.guild = guild; s.channel = chan; s.author = author; s.content = content; s.attachments = list(atts); s.stickers = list(stickers)
        s.embeds = list(embeds); s.webhook_id = webhook; s.type = mtype; s.deleted = False; s.del_exc = None
    async def delete(s):
        if s.del_exc: raise s.del_exc
        s.deleted = True

ids = iter(range(10 ** 17, 10 ** 17 + 1000))
g = FGuild(); media = FChan(next(ids), g, "pics"); other = FChan(next(ids), g, "chat"); slow = FChan(next(ids), g, "busy", slow=5)
for c in (media, other, slow): g.chans[c.id] = c
exempt_role = Role(next(ids), "Artists"); g.roles[exempt_role.id] = exempt_role
cfg_store = {}; saves = []
F.GUILD_CONFIG.clear()
F.get_guild_config = lambda gid: F.GUILD_CONFIG.setdefault(int(gid), {})
def fake_save(gid): saves.append(int(gid)); return True
F.save_guild_config = fake_save
bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
cog = GD.GuardCog(bot); bot.get_channel = lambda i: g.chans.get(i)

async def main():
    # ---- set media-only rules through the shared function
    done = await GD.set_media_rules(g, [{"channel_id": media.id, "kinds": ["image", "video"], "exempt_roles": [exempt_role.id, 5]}])
    assert done == ["media-only is on in 1 channel(s)"] and GD.MEDIA[media.id]["exempt_roles"] == [exempt_role.id], (done, GD.MEDIA)
    assert F.GUILD_CONFIG[777]["mediaonly"][0]["channel_id"] == media.id and saves == [777]
    ghost = G.clean_media_rule({"channel_id": 10 ** 17 + 5000})
    await GD.set_media_rules(g, [{"channel_id": media.id}, ghost])
    assert list(GD.MEDIA) == [media.id], "a rule for a deleted channel drops out"
    try: await GD.set_media_rules(g, ["junk"]); raise SystemExit("junk must be refused")
    except ValueError: pass
    media.can = False
    try: await GD.set_media_rules(g, [{"channel_id": media.id}]); raise SystemExit("needs Manage Messages")
    except ValueError as e: assert "Manage Messages" in str(e)
    media.can = True
    await GD.set_media_rules(g, [{"channel_id": media.id, "kinds": ["image", "video"], "exempt_roles": [exempt_role.id]}])

    user = FMember(next(ids)); admin = FMember(next(ids), discord.Permissions(administrator=True)); mod = FMember(next(ids), discord.Permissions(manage_messages=True))
    artist = FMember(next(ids), roles=[exempt_role]); bot_user = FMember(next(ids), bot=True)
    async def run(msg, edit=False):
        await cog.guard_on_message(msg); return msg
    # ---- messages
    m = await run(Msg(g, media, user, "", [Att("image/png", "a.png")])); assert not m.deleted
    m = await run(Msg(g, media, user, "cool pic", [Att("video/mp4", "a.mp4")])); assert not m.deleted
    m = await run(Msg(g, media, user, "https://tenor.com/view/x-123")); assert not m.deleted
    m = await run(Msg(g, media, user, "hello everyone")); assert m.deleted and len(media.sent) == 1 and "<@" in media.sent[0][0] and media.sent[0][1]["delete_after"] == 8
    assert media.sent[0][1]["allowed_mentions"].users is False, "the notice must not ping"
    m = await run(Msg(g, media, user, "spam again")); assert m.deleted and len(media.sent) == 1, "the notice is rate limited per person"
    m = await run(Msg(g, media, user, "zip", [Att("application/zip", "x.zip")])); assert m.deleted
    for who, label in ((admin, "admin"), (mod, "mod"), (artist, "role"), (bot_user, "bot")):
        m = await run(Msg(g, media, who, "text only")); assert not m.deleted, label
    m = await run(Msg(g, media, user, "hi", webhook=5)); assert not m.deleted, "webhooks are never touched"
    m = await run(Msg(g, media, user, "", mtype=discord.MessageType.new_member)); assert not m.deleted, "system messages are left alone"
    m = await run(Msg(g, media, user, "")); assert not m.deleted, "an empty message (for example a poll) is not judged"
    m = await run(Msg(g, other, user, "text in a normal channel")); assert not m.deleted
    m = Msg(g, media, FMember(next(ids)), "nope"); m.del_exc = discord.NotFound(type("R", (), {"status": 404, "reason": "x"})(), "gone"); await run(m)
    nf = Msg(g, media, FMember(next(ids)), "forbidden"); nf.del_exc = discord.Forbidden(type("R", (), {"status": 403, "reason": "x"})(), "no"); await run(nf)
    assert not nf.deleted
    # edit: an image message edited into text-only gets removed
    u2 = FMember(next(ids)); before = Msg(g, media, u2, "", [Att("image/png", "a.png")]); after = Msg(g, media, u2, "now text", [])
    await cog.guard_on_edit(before, after); assert after.deleted
    same = Msg(g, media, u2, "x"); same2 = Msg(g, media, u2, "x"); await cog.guard_on_edit(same, same2); assert not same2.deleted, "an unchanged message is not checked again"
    # no notice
    await GD.set_media_rules(g, [{"channel_id": media.id, "notice": False, "caption": False}])
    n = len(media.sent); u3 = FMember(next(ids))
    m = await run(Msg(g, media, u3, "no notice")); assert m.deleted and len(media.sent) == n
    m = await run(Msg(g, media, u3, "caption", [Att("image/png", "a.png")])); assert m.deleted, "text with the media is not allowed here"
    print("media-only OK")

    # ---- smart slowmode
    rule_in = [{"channel_id": slow.id, "min": 0, "max": 60, "low": 10, "high": 50}]
    done = await GD.set_slow_rules(g, rule_in, "why"); assert done == ["smart slowmode is on in 1 channel(s)"], done
    saved = F.GUILD_CONFIG[777]["smartslow"][0]; assert saved["orig"] == 5, "the old slowmode is remembered"
    assert slow.id in GD.SLOW
    now = time.monotonic()
    for i in range(70): await cog.guard_on_message(Msg(g, slow, user, "x"))
    await cog.guard_on_message(Msg(g, slow, bot_user, "bots do not count"))
    assert len(GD.RATE[slow.id]) == 70
    await cog.slow_loop.coro(cog)
    assert slow.slowmode_delay == 60 and slow.edits[-1]["slowmode_delay"] == 60, "a flood raises the slowmode at once"
    GD.RATE[slow.id].clear()
    await cog.slow_loop.coro(cog); assert slow.slowmode_delay == 60, "it does not come down at once"
    GD.SLOW_STATE[slow.id].lower_since = time.monotonic() - 120
    await cog.slow_loop.coro(cog); assert slow.slowmode_delay == 0, "it comes down after a calm minute"
    n = len(slow.edits)
    for i in range(70): await cog.guard_on_message(Msg(g, slow, user, "x"))
    await cog.slow_loop.coro(cog); assert len(slow.edits) == n, "never more than 2 edits in 10 minutes"
    slow.slowmode_delay = 15; GD.RATE[slow.id].clear(); GD.SLOW_STATE[slow.id].edits.clear(); GD.SLOW_STATE[slow.id].lower_since = 0.0
    await cog.slow_loop.coro(cog); assert GD.SLOW_STATE[slow.id].cur == 15, "a manual change by staff is noticed"
    # permission problems do not crash and back off
    slow.fail = discord.Forbidden(type("R", (), {"status": 403, "reason": "x"})(), "no"); GD.SLOW_STATE[slow.id].edits.clear()
    for i in range(70): await cog.guard_on_message(Msg(g, slow, user, "x"))
    await cog.slow_loop.coro(cog); assert GD.SLOW_STATE[slow.id].blocked_until > time.monotonic() + 500
    slow.fail = None
    # removing the rule restores the old slowmode
    slow.slowmode_delay = 30
    done = await GD.set_slow_rules(g, [], "why"); assert slow.slowmode_delay == 5 and slow.id not in GD.SLOW and "restored" in done[-1], done
    assert F.GUILD_CONFIG[777]["smartslow"] == []
    print("smart slowmode OK")

    # ---- dashboard view and apply
    out = await GD.dash_apply(g, {"mediaonly": [{"channel_id": str(media.id), "kinds": ["audio"], "caption": True}], "slowmode": [{"channel_id": str(slow.id), "min": 0, "max": 30, "low": 5, "high": 20}]}, "why")
    assert len(out) == 2 and slow.id in GD.SLOW and GD.MEDIA[media.id]["kinds"] == ["audio"], out
    v = GD.dash_view(g); assert v["mediaonly"][0]["channel_id"] == str(media.id) and v["slowmode"][0]["current"] == 5 and v["bot"]["manage_messages"] and len(v["kinds"]) == 6
    out = await GD.dash_apply(g, {"mediaonly": []}, "why"); assert media.id not in GD.MEDIA and slow.id in GD.SLOW, "lists that are not sent stay as they are"
    # ---- restart: one query loads the rules
    class Col:
        def find(s, q, *a, **k):
            assert "$or" in q and q["_id"] == {"$regex": "^guild:"}
            return [{"_id": "guild:777", "mediaonly": [G.clean_media_rule({"channel_id": media.id})], "smartslow": []}, {"_id": "guild:bad"}]
    GD.MEDIA.clear(); GD.SLOW.clear(); GD.INDEXED.clear(); F.GUILD_CONFIG.clear(); F.db_settings = Col()
    assert GD.load_all_rules() == 1 and media.id in GD.MEDIA and 777 in F.GUILD_CONFIG
    print("dashboard + restart OK")

    # ---- slash commands
    class Resp:
        def __init__(s): s.sent = []
        async def send_message(s, *a, **k): s.sent.append((a, k))
        async def defer(s, **k): pass
        async def send(s, *a, **k): s.sent.append((a, k))
    class Inter:
        def __init__(s, perms=None, uid=5): s.guild = g; s.response = Resp(); s.followup = Resp(); s.user = FMember(uid); s.permissions = perms or discord.Permissions.none()
    F.db_settings = None; F.GUILD_CONFIG.clear(); GD.MEDIA.clear(); GD.SLOW.clear(); GD.INDEXED.clear()
    i = Inter(); await cog.media_add.callback(cog, i, media, True, True, False, False, False, False, True, True)
    assert media.id in GD.MEDIA and "now allows" in i.response.sent[0][1]["embed"].description
    i = Inter(); await cog.media_add.callback(cog, i, media, False, False, False, False, False, False, True, True); assert "Allow at least one" in i.response.sent[0][1]["embed"].description
    i = Inter(); await cog.media_exempt.callback(cog, i, media, exempt_role, False); assert GD.MEDIA[media.id]["exempt_roles"] == [exempt_role.id]
    i = Inter(); await cog.media_exempt.callback(cog, i, media, exempt_role, True); assert GD.MEDIA[media.id]["exempt_roles"] == []
    i = Inter(); await cog.media_exempt.callback(cog, i, other, exempt_role, False); assert "not a media-only" in i.response.sent[0][1]["embed"].description
    i = Inter(); await cog.media_list.callback(cog, i); assert "pics" in str(i.response.sent[0][1]["embed"].description) or f"<#{media.id}>" in i.response.sent[0][1]["embed"].description
    i = Inter(); await cog.slow_add.callback(cog, i, slow, 0, 60, 8, 40); assert slow.id in GD.SLOW and "Smart Slowmode Is On" in i.followup.sent[0][1]["embed"].title
    i = Inter(); await cog.slow_add.callback(cog, i, slow, 0, 60, 50, 40); assert "Invalid" in i.response.sent[0][1]["embed"].title or "Invalid" in str(i.followup.sent), "flood speed must be above calm speed"
    i = Inter(); await cog.slow_list.callback(cog, i); assert "busy" not in i.response.sent[0][1]["embed"].description and f"<#{slow.id}>" in i.response.sent[0][1]["embed"].description
    i = Inter(); await cog.slow_remove.callback(cog, i, slow); assert slow.id not in GD.SLOW
    i = Inter(); await cog.media_remove.callback(cog, i, media); assert media.id not in GD.MEDIA
    i = Inter(); await cog.media_remove.callback(cog, i, media); assert "not a media-only" in i.response.sent[0][1]["embed"].description
    # access
    i = Inter(discord.Permissions(administrator=True)); assert await cog.interaction_check(i)
    i = Inter(); assert not await cog.interaction_check(i)
    i = Inter(uid=F.BOT_OWNER_ID); assert await cog.interaction_check(i)
    i = Inter(); i.guild = None; assert not await cog.interaction_check(i)
    print("commands OK")
asyncio.run(main())
print("GUARD COG TESTS PASSED")

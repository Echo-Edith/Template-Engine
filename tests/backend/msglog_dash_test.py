"""The message log switched on from the public Server page: the bot-side job and the scan view."""
import os as _os, pathlib as _pl
HERE = _pl.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
import sys, os, asyncio, types
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
import discord, mongomock
from cogs import features as F
F.db_settings = mongomock.MongoClient().db["settings"]

_ids = iter(range(900000000000000000, 999999999999999999))
class Role:
    def __init__(s, name, default=False): s.id = next(_ids); s.name = name; s._d = default
    def is_default(s): return s._d
class Perms:
    def __init__(s, **k): s.__dict__.update(dict(manage_channels=True, manage_roles=True, view_channel=True, send_messages=True, embed_links=True), **k)
class Member:
    def __init__(s): s.id = next(_ids); s.guild_permissions = Perms(administrator=True)
class Chan(discord.TextChannel):
    def __init__(s, name, perms=None): s.id = next(_ids); s.name = name; s._perms = perms or Perms(); s.made_with = None; s.category_id = None
    def permissions_for(s, who): return s._perms
class Me:
    id = 1
    def __init__(s, top): s.top_role = top; s.guild_permissions = Perms()
class Guild:
    def __init__(s):
        s.id = next(_ids); s.name = "G"; s.owner_id = 1; s.default_role = Role("@everyone", True); s.chans = {}; s.created = []; s.members = {}
        s.me = Me(Role("Bot"))
    def get_role(s, i): return None
    def get_channel(s, i): return s.chans.get(i)
    def get_member(s, i): return s.members.get(i)
    @property
    def categories(s): return []
    @property
    def text_channels(s): return list(s.chans.values())
    async def create_category(s, name, **k): raise AssertionError("no category expected")
    async def create_text_channel(s, name, category=None, overwrites=None, reason=None):
        c = Chan(name); c.made_with = overwrites; s.chans[c.id] = c; s.created.append(name); return c

async def main():
    g = Guild(); admin = Member(); g.members[admin.id] = admin
    bot = types.SimpleNamespace(get_guild=lambda i: g if i == g.id else None)
    started = []
    F._start_msglog_backfill = lambda b, gu: started.append(gu.id)
    cfg = F.get_guild_config(g.id)
    run = lambda params: F._dash_server_apply(bot, {"guild_id": str(g.id), **params}, str(admin.id))

    # 1. on, in a new channel: the channel is hidden from @everyone, saved, and the recent messages are read once
    res = await run({"messagelog": {"on": True, "channel": {"mode": "new", "name": "Message Log", "parent": {"mode": "none"}}}})
    (new,) = [c for c in g.chans.values()]
    ov = new.made_with[g.default_role]
    assert ov.view_channel is False and ov.read_message_history is False and ov.send_messages is False, ov
    assert new.made_with[g.me].view_channel is True and new.made_with[g.me].send_messages is True
    assert cfg["message_log"] == new.id and started == [g.id] and "message log is on" in res.lower(), (cfg, started, res)
    print("new private channel OK:", res)

    # 2. saved again with the same channel: nothing is created and nothing is read again
    await run({"messagelog": {"on": True, "channel": {"mode": "existing", "id": str(new.id)}}})
    assert len(g.chans) == 1 and started == [g.id] and cfg["message_log"] == new.id
    print("same channel again OK")

    # 3. a different existing channel
    other = Chan("staff-logs"); g.chans[other.id] = other
    await run({"messagelog": {"on": True, "channel": {"mode": "existing", "id": str(other.id)}}})
    assert cfg["message_log"] == other.id and started == [g.id, g.id]
    print("switch channel OK")

    # 4. a save that does not mention the message log (for example only auto mod) leaves it alone
    await run({"welcome": {"dm": "hi"}})
    assert cfg["message_log"] == other.id and started == [g.id, g.id]
    print("untouched when not sent OK")

    # 5. the scan view tells the page what is on
    v = F._dash_server_view(g)["msglog"]; assert v == {"on": True, "channel_id": str(other.id)}, v
    del g.chans[other.id]                                            # the channel was deleted in Discord
    v = F._dash_server_view(g)["msglog"]; assert v == {"on": False, "channel_id": ""}, v
    print("view OK")

    # 6. off
    cfg["message_log"] = new.id
    res = await run({"messagelog": {"on": False, "channel": {}}})
    assert "message_log" not in cfg and "message log is off" in res.lower(), (cfg, res)
    res = await run({"messagelog": {"on": False, "channel": {}}}); assert "Nothing changed" in res, res          # already off
    print("off OK")

    # 7. the bot cannot write in the chosen channel, or the channel is gone, or nothing is chosen
    locked = Chan("locked", Perms(send_messages=False)); g.chans[locked.id] = locked
    for bad, word in (({"mode": "existing", "id": str(locked.id)}, "Send Messages"), ({"mode": "existing", "id": "123"}, "does not exist"), ({}, "Choose")):
        try: await run({"messagelog": {"on": True, "channel": bad}}); raise AssertionError("should have refused")
        except ValueError as e: assert word in str(e), (bad, e)
    assert "message_log" not in cfg
    # a bot that cannot create channels
    g.me.guild_permissions = Perms(manage_channels=False)
    try: await run({"messagelog": {"on": True, "channel": {"mode": "new", "name": "x", "parent": {"mode": "none"}}}}); raise AssertionError("should have refused")
    except ValueError as e: assert "Manage Channels" in str(e), e
    print("refusals OK")

    # 8. only administrators of the server may run it (the website also checks; the bot checks again)
    g.me.guild_permissions = Perms(); plain = Member(); plain.guild_permissions = Perms(administrator=False); g.members[plain.id] = plain
    try: await F._dash_server_apply(bot, {"guild_id": str(g.id), "messagelog": {"on": False, "channel": {}}}, str(plain.id)); raise AssertionError("should have refused")
    except ValueError: pass
    print("admin check OK")

asyncio.run(main())
print("MSGLOG DASH TESTS PASSED")

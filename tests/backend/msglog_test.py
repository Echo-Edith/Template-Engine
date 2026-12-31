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
F.MSGLOG_BACKFILL_PAUSE = 0
_ids = iter(range(800000000000000000, 899999999999999999))
class Perms:
    def __init__(s, view=True, history=True): s.view_channel = view; s.read_message_history = history
class User:
    def __init__(s, name, bot=False): s.id = next(_ids); s.name = name; s.bot = bot; s.mention = f"<@{s.id}>"
class Att:
    def __init__(s, n): s.filename = n
class Message:
    def __init__(s, author, content, files=()): s.id = next(_ids); s.author = author; s.content = content; s.attachments = [Att(f) for f in files]
class Chan:
    def __init__(s, name, msgs=(), view=True, history=True, fail=None):
        s.id = next(_ids); s.name = name; s.msgs = list(msgs); s.sent = []; s.view = view; s.hist = history; s.fail = fail; s.limits = []
    def permissions_for(s, who): return Perms(s.view, s.hist)
    def history(s, limit=100):
        s.limits.append(limit)
        async def gen():
            if s.fail: raise s.fail
            for m in s.msgs[:limit]: yield m
        return gen()
    async def send(s, **kw): s.sent.append(kw)
class Guild:
    def __init__(s, name="Srv"):
        s.id = next(_ids); s.name = name; s.me = types.SimpleNamespace(id=1); s.text_channels = []; s.threads = []
class Bot:
    def __init__(s): s.guilds = []; s.chans = {}; s.tree = types.SimpleNamespace(interaction_check=None)
    def get_channel(s, i): return s.chans.get(int(i))
    async def wait_until_ready(s): pass
    def get_cog(s, n): return s.cog if n == "FeaturesCog" else None
F.log_payload = lambda title, color, items, file=None: {"title": title, "items": items}      # the real one builds a Discord card
def embed_text(kw):
    return kw["title"] + " | " + " | ".join(f"{a}={b}" for a, b in kw["items"])
def Payload(cls, **kw): return types.SimpleNamespace(**kw)

async def main():
    bot = Bot(); cog = F.FeaturesCog(bot); bot.cog = cog
    g = Guild(); bot.guilds.append(g)
    alice, bob, robot = User("alice"), User("bob"), User("robot", bot=True)
    logch = Chan("log"); old1 = Message(alice, "this was sent before the deploy"); old2 = Message(bob, "second old message", files=("a.png",)); botmsg = Message(robot, "bot said")
    general = Chan("general", [old2, old1, botmsg]); secret = Chan("secret", [Message(alice, "hidden")], view=False); nohist = Chan("nohist", [Message(alice, "x")], history=False)
    forbidden = Chan("forbidden", [Message(alice, "y")], fail=discord.Forbidden(types.SimpleNamespace(status=403, reason="x"), "no"))
    thread = Chan("a-thread", [Message(bob, "inside a thread")])
    g.text_channels = [logch, general, secret, nohist, forbidden]; g.threads = [thread]
    for c in (logch, general): bot.chans[c.id] = c
    F.get_guild_config(g.id)["message_log"] = logch.id
    F.get_guild_config(g.id + 1)   # a second server without a log

    # ---- 1. start-up read
    other = Guild("Other"); bot.guilds.append(other)       # no message log: must not be read
    other.text_channels = [Chan("o", [Message(alice, "nope")])]
    await cog._msglog_backfill_all()
    seen = cog._msglog_seen
    assert old1.id in seen and old2.id in seen and seen[old1.id]["content"] == "this was sent before the deploy" and seen[old2.id]["files"] == ["a.png"]
    assert seen[botmsg.id] == {"author_id": robot.id, "bot": True}, "a bot's text is not kept"
    assert any(v.get("content") == "inside a thread" for v in seen.values()), "threads are read too"
    assert all(v.get("content") not in ("hidden", "x", "y", "nope") for v in seen.values()), "no channel without access, and no server without a log, is read"
    assert logch.limits == [] and general.limits == [F.MSGLOG_BACKFILL_LIMIT] and other.text_channels[0].limits == [], "the log channel itself is skipped"
    assert guild_running_clear(cog)
    print("start-up read ok")

    # ---- 2. deleting a message sent before the deploy now shows its text
    await cog.msglog_on_delete(Payload(0, guild_id=g.id, channel_id=general.id, message_id=old1.id, cached_message=None))
    t = embed_text(logch.sent[-1]); assert "Message Deleted" in t and "this was sent before the deploy" in t and str(alice.id) in t and "Unknown" not in t, t
    assert old1.id not in cog._msglog_seen, "forgotten after the delete"
    await cog.msglog_on_delete(Payload(0, guild_id=g.id, channel_id=general.id, message_id=old2.id, cached_message=None))
    t = embed_text(logch.sent[-1]); assert "second old message" in t and "a.png" in t, t
    # a bot's deleted message is not logged, an unknown message says so
    n = len(logch.sent); await cog.msglog_on_delete(Payload(0, guild_id=g.id, channel_id=general.id, message_id=botmsg.id, cached_message=None)); assert len(logch.sent) == n
    await cog.msglog_on_delete(Payload(0, guild_id=g.id, channel_id=general.id, message_id=123, cached_message=None))
    t = embed_text(logch.sent[-1]); assert "Unknown (the bot never saw this message)" in t, t
    print("delete ok")

    # ---- 3. editing one: the old text is shown, and a later delete shows the newest text
    m3 = Message(bob, "before the edit"); cog._msglog_remember(m3)
    await cog.msglog_on_edit(Payload(0, guild_id=g.id, channel_id=general.id, message_id=m3.id, cached_message=None, data={"content": "after the edit", "author": {"id": str(bob.id)}}))
    t = embed_text(logch.sent[-1]); assert "Message Edited" in t and "before the edit" in t and "after the edit" in t and str(bob.id) in t, t
    await cog.msglog_on_delete(Payload(0, guild_id=g.id, channel_id=general.id, message_id=m3.id, cached_message=None))
    assert "after the edit" in embed_text(logch.sent[-1]) and "before the edit" not in embed_text(logch.sent[-1])
    # an edit of a message nobody saw: the new text and an honest note about the old
    await cog.msglog_on_edit(Payload(0, guild_id=g.id, channel_id=general.id, message_id=555, cached_message=None, data={"content": "new text", "author": {"id": str(bob.id)}}))
    t = embed_text(logch.sent[-1]); assert "Unknown (the bot never saw the original text)" in t and "new text" in t, t
    # no change in text, a bot, and a preview-only edit are not logged
    n = len(logch.sent)
    m4 = Message(alice, "same"); cog._msglog_remember(m4)
    await cog.msglog_on_edit(Payload(0, guild_id=g.id, channel_id=general.id, message_id=m4.id, cached_message=None, data={"content": "same", "author": {"id": str(alice.id)}}))
    await cog.msglog_on_edit(Payload(0, guild_id=g.id, channel_id=general.id, message_id=botmsg.id, cached_message=None, data={"content": "x", "author": {"id": str(robot.id), "bot": True}}))
    await cog.msglog_on_edit(Payload(0, guild_id=g.id, channel_id=general.id, message_id=m4.id, cached_message=None, data={"embeds": []}))
    assert len(logch.sent) == n; print("edit ok")

    # ---- 4. Discord's own cache still wins, and the log channel and other servers are left alone
    live = Message(alice, "live message"); n = len(logch.sent)
    await cog.msglog_on_delete(Payload(0, guild_id=g.id, channel_id=general.id, message_id=live.id, cached_message=live))
    assert "live message" in embed_text(logch.sent[-1]) and len(logch.sent) == n + 1
    n = len(logch.sent)
    await cog.msglog_on_delete(Payload(0, guild_id=g.id, channel_id=logch.id, message_id=1, cached_message=None))
    await cog.msglog_on_delete(Payload(0, guild_id=other.id, channel_id=general.id, message_id=1, cached_message=None))
    await cog.msglog_on_edit(Payload(0, guild_id=None, channel_id=general.id, message_id=1, cached_message=None, data={"content": "dm"}))
    assert len(logch.sent) == n; print("cache and guards ok")

    # ---- 5. the store is capped, a second run does not overwrite fresher text, runs do not overlap, errors do not stop it
    F.MSGLOG_SEEN_MAX = 50
    for i in range(80): cog._msglog_remember(Message(alice, f"m{i}"))
    assert len(cog._msglog_seen) == 50, len(cog._msglog_seen); F.MSGLOG_SEEN_MAX = 20000
    fresh = Message(alice, "stale text"); general.msgs.append(fresh); cog._msglog_seen[fresh.id] = {"author_id": alice.id, "bot": False, "content": "edited text", "files": []}
    await cog.msglog_backfill_guild(g); assert cog._msglog_seen[fresh.id]["content"] == "edited text"
    cog._msglog_running.add(g.id); assert await cog.msglog_backfill_guild(g) == 0; cog._msglog_running.discard(g.id)
    http = Chan("flaky", [Message(alice, "z")], fail=discord.HTTPException(types.SimpleNamespace(status=500, reason="x"), "boom")); g.text_channels.append(http)
    assert await cog.msglog_backfill_guild(g) >= 1, "one failing channel does not stop the rest"
    print("limits ok")

    # ---- 6. switching the log on starts a read (the helper used by the website job)
    F._start_msglog_backfill(bot, other); await asyncio.sleep(0.05)
    assert other.text_channels[0].limits == [F.MSGLOG_BACKFILL_LIMIT]
    print("switch-on read ok")
    print("MSGLOG TESTS PASSED")

def guild_running_clear(cog): return not cog._msglog_running
asyncio.run(main())

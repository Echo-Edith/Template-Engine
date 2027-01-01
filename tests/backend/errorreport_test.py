import os, sys, io, pathlib, asyncio, types, contextlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
import discord
from discord import app_commands
from pymongo.errors import AutoReconnect
import errorreport as E

def resp(status, code=0): return types.SimpleNamespace(status=status, reason="x")

# ---- what each known cause says
def d(err): return E.describe(err)
t, text, unexpected = d(discord.Forbidden(resp(403), "Missing Permissions"))
assert t == "I cannot do that here" and "missing a permission" in text and not unexpected
assert d(discord.NotFound(resp(404), "Unknown Message"))[0] == "Not found"
assert d(discord.HTTPException(resp(429), "rate limited"))[0] == "Discord is busy"
t, text, _ = d(discord.HTTPException(resp(500), {"code": 50035, "message": "bad"})); assert t == "Discord could not do that" and "50035" in text, text
assert d(asyncio.TimeoutError())[0] == "That took too long"
assert d(AutoReconnect("cluster0.abc.mongodb.net:27017: timed out"))[0] == "The database is busy"
cd = app_commands.CommandOnCooldown(app_commands.Cooldown(1, 30), 12.4)
assert d(cd) == ("Slow down", "Try again in 12 seconds.", False)
t, text, _ = d(app_commands.MissingPermissions(["manage_channels", "ban_members"])); assert "manage channels, ban members" in text
t, text, _ = d(app_commands.BotMissingPermissions(["send_messages"])); assert t == "I am missing a permission" and "send messages" in text
assert d(app_commands.CheckFailure("owner only")) == (None, None, False)          # the check already answered
# discord.py wraps what a command raised: the real cause is what counts
cmd = types.SimpleNamespace(name="x", qualified_name="x")
assert d(app_commands.CommandInvokeError(cmd, discord.Forbidden(resp(403), "no")))[0] == "I cannot do that here"
# an unexpected error never shows its own text, which could hold a database address or a key
secret = "mongodb+srv://admin:hunter2@cluster0.abc.mongodb.net"
t, text, unexpected = d(app_commands.CommandInvokeError(cmd, RuntimeError(secret)))
assert unexpected and t == "Something went wrong" and "hunter2" not in text and "mongodb" not in text
print("describe ok")

# ---- what the person gets and what the log gets
class Resp:
    def __init__(s, done=False): s.done = done; s.sent = []
    def is_done(s): return s.done
    async def send_message(s, **kw): s.sent.append(("response", kw)); s.done = True
class Follow:
    def __init__(s): s.sent = []
    async def send(s, **kw): s.sent.append(("followup", kw))
def inter(done=False, boom=False):
    i = types.SimpleNamespace(user=types.SimpleNamespace(id=42), response=Resp(done), followup=Follow(), command=cmd, data={})
    if boom:
        async def bad(**kw): raise discord.NotFound(resp(404), "Unknown interaction")
        i.response.send_message = bad; i.followup.send = bad
    return i
def run_report(i, err, kind="Command"):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ref = asyncio.run(E.report(i, err, kind))
    return ref, buf.getvalue()

i = inter()
ref, log = run_report(i, app_commands.CommandInvokeError(cmd, RuntimeError(secret)))
assert ref and len(ref) == 6
sent = i.response.sent[0][1]
assert sent["ephemeral"] is True and ref in sent["embed"].description and "hunter2" not in sent["embed"].description
assert f"ref={ref}" in log and "RuntimeError" in log and "where=/x" in log and "user=42" in log and "[Command Error]" in log
print("unexpected ok")

i = inter(); ref, log = run_report(i, discord.Forbidden(resp(403), "x"))        # known cause: no reference, nothing in the log
assert ref is None and log == "" and "missing a permission" in i.response.sent[0][1]["embed"].description
i = inter(done=True); run_report(i, asyncio.TimeoutError())                       # the command already answered: use the follow-up message
assert not i.response.sent and i.followup.sent[0][0] == "followup"
i = inter(); ref, _ = run_report(i, app_commands.CheckFailure("x"))               # a check said no without answering: still answer
assert ref is None and i.response.sent[0][1]["embed"].title == "Not allowed"
i = inter(done=True); run_report(i, app_commands.CheckFailure("x"))               # a check that already answered: stay silent
assert not i.response.sent and not i.followup.sent
i = inter(boom=True); ref, _ = run_report(i, RuntimeError("x")); assert ref             # the interaction expired: never raises
ref, log = run_report(None, RuntimeError("no interaction")); assert ref and "where=unknown" in log
print("report ok")

# ---- install: commands, buttons and forms
async def wiring():
    bot = types.SimpleNamespace(tree=types.SimpleNamespace(on_error=None))
    old_view, old_modal = discord.ui.View.on_error, discord.ui.Modal.on_error
    try:
        E.install(bot)
        i = inter(); await bot.tree.on_error(i, app_commands.CommandInvokeError(cmd, RuntimeError("x")))
        assert i.response.sent and "Something went wrong" == i.response.sent[0][1]["embed"].title
        class Plain(discord.ui.View): pass
        i = inter(); await Plain().on_error(i, RuntimeError("x"), None)
        assert i.response.sent
        class Own(discord.ui.View):
            async def on_error(self, interaction, error, item): self.mine = True
        o = Own(); i = inter(); await o.on_error(i, RuntimeError("x"), None)
        assert o.mine and not i.response.sent                                      # a view with its own handler keeps it
        class F(discord.ui.Modal, title="t"): pass
        i = inter(); await F().on_error(i, RuntimeError("x")); assert i.response.sent
    finally:
        discord.ui.View.on_error, discord.ui.Modal.on_error = old_view, old_modal
buf = io.StringIO()
with contextlib.redirect_stdout(buf): asyncio.run(wiring())
assert "[Button Error]" in buf.getvalue() and "[Form Error]" in buf.getvalue()
print("install ok")
print("ERRORREPORT TESTS PASSED")

import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, asyncio
sys.path.insert(0, str(ROOT))
os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"):
    os.environ.pop(k, None)
import discord
from discord.ext import commands
from cogs import features, commands as cmds

class FakeBot: pass

# 1. every ticket subcommand builds and fits Discord limits
cog_cls = [v for v in vars(cmds).values() if isinstance(v, type) and issubclass(v, commands.Cog) and hasattr(v, "ticket_group")][0]
grp = cog_cls.ticket_group
tree = discord.app_commands.CommandTree(discord.Client(intents=discord.Intents.none())); payload = grp.to_dict(tree)
subs = [o["name"] for o in payload["options"]]
print("ticket subcommands:", len(subs), sorted(subs))
assert len(subs) <= 25
import json
print("payload size:", len(json.dumps(payload)), "(limit 8000)")
assert len(json.dumps(payload)) < 8000
# 2. dynamic item template
m = features.TicketPanelButton.__discord_ui_compiled_template__.fullmatch("ticket_panel:ab12cd")
print("dynamic template matches:", bool(m), m and m["pid"])
# 3. persistent views have unique custom ids
ids = [c.custom_id for v in (features.TicketCloseView(), features.TicketCloseRequestView(), features.TicketPanelView()) for c in v.children]
print("custom ids:", ids); assert len(ids) == len(set(ids))
print("claim button removable:", [c.custom_id for c in features.TicketCloseView(show_claim=False).children])

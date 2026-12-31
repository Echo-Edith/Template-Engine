import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, io, asyncio, threading, types, json, time
from datetime import datetime, timezone, timedelta
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.update(SESSION_SECRET="t", DISCORD_CLIENT_ID="1", DISCORD_CLIENT_SECRET="s", DISCORD_REDIRECT_URI="http://x/cb")
import discord, mongomock
from PIL import Image
from cogs import features as F
import keep_alive as K
SP = str(OUT)

db = mongomock.MongoClient().db
for mod in (F, K):
    mod.db_transcripts = db["ticket_transcripts"]; mod.db_transcript_files = db["ticket_transcript_files"]
F.WEBSITE_URL = "https://site.test"

class Av:
    def __init__(s, url): s.url = url
    def replace(s, **k): return s
class Who:
    def __init__(s, i, name, bot=False, av="https://cdn.discordapp.com/embed/avatars/0.png"): s.id=i; s.display_name=name; s.name=name; s.bot=bot; s.display_avatar=Av(av); s.color=discord.Color(0)
    def __str__(s): return s.display_name
class Att:
    def __init__(s, name, ctype, data): s.filename=name; s.content_type=ctype; s._d=data; s.size=len(data)
    async def read(s): return s._d
class Msg:
    _n = 700000000000000000
    def __init__(s, who, text, when, **kw):
        Msg._n += 1; s.id=Msg._n; s.author=who; s.content=text; s.created_at=when; s.embeds=kw.get("embeds", []); s.attachments=kw.get("atts", [])
        s.type=types.SimpleNamespace(value=kw.get("type", 0)); s.edited_at=kw.get("edited"); s.reference=kw.get("ref"); s.components=kw.get("components", []); s.reactions=kw.get("rx", []); s.mentions=kw.get("mentions", [])
        s.system_content=kw.get("sys", "")
png = io.BytesIO(); Image.new("RGB", (420, 220), (60, 90, 160)).save(png, "PNG"); png = png.getvalue()

bot_u = Who(10**17 + 1, "Template Engine", bot=True); opener = Who(10**17 + 2, "Sam"); staff = Who(10**17 + 3, "Edith"); evil = Who(10**17 + 4, "<b>evil</b><img src=x onerror=alert(9)>", av="javascript:alert(1)")
t0 = datetime(2026, 12, 20, 22, 50, tzinfo=timezone.utc)
welcome = discord.Embed(title="Ticket #0012 | Support", description="Hi <@%d>, thanks for opening ticket #0012." % opener.id, color=0x5b3df5)
welcome.add_field(name="Opened By", value=f"<@{opener.id}>\n`{opener.id}`", inline=True); welcome.add_field(name="Type", value="`Support`", inline=True)
welcome.add_field(name="Subject", value="`My order is missing`", inline=False); welcome.set_footer(text="Staff: use Claim to take this ticket.")
class Btn:
    type = discord.ComponentType.button
    def __init__(s, l, st): s.label=l; s.style=types.SimpleNamespace(value=st); s.disabled=False; s.emoji=None
class Row: children = [Btn("Claim", 3), Btn("Close Ticket", 4)]
m1 = Msg(bot_u, f"<@{opener.id}> <@&{10**17+50}>", t0, embeds=[welcome], components=[Row()])
m2 = Msg(opener, "hey, my order isn't showing up **help** :(\n```py\nprint('hi <b>')\n```", t0 + timedelta(minutes=1), atts=[Att("screenshot.png", "image/png", png), Att("logs.zip", "application/zip", b"x" * 5000)])
m3 = Msg(staff, "Hi! Looking now. See [the docs](https://example.com/docs?a=1&b=2) or https://example.com/x. ||spoiler|| `code` <:wave:123456789012345678>\n> quoted line\n# Big heading",
         t0 + timedelta(minutes=3), ref=types.SimpleNamespace(resolved=None), mentions=[opener])
m3.reference = types.SimpleNamespace(resolved=m2.__class__ and None)   # reply target is gone
m4 = Msg(staff, "Found it, it was stuck in the queue.", t0 + timedelta(minutes=4), edited=t0 + timedelta(minutes=5))
m5 = Msg(staff, "<:wave:123456789012345678>", t0 + timedelta(minutes=5), rx=[types.SimpleNamespace(emoji="👍", count=2)])
m6 = Msg(opener, "thank you!! <#%d> <@%d> @everyone" % (10**17 + 60, opener.id), t0 + timedelta(days=1, hours=3), mentions=[opener])
m7 = Msg(staff, "", t0 + timedelta(days=1, hours=3, minutes=1), type=6, sys="Edith pinned a message to this channel.")
m8 = Msg(evil, "<script>alert(1)</script> [x](javascript:alert(2)) <img src=x onerror=alert(3)> \"><svg onload=alert(4)> https://ok.example/path", t0 + timedelta(days=1, hours=4))
m9 = Msg(opener, "javascript:alert(5) and data:text/html,hi", t0 + timedelta(days=1, hours=4, minutes=1), embeds=[discord.Embed(title="<img src=x onerror=alert(6)>", description="[bad](javascript:alert(7))", url="javascript:alert(8)")])
msgs = [m1, m2, m3, m4, m5, m6, m7, m8, m9]

class Guild:
    id = 5; name = "Blueprint <Services>"; icon = None
    def get_member(s, i): return {opener.id: opener, staff.id: staff}.get(i)
    def get_role(s, i): return types.SimpleNamespace(name="Ticket Staff", color=discord.Color(0xe91e63)) if i == 10**17 + 50 else None
    def get_channel(s, i): return types.SimpleNamespace(name="rules") if i == 10**17 + 60 else None
class Chan: name = "support-0012-sam"; topic = "Ticket #0012 | Sam"; guild = Guild()
class Bot:
    def get_user(s, i): return None

async def main():
    url, token = await F.make_web_transcript(Bot(), Chan(), {"ticket_id": 12, "subject": "My order is missing"}, msgs, staff, "Solved")
    assert url == f"https://site.test/t/{token}" and len(token) >= 20, url
    return url, token
url, token = asyncio.run(main())
doc = K.db_transcripts.find_one({"_id": token})
assert doc["access"] == "link" and str(opener.id) in doc["viewers"] and str(staff.id) in doc["viewers"] and str(evil.id) in doc["viewers"], doc["viewers"]
assert str(bot_u.id) not in doc["viewers"], "bots are not viewers"
_old = F.ticket_cfg
F.ticket_cfg = lambda gid: {"transcript_private": True}
_u2, _t2 = asyncio.run(F.make_web_transcript(Bot(), Chan(), {"ticket_id": 13, "user_id": 4242, "claimed_by": 5151, "subject": "x"}, msgs, staff, "Solved"))
_d2 = K.db_transcripts.find_one({"_id": _t2}); assert _d2["access"] == "private" and "4242" in _d2["viewers"] and "5151" in _d2["viewers"], _d2["viewers"]
F.ticket_cfg = _old; K.db_transcripts.delete_one({"_id": _t2}); K.db_transcript_files.delete_many({"token": _t2})
print("bot stores access and viewers OK")
print("saved:", len(doc["msgs"]), "msgs;", "images stored:", K.db_transcript_files.count_documents({"token": token}), "; expires", doc["expire_at"].date())
assert doc["msgs"][1]["files"][0]["img"] == 0 and "img" not in doc["msgs"][1]["files"][1]       # picture mirrored, zip is not
assert doc["names"]["u"][str(opener.id)] == "Sam" and doc["names"]["r"][str(10**17+50)][0] == "Ticket Staff" and doc["names"]["c"][str(10**17+60)] == "rules"
assert doc["msgs"][6]["sys"].startswith("Edith pinned") and doc["msgs"][0]["btns"][0][0]["l"] == "Claim"

# website routes
app = K.app; app.testing = True; c = app.test_client()
r = c.get(f"/t/{token}"); assert r.status_code == 200 and b"transcript" in r.data, r.status_code
assert r.headers["X-Robots-Tag"].startswith("noindex") and "no-referrer" in r.headers["Referrer-Policy"]
assert b"Blueprint \\u003cServices\\u003e" in r.data and b"<script>alert(1)</script>" not in r.data     # data is escaped inside the page
assert c.get("/t/" + "a" * 30).status_code == 404 and c.get("/t/short").status_code == 404
f = c.get(f"/t/{token}/f/0"); assert f.status_code == 200 and f.mimetype == "image/png" and f.data == png and f.headers["X-Content-Type-Options"] == "nosniff"
assert c.get(f"/t/{token}/f/1").status_code == 404
K.db_transcript_files.insert_one({"_id": f"{token}:7", "token": token, "mime": "image/svg+xml", "data": b"<svg onload=alert(1)>"})
assert c.get(f"/t/{token}/f/7").status_code == 404                                                       # only real picture types are served
print("routes OK")
open(SP + "/transcript_token.txt", "w").write(token)

# serve it for Chrome
from werkzeug.serving import make_server
srv = make_server("127.0.0.1", 5077, app); threading.Thread(target=srv.serve_forever, daemon=True).start()
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1100, 820), "phone": (390, 800)}.items():
        pg = b.new_page(viewport={"width": w, "height": h}); dialogs = []; errors = []
        pg.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss())); pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("http://127.0.0.1", "data:")) else r.abort())
        pg.goto(f"http://127.0.0.1:5077/t/{token}"); pg.wait_for_timeout(700)
        pg.screenshot(path=f"{SP}/tr_{name}_1.png")
        pg.evaluate("document.getElementById('scroller').scrollTop = 99999"); pg.wait_for_timeout(300)
        pg.screenshot(path=f"{SP}/tr_{name}_2.png")
        bad = pg.evaluate("""() => ({scripts: document.querySelectorAll('#list script').length, onerr: document.querySelectorAll('#list [onerror], #list [onload]').length,
            jsLinks: [...document.querySelectorAll('a')].filter(a => /^\\s*(javascript|data):/i.test(a.getAttribute('href') || '')).length,
            evilNode: document.querySelectorAll('#list b').length, svgs: document.querySelectorAll('#list svg').length,
            imgs: [...document.querySelectorAll('#list img')].map(i => i.getAttribute('src')).filter(s => !/^(https:\\/\\/cdn\\.discordapp\\.com|\\/t\\/)/.test(s || '')),
            overflow: document.documentElement.scrollWidth > innerWidth, msgs: document.querySelectorAll('.msg').length, text: document.querySelector('.msg:nth-of-type(2)') ? 1 : 0})""")
        print(name, bad, "| dialogs:", dialogs, "| errors:", errors)
        assert not dialogs and not errors and bad["scripts"] == 0 and bad["onerr"] == 0 and bad["jsLinks"] == 0 and bad["svgs"] == 0 and not bad["overflow"], bad
        assert not bad["imgs"], bad["imgs"]
    b.close()
srv.shutdown()
print("TRANSCRIPT TESTS PASSED")

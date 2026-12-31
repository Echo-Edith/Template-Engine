import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock, time
import keep_alive as K
mc = mongomock.MongoClient().db; K.db_settings = mc["settings"]; K.db_transcripts = mc["t"]; K.db_transcript_files = mc["tf"]
K.app.testing = True
OWN = next(iter(K.OWNER_IDS)); TOK = "D" * 24
mc["t"].insert_one({"_id": TOK, "v": 1, "access": "private", "viewers": [], "guild": {"id": "9", "name": "Blueprint", "icon": ""}, "channel": {"name": "support-0012", "topic": "Ticket #0012"},
  "ticket": {"id": 12, "subject": "s"}, "closed_by": {"id": "7", "n": "Staff"}, "reason": "", "closed": time.time(), "count": 1, "truncated": False,
  "msgs": [{"id": "1", "au": {"id": "5", "n": "Sam", "av": "", "bot": False}, "t": "hello there", "ts": time.time()}], "names": {"u": {}, "r": {}, "c": {}}})
c = K.app.test_client()
with c.session_transaction() as s: s["user"] = {"id": OWN, "username": "o"}
html = c.get(f"/t/{TOK}").data.decode()
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch()
    for name, w, h in (("desk", 1280, 700), ("phone", 390, 800)):
        pg = b.new_page(viewport={"width": w, "height": h}); dialogs = []
        pg.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        pg.set_content(html); pg.wait_for_timeout(300)
        assert pg.locator("header.top form.del button").count() == 1
        box = pg.locator("header.top form.del button").bounding_box(); assert box and box["x"] + box["width"] <= w, box
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        pg.click("header.top form.del button"); pg.wait_for_timeout(150)
        assert dialogs and "Delete this saved transcript" in dialogs[0], dialogs
        pg.screenshot(path=f"{OUT}/del_{name}.png"); print(name, "OK", dialogs[0][:40])
    b.close()

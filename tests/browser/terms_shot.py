import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os, pathlib
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "t"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import mongomock, keep_alive as K
K.db_settings = mongomock.MongoClient().db["s"]
K.db_settings.update_one({"_id": "tos"}, {"$set": {"version": 3, "at": 1766400000.0}}, upsert=True)
html = K.app.test_client().get("/terms").get_data(as_text=True)
f = pathlib.Path(os.environ.get("SP", "/tmp")) / "terms.html"
SP = OUT; (SP / "terms.html").write_text(html)
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    b = pw.chromium.launch(args=["--no-sandbox"])
    for name, (w, h) in {"desktop": (1280, 900), "phone": (390, 844), "small": (320, 568)}.items():
        pg = b.new_page(viewport={"width": w, "height": h}); pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith("file:") else r.abort())
        pg.goto("file://" + str(SP / "terms.html")); pg.wait_for_timeout(300)
        side = pg.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
        print(name, "sideways:", side, "| sub:", pg.inner_text(".sub")); assert not side
        pg.screenshot(path=str(SP / f"terms_{name}.png"), full_page=(name != "desktop"))

import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
src = open(str(HERE / "rules_shot.py")).read().split("res = {}")[0]
exec(src)
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for premium in (False, True):
        for name, (w, h) in {"desktop": (1280, 900), "phone": (390, 844)}.items():
            pg = b.new_page(viewport={"width": w, "height": h}); errs = []
            pg.on("pageerror", lambda e: errs.append(str(e))); pg.route("**/*", handler)
            import pathlib as _pl; _f = _pl.Path(page_for(False, True)[7:]); _f.write_text(_f.read_text().replace('const DISCORD_CLIENT_ID = "".trim();', 'const DISCORD_CLIENT_ID = "123456789012345678".trim();'))
            pg.goto("file://" + str(_f)); pg.wait_for_timeout(300)
            if premium: pg.evaluate("document.getElementById('bot-notice-close-btn').classList.add('btn-premium')")
            pg.evaluate("proceedToGenerator()"); pg.wait_for_timeout(400)
            btn = pg.locator("#bot-notice-close-btn")
            st = lambda: pg.evaluate("(() => { const e = document.getElementById('bot-notice-close-btn'), s = getComputedStyle(e); return {dis: e.disabled, bg: s.backgroundColor, img: s.backgroundImage, color: s.color, cursor: s.cursor, op: s.opacity, txt: e.textContent.trim()}; })()")
            a = st(); print(("premium " if premium else "standard"), name, "WAIT:", a)
            assert a["dis"] and a["txt"].startswith("Continue in") and a["img"] == "none" and a["cursor"] == "not-allowed" and float(a["op"]) < 1
            pg.screenshot(path=str(SP / f"botbtn_{'p' if premium else 's'}_{name}_wait.png"))
            pg.evaluate("closeBotNoticeModal()"); assert pg.is_visible("#bot-notice-modal"), "must not close while waiting"
            pg.wait_for_timeout(5400)
            a2 = st(); print("   READY:", a2)
            assert not a2["dis"] and a2["txt"] == "I added the bot, continue" and a2["cursor"] != "not-allowed" and a2["bg"] != a["bg"]
            pg.screenshot(path=str(SP / f"botbtn_{'p' if premium else 's'}_{name}_ready.png"))
            btn.click(); pg.wait_for_timeout(300); assert not pg.is_visible("#bot-notice-modal") and pg.evaluate("document.body.dataset.page") == "page-generator"
            assert not errs or all("wait" in e for e in errs), errs
print("BUTTON OK")

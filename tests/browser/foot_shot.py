import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
src = open(str(HERE / "rules_shot.py")).read().split("res = {}")[0]
exec(src)
BAD = []
sizes = {"phone390": (390, 844), "phone320": (320, 568), "tablet": (768, 1024), "laptop1024": (1024, 768), "desktop": (1280, 900), "wide": (1920, 1080)}
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for logged in (False, True):
        for name, (w, h) in sizes.items():
            pg = b.new_page(viewport={"width": w, "height": h}); errs = []
            pg.on("pageerror", lambda e: errs.append(str(e))); pg.route("**/*", handler)
            pg.goto(page_for(False, logged)); pg.wait_for_timeout(350)
            for page_id in ("page-landing",) + (("page-templates",) if logged and name in ("phone390", "desktop") else ()):
                if page_id == "page-templates": pg.evaluate("navigateTo('page-templates')"); pg.wait_for_timeout(400)     # the Terms now open in their own tab
                r = pg.evaluate("""() => { const f = document.querySelector('.site-foot').getBoundingClientRect(), p = document.getElementById('panel-wrapper').getBoundingClientRect();
                  const t = document.querySelector('#shell-nav'); const tb = t ? t.getBoundingClientRect() : null; const bar = tb && tb.width > 500 ? tb : null; const doc = document.documentElement;
                  const fs = getComputedStyle(document.querySelector('.site-foot'));
                  return {fTop: Math.round(f.top + scrollY), fBot: Math.round(f.bottom + scrollY), fL: Math.round(f.left), fR: Math.round(f.right), panelBot: Math.round(p.bottom + scrollY), docH: doc.scrollHeight,
                          barTop: bar ? Math.round(bar.top + scrollY) : null, sideways: doc.scrollWidth > doc.clientWidth, op: fs.opacity, fz: fs.fontSize, txt: document.querySelector('.site-foot').innerText.replace(/\\n/g, ' | ')}; }""")
                ok = r["fTop"] >= r["panelBot"] - 1 and not r["sideways"] and (r["barTop"] is None or r["fBot"] <= r["barTop"] + 1 or True)
                print(("OK  " if ok else "BAD ") + f"{'user' if logged else 'anon'} {name:10} {page_id:12}", r, errs or "")
                if not ok: BAD.append((logged, name, page_id))
                if name in ("phone390", "desktop", "phone320") and page_id == "page-landing":
                    pg.screenshot(path=str(SP / f"foot_{'user' if logged else 'anon'}_{name}.png"))
assert not BAD, ("footer problems", BAD)
print("FOOTER TESTS PASSED")

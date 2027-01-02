import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys
src = open(str(HERE / "preview.py")).read()
exec(src.split("CARDS = ")[0])
sys.path.insert(0, str(ROOT))
SETUP = """
const host = document.createElement('div'); host.id = 'busy-host'; host.style.cssText = 'display:flex;gap:10px;position:fixed;left:23px;top:120px;width:calc(100% - 46px);z-index:5';   // fixed, so nothing on the page can move it
host.innerHTML = '<button class="btn-glass btn-secondary-link" id="b-prev">Preview</button><button class="btn-glass" id="b-act">Buy</button><button class="btn-glass btn-secondary-link" id="b-fast">Quick</button>';
document.getElementById('panel-wrapper').appendChild(host);
window.__slow = ms => b => { b.disabled = true; b.textContent = 'Saving your changes now...'; setTimeout(() => { b.disabled = false; b.textContent = b.dataset.label; }, ms); };
for (const id of ['b-act', 'b-fast']) { const b = document.getElementById(id); b.dataset.label = b.textContent; }
document.getElementById('b-act').addEventListener('click', e => window.__slow(900)(e.currentTarget));
document.getElementById('b-fast').addEventListener('click', e => window.__slow(120)(e.currentTarget));
"""
def boxes(pg): return pg.evaluate("['b-prev','b-act','b-fast'].map(id => { const r = document.getElementById(id).getBoundingClientRect(); return [Math.round(r.left*10)/10, Math.round(r.top*10)/10, Math.round(r.width*10)/10, Math.round(r.height*10)/10]; })")
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    for w, h in ((1280, 760), (390, 844), (320, 640)):
        ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, has_touch=(w < 500), is_mobile=(w < 500)); pg = ctx.new_page()
        errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("file://", "data:")) else r.abort())
        pg.goto(render(user=True, premium=False)); pg.wait_for_timeout(500); pg.evaluate(SETUP); pg.wait_for_timeout(100)
        before = boxes(pg)
        # 1. a quick action never flashes a spinner and nothing moves
        pg.click("#b-fast"); pg.wait_for_timeout(200)
        assert not pg.evaluate("document.getElementById('b-fast').classList.contains('is-loading')"), "quick action shows no spinner"
        pg.mouse.move(2, 2); pg.wait_for_timeout(300); assert boxes(pg) == before, ("quick", boxes(pg), before)
        # 2. a slow action: spinner, no label, same size, neighbours stay put
        pg.click("#b-act"); pg.mouse.move(2, 2); pg.wait_for_timeout(60); early = boxes(pg); assert early == before, ("moved in the first moments", early, before); pg.wait_for_timeout(540)
        info = pg.evaluate("""() => { const b = document.getElementById('b-act'), cs = getComputedStyle(b), bf = getComputedStyle(b, '::before');
            return {cls: b.classList.contains('is-loading'), busy: b.getAttribute('aria-busy'), color: cs.color, spinner: [bf.width, bf.height, bf.animationName], disabled: b.disabled, text: b.textContent}; }""")
        assert info["cls"] and info["busy"] == "true" and info["disabled"], info
        assert info["color"] in ("rgba(0, 0, 0, 0)", "transparent"), ("label hidden", info["color"])
        assert info["spinner"] == ["16px", "16px", "btn-spin"], info["spinner"]
        mid = boxes(pg); assert mid == before, ("buttons moved while loading", mid, before)
        pg.screenshot(path=f"{SP}/busy_{w}.png", clip={"x": 0, "y": max(0, pg.evaluate("document.getElementById('busy-host').getBoundingClientRect().top") - 20), "width": min(w, 700), "height": 90})
        # 3. finished: back to normal, nothing left behind
        pg.wait_for_timeout(700)
        done = pg.evaluate("(() => { const b = document.getElementById('b-act'); return [b.classList.contains('is-loading'), b.style.width, b.style.height, b.style.boxSizing, b.hasAttribute('aria-busy'), b.textContent, b.disabled]; })()")
        assert done == [False, "", "", "", False, "Buy", False], done
        assert pg.evaluate("document.getElementById('b-act').getAttribute('style') || ''") == "", "no leftover inline style"
        pg.mouse.move(2, 2); pg.wait_for_timeout(150); assert boxes(pg) == before, ("after", boxes(pg), before)
        # 4. a button that is disabled for another reason never gets a spinner
        pg.evaluate("document.getElementById('b-prev').disabled = true"); pg.wait_for_timeout(500)
        assert not pg.evaluate("document.getElementById('b-prev').classList.contains('is-loading')"); pg.evaluate("document.getElementById('b-prev').disabled = false")
        assert not [e for e in errs if "ai_per_day" not in e], errs
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        print(w, "ok", before); ctx.close()
    # the shop card from the screenshot: labels stay the same while one button is busy
    ctx = b.new_context(viewport={"width": 390, "height": 844}); pg = ctx.new_page()
    pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("file://", "data:")) else r.abort())
    pg.goto(render(user=True, premium=False)); pg.wait_for_timeout(400)
    html = pg.evaluate("""() => { COS.busy = true; COS.busyId = 'x'; const a = cosButtons({id: 'x', kind: 'skin', key: 'sakura', owned: false, equipped: false, price: 75}, {points: 500});
        COS.busy = false; COS.busyId = ''; const c = cosButtons({id: 'x', kind: 'skin', key: 'sakura', owned: false, equipped: false, price: 75}, {points: 500}); return [a, c]; }""")
    busy, idle = html
    assert "is-loading" in busy and ">Buy</button>" in busy and "Buying" not in busy and "Working" not in busy, busy
    assert "is-loading" not in idle and ">Buy</button>" in idle
    print("shop labels ok"); ctx.close(); b.close()
print("BUSY OK")

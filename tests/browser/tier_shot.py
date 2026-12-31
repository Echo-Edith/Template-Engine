import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, json, pathlib
src = open(str(HERE / "preview.py")).read()
exec(src.split("CARDS = ")[0])
sys.path.insert(0, str(ROOT))
CASES = {"owner": dict(premium=False, tier="owner"), "staff": dict(premium=True, tier="staff"), "premium": dict(premium=True, tier=""), "standard": dict(premium=False, tier="")}
def rgb(s): return tuple(int(x) for x in s[s.index("(") + 1:s.index(")")].split(",")[:3])
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    out = {}
    for name, kw in CASES.items():
        for dev, (w, h) in {"desktop": (1280, 760), "phone": (390, 800)}.items():
            ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, has_touch=(w < 500), is_mobile=(w < 500)); pg = ctx.new_page()
            pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("file://", "data:")) else r.abort())
            pg.goto(render(user=True, **kw)); pg.wait_for_timeout(500)
            info = pg.evaluate("""() => { const q = s => document.querySelector(s); const cs = (e, p) => e ? getComputedStyle(e)[p] : null;
              return {tier: document.documentElement.dataset.tier, badge: q('.premium-badge') ? q('.premium-badge').innerText.trim() : null, badgeBg: cs(q('.premium-badge'), 'backgroundColor'),
                btnBg: cs(q('#verify-continue-btn'), 'backgroundImage'), panelBorder: cs(q('#panel-wrapper'), 'boxShadow'), cardBorder: cs(q('.user-auth-card'), 'borderLeftColor'),
                avatarBorder: cs(q('.user-avatar'), 'borderTopColor')} }""")
            out[(name, dev)] = info
            if dev == "phone": pg.locator(".user-auth-card").screenshot(path=f"{SP}/tier_{name}_card.png")
            pg.screenshot(path=f"{SP}/tier_{name}_{dev}.png")
            assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (name, dev, "sideways")
            ctx.close()
    b.close()
for (name, dev), i in out.items():
    if dev == "desktop": print(name, i["tier"] or "-", "|", i["badge"], "|", i["badgeBg"], "|", i["cardBorder"])
for name in ("owner", "staff"):
    for dev in ("desktop", "phone"):
        i = out[(name, dev)]
        assert i["tier"] == name and i["badge"].upper() == name.upper(), i
        assert rgb(i["badgeBg"]) == (185, 162, 240), ("badge is lavender", i["badgeBg"])
        assert "214, 200, 251" in i["btnBg"] and "231, 201, 120" not in i["btnBg"], ("button is lavender, not gold", i["btnBg"])
        assert rgb(i["cardBorder"]) == (185, 162, 240) and rgb(i["avatarBorder"]) == (185, 162, 240), i
p = out[("premium", "desktop")]; assert p["badge"] == "TE PREMIUM" and rgb(p["badgeBg"]) == (217, 180, 90) and "231, 201, 120" in p["btnBg"] and not p["tier"], p
s = out[("standard", "desktop")]; assert s["badge"] is None and "231, 201, 120" not in s["btnBg"] and "214, 200, 251" not in s["btnBg"], s
print("TIER LOOK OK")

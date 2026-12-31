import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, re, pathlib
REPO = str(ROOT)

sys.path.insert(0, REPO)
import designs, shop_items
from jinja2 import Environment, FileSystemLoader
from playwright.sync_api import sync_playwright

FA = "/usr/local/lib/python3.13/site-packages/fontawesomefree/static/fontawesomefree/css/all.min.css"
GEIST = SP / "assets/node_modules/geist/dist/fonts/geist-sans"
MONO = SP / "assets/node_modules/geist/dist/fonts/geist-mono"

def font_faces():
    out = []
    for w, f in ((400, "Regular"), (500, "Medium"), (600, "SemiBold"), (700, "Bold")):
        out.append(f'@font-face{{font-family:"Geist";font-weight:{w};src:url("file://{GEIST}/Geist-{f}.woff2") format("woff2");}}')
    return "<style>" + "".join(out) + "</style>"

def render(user=True, premium=False, owner=False, skin="", theme="blueprint"):
    env = Environment(loader=FileSystemLoader(REPO + "/templates"))
    html = env.get_template("index.html").render(
        user={"id": "1", "username": "Edith", "avatar": "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='38' height='38'><rect width='38' height='38' fill='%23555'/></svg>"} if user else None,
        is_premium=premium, is_owner=owner, site_theme=theme, design="charcoal", design_css=designs.css("charcoal"),
        designs=designs.catalog(), brand_short="TE", skin=skin, skin_css=shop_items.skin_css() + "\n" + shop_items.name_color_css(),
        free_mode=False, pending_share="", discord_client_id="", subscription_price=299, roblox_user=None, roblox_store_url="#")
    html = re.sub(r'<link rel="preconnect"[^>]*>\s*', "", html)
    html = re.sub(r'<link rel="stylesheet" href="https://fonts.googleapis.com[^>]*>', font_faces(), html)
    html = html.replace("https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css", "file://" + FA)
    p = SP / "preview.html"
    p.write_text(html, encoding="utf-8")
    return "file://" + str(p)

CARDS = "".join(f'<div class="tpl-card"><div class="tpl-emoji">{e}</div><div class="tpl-name">{n}</div><div class="tpl-desc">{d}</div><div class="tpl-meta">4 categories, 18 channels</div><button class="btn-glass">Use this</button></div>'
                for e, n, d in (("🎮", "Gaming community", "Lobbies, voice rooms and events."), ("💼", "Business team", "Departments, projects and support."), ("🎨", "Creator hub", "Showcase, feedback and commissions.")))
WZ = '<div class="wz-q">What is your server about?</div><div class="wz-hint">Pick the closest match. You can change everything later.</div><div class="wz-opts">' + "".join(
    f'<button class="wz-opt{" on" if i == 1 else ""}"><span class="wz-ic">{e}</span>{n}<small>{s}</small></button>' for i, (e, n, s) in enumerate((("🎮", "Gaming", "Lobbies and voice"), ("💼", "Business", "Teams and support"), ("📚", "Study", "Rooms and notes"), ("🎵", "Music", "Listening and sharing")))) + "</div>"

def shot(page, name, full=False):
    page.screenshot(path=str(SP / f"{name}.png"), full_page=full)


SIZES = [("phone-320", 320, 568), ("phone-375", 375, 667), ("phone-390", 390, 844), ("phone-430", 430, 932), ("tablet-768", 768, 1024),
         ("landscape-844x390", 844, 390), ("laptop-1024", 1024, 768), ("desktop-1440", 1440, 900), ("wide-1920", 1920, 1080)]
PAGES = ["page-landing", "page-templates", "page-history", "page-points", "page-inbox", "page-wizard", "page-generator", "page-layout", "page-permissions", "page-roles-editor", "page-final", "page-owner"]
MEASURE = """() => {
  const nav = document.getElementById('shell-nav'), pw = document.getElementById('panel-wrapper');
  const r = pw.getBoundingClientRect(), n = nav.getBoundingClientRect();
  const bottomBar = n.top > 100;
  const areaTop = 0, areaBottom = bottomBar ? n.top : innerHeight;
  const labels = [...nav.querySelectorAll('button')].filter(b => b.offsetParent).map(b => ({t: b.textContent.trim(), clip: b.scrollWidth > b.clientWidth + 1}));
  return {sw: document.documentElement.scrollWidth, iw: innerWidth, top: Math.round(r.top - areaTop), bottom: Math.round(areaBottom - r.bottom), pw: Math.round(r.width), pl: Math.round(r.left), pr: Math.round(innerWidth - r.right), bar: bottomBar, clipped: labels.filter(l => l.clip).map(l => l.t), tall: r.height > areaBottom - areaTop}
}"""
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    url = render(premium=True, owner=True)
    bad = []
    for name, w, h in SIZES:
        pg = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
        pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("file://", "data:")) else r.abort())
        pg.goto(url); pg.wait_for_timeout(400)
        m = pg.evaluate(MEASURE)
        print(f"{name:18} landing: card {m['pw']}px wide, gap above {m['top']} / below {m['bottom']}, side gaps {m['pl']}/{m['pr']}, tabbar={m['bar']}, clipped labels={m['clipped']}")
        shot(pg, f"r_{name}")
        for pid in PAGES:
            pg.evaluate(f"navigateTo('{pid}')"); pg.wait_for_timeout(120)
            sw = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
            if sw > 0: bad.append((name, pid, sw))
        pg.close()
    b.close()
print("\nPAGES THAT SCROLL SIDEWAYS:", bad if bad else "none")

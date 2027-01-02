import os as _os, pathlib as _pl, shutil as _sh
import sys, re, pathlib
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this file
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # generated pages and screenshots (ignored by git)
SP = OUT
REPO = str(ROOT)
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
sys.path.insert(0, REPO)
import designs, shop_items
from jinja2 import Environment, FileSystemLoader
from playwright.sync_api import sync_playwright

# Optional files that only make the screenshots prettier. Without them the page uses the browser's default fonts and icons.
try:
    import fontawesomefree as _fa
    FA = str(_pl.Path(_fa.__file__).parent / "static/fontawesomefree/css/all.min.css")
except Exception:
    FA = None
GEIST = _pl.Path(_os.environ.get("GEIST_DIR", OUT / "assets/node_modules/geist/dist/fonts/geist-sans"))
MONO = GEIST.parent / "geist-mono"

def font_faces():
    if not GEIST.exists():
        return ""
    out = []
    for w, f in ((400, "Regular"), (500, "Medium"), (600, "SemiBold"), (700, "Bold")):
        out.append(f'@font-face{{font-family:"Geist";font-weight:{w};src:url("file://{GEIST}/Geist-{f}.woff2") format("woff2");}}')
    return "<style>" + "".join(out) + "</style>"

def render(user=True, premium=False, owner=False, skin="", theme="blueprint", tier="", support_url="", logo_url=""):
    env = Environment(loader=FileSystemLoader(REPO + "/templates"))
    html = env.get_template("index.html").render(
        user={"id": "1", "username": "Edith", "avatar": "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='38' height='38'><rect width='38' height='38' fill='%23555'/></svg>"} if user else None,
        is_premium=premium, tier=tier, themed=bool(premium or tier), is_owner=owner, site_theme=theme, design="charcoal", design_css=designs.css("charcoal"),
        designs=designs.catalog(), brand_short="TE", skin=skin, skin_css=shop_items.skin_css() + "\n" + shop_items.name_color_css(),
        free_mode=False, support_url=support_url, logo_url=logo_url, pending_share="", discord_client_id="", subscription_price=299, roblox_user=None, roblox_store_url="#")
    html = re.sub(r'<link rel="preconnect"[^>]*>\s*', "", html)
    html = re.sub(r'<link rel="stylesheet" href="https://fonts.googleapis.com[^>]*>', font_faces(), html)
    if FA and _pl.Path(FA).exists():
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

with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    def new(w, h, url):
        pg = b.new_page(viewport={"width": w, "height": h})
        pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith("file://") or r.request.url.startswith("data:") else r.abort())
        pg.goto(url); pg.wait_for_timeout(500)
        return pg

    url = render()
    pg = new(1280, 760, url)
    shot(pg, "1_home")
    pg.hover("#verify-continue-btn"); pg.wait_for_timeout(200); shot(pg, "2_home_hover")
    print("home has .on:", pg.evaluate("document.querySelector('#shell-nav button.on')?.dataset.go"))
    pg.click("button[data-go=page-templates]"); pg.wait_for_timeout(600)
    pg.evaluate(f"document.getElementById('template-grid').innerHTML = `{CARDS}`")
    pg.hover(".tpl-card:nth-child(2)"); pg.wait_for_timeout(200)
    shot(pg, "3_templates", full=True)
    pg.evaluate("navigateTo('page-wizard')")
    pg.evaluate(f"document.getElementById('wz-card').innerHTML = `{WZ}`")
    pg.wait_for_timeout(200); shot(pg, "4_wizard")
    pg.close()

    pg = new(1280, 760, render(premium=True, skin="sunset"))
    shot(pg, "5_premium_sunset_skin"); pg.close()

    probe = "(() => { const c = e => getComputedStyle(e); const r = document.documentElement; return {body: c(document.body).backgroundColor, panel: c(document.getElementById('panel-wrapper')).backgroundColor, accent: c(r).getPropertyValue('--accent-purple').trim(), btn: c(document.getElementById('verify-continue-btn')).backgroundColor, deco: [...document.querySelectorAll('.season-deco')].some(e => c(e).display !== 'none')}; })()"
    for th in ("blueprint", "halloween", "winter", "christmas", "light", "dark"):
        pg = new(1280, 760, render(premium=False, theme=th))
        print(th.ljust(10), pg.evaluate(probe)); pg.close()
    pg = new(1280, 760, render(premium=False, theme="light"))
    shot(pg, "6_light_theme_ignored"); pg.close()

    pg = new(390, 800, render())
    shot(pg, "7_mobile"); pg.close()

    pg = new(1000, 640, render(user=False))
    shot(pg, "8_logged_out"); pg.close()
    b.close()
print("done")

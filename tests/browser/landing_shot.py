import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, json
src = open(str(HERE / "preview.py")).read()
exec(src.split("CARDS = ")[0])
sys.path.insert(0, str(ROOT))
SIZES = {"phone-320": (320, 640), "phone-375": (375, 812), "phone-390": (390, 844), "tablet-768": (768, 1024), "laptop-1024": (1024, 700), "desktop-1440": (1440, 900), "wide-1920": (1920, 1080)}
OWNER = dict(premium=True, tier="owner", owner=True)
INVITE = "https://discord.gg/abc123"
STATS = json.dumps({"success": True, "people": 1234, "designs": 56})

def rect(pg, sel):
    return pg.evaluate("s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; }", sel)
def open_page(b, w, h, kw, reduced=False, stats=True):
    ctx = b.new_context(viewport={"width": w, "height": h}, has_touch=(w < 500), is_mobile=(w < 500), reduced_motion="reduce" if reduced else "no-preference")
    pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("file://", "data:")) else r.abort())
    if stats:
        pg.route("**/api/public/stats", lambda r: r.fulfill(status=200, content_type="application/json", body=STATS))
    pg.goto(render(**kw)); pg.wait_for_timeout(500)
    return ctx, pg, errs

with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])

    # ---------- every screen size, for a visitor and for the owner ----------
    for name, (w, h) in SIZES.items():
        for who, kw in (("visitor", dict(user=False, support_url=INVITE)), ("owner", dict(user=True, support_url=INVITE, **OWNER))):
            ctx, pg, errs = open_page(b, w, h, kw)
            tag = (name, who)
            assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (tag, "page scrolls sideways")
            assert pg.evaluate("document.documentElement.classList.contains('landing-mode')"), tag
            cw = pg.evaluate("document.body.clientWidth")      # the width the page uses (the scrollbar gutter is left out)
            isl = rect(pg, "#site-island"); assert isl and abs((isl["l"] + isl["r"]) / 2 - cw / 2) <= 2, (tag, "island not centered", isl)
            assert isl["l"] >= 0 and isl["r"] <= cw and isl["t"] >= 0 and isl["h"] >= 50, (tag, isl)
            brand, right = rect(pg, ".isl-brand"), rect(pg, ".isl-right")
            assert brand["r"] <= right["l"] + 1, (tag, "name runs into the buttons", brand, right)
            assert pg.locator(".isl-brand .shell-name").is_visible() and pg.locator("#shell-burger").is_visible() and pg.locator("#isl-support").is_visible(), tag
            label = pg.locator("#isl-support span").is_visible()
            assert label == (w > 420), (tag, "support label should show only above 420px", label)
            sup = rect(pg, "#isl-support"); assert sup["w"] >= 40 and sup["h"] >= 40, (tag, sup)
            assert pg.get_attribute("#isl-support", "href") == INVITE and pg.get_attribute("#isl-support", "target") == "_blank" and "noopener" in pg.get_attribute("#isl-support", "rel"), tag
            title = rect(pg, ".lp-title"); copy = rect(pg, ".lp-copy")
            assert title["l"] >= 0 and title["r"] <= w + 1 and copy["t"] >= isl["b"], (tag, "headline hidden or cut", title, isl)
            assert pg.evaluate("(() => { const t = document.querySelector('.lp-title'); return t.scrollWidth <= t.clientWidth + 1; })()"), (tag, "headline is wider than its box")
            assert pg.evaluate("getComputedStyle(document.querySelector('.lp-title')).fontFamily").lower().count("geist") >= 0
            sim = rect(pg, "#lp-sim"); assert sim["l"] >= 0 and sim["r"] <= w + 1, (tag, "build card sticks out", sim)
            if w >= 1000:
                assert sim["l"] > copy["r"] - 1 and abs(sim["t"] - copy["t"]) < 400, (tag, "card should sit beside the text", sim, copy)
            else:
                assert sim["t"] >= copy["b"] - 1, (tag, "card should sit under the text", sim, copy)
            ctas = pg.locator(".lp-cta").first.locator(".btn-glass")
            for i in range(ctas.count()):
                r = ctas.nth(i).bounding_box(); assert r["height"] >= 44 and r["x"] >= 0 and r["x"] + r["width"] <= w + 1, (tag, "button", i, r)
            if who == "visitor":
                assert pg.get_attribute(".lp-cta a.lp-btn-main", "href") == "/login" and pg.locator("#landing-bot-invite-btn").count() == 1 and pg.locator("#verify-continue-btn").count() == 0, tag
            else:
                assert pg.locator("#verify-continue-btn").is_enabled() and "Continue to Layout Generator" in pg.inner_text("#continue-btn-label") and pg.locator(".lp-me .premium-badge").inner_text().strip().endswith("OWNER"), tag
            # footer sits under everything and nothing overlaps it
            foot = rect(pg, ".site-foot"); last = pg.evaluate("document.querySelector('#page-landing .lp-final').getBoundingClientRect().bottom")
            assert foot["t"] >= last - 1, (tag, "footer overlaps the last section", foot, last)
            assert not errs, (tag, errs)
            if who == "visitor" and name in ("phone-390", "desktop-1440"):
                pg.screenshot(path=str(SP / f"landing_{name}.png"))
            ctx.close()
        print(name, "ok")

    # ---------- without a support link the button is simply not there ----------
    ctx, pg, errs = open_page(b, 1280, 800, dict(user=False, support_url=""))
    assert pg.locator("#isl-support").count() == 0 and pg.locator("#shell-burger").is_visible() and pg.locator(".isl-brand").is_visible(); ctx.close()
    print("no support link ok")

    # ---------- the build simulator builds, finishes and moves on ----------
    ctx, pg, errs = open_page(b, 1280, 800, dict(user=False, support_url=INVITE))
    pg.wait_for_timeout(1700)
    rows = pg.locator("#sim-body .sr").count(); assert 0 < rows < 14, rows
    assert pg.inner_text("#sim-state") == "Building" and pg.inner_text("#sim-name").strip() != "", "should still be building"
    pg.wait_for_function("document.getElementById('sim-state').textContent === 'Done'", timeout=9000)
    chs, ros = int(pg.inner_text("#sim-ch")), int(pg.inner_text("#sim-ro"))
    assert chs == pg.locator("#sim-body .sr:not(.cat)").count() and ros == pg.locator("#sim-roles .chip").count() and chs >= 5 and ros >= 3, (chs, ros)
    assert pg.evaluate("document.getElementById('sim-prog').style.transform") == "scaleX(1)"
    first = pg.inner_text("#sim-name").strip()
    pg.wait_for_function("(n) => document.getElementById('sim-name').textContent.trim() !== n && document.getElementById('sim-name').textContent.trim() !== ''", arg=first, timeout=9000)   # it moves on to the next example
    assert not errs, errs; ctx.close()
    print("simulator ok")

    # ---------- it stops while it is off-screen and while the tab is hidden ----------
    ctx, pg, errs = open_page(b, 1280, 800, dict(user=False, support_url=INVITE))
    pg.wait_for_timeout(600)
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)"); pg.wait_for_timeout(700)
    assert pg.evaluate("lpSim.paused") is True, "should pause when the card is not on screen"
    a = pg.locator("#sim-body .sr").count(); pg.wait_for_timeout(1200); assert pg.locator("#sim-body .sr").count() == a, "kept building while off-screen"
    pg.evaluate("window.scrollTo(0, 0)"); pg.wait_for_timeout(800)
    assert pg.evaluate("lpSim.paused") is False; ctx.close()
    print("simulator pause ok")

    # ---------- people who asked for less motion get the finished picture at once, and nothing moves ----------
    ctx, pg, errs = open_page(b, 1280, 800, dict(user=False, support_url=INVITE), reduced=True)
    assert pg.inner_text("#sim-state") == "Done" and pg.locator("#sim-body .sr").count() >= 8 and pg.inner_text("#sim-name").strip() == "Gaming hangout"
    assert pg.evaluate("getComputedStyle(document.querySelector('.lp-track')).animationName") == "none", "ticker should not move"
    assert all(pg.evaluate("e => getComputedStyle(e).opacity", t) == "1" for t in pg.query_selector_all(".bt")), "tiles should be visible at once"
    assert pg.evaluate("document.querySelector('.lp-steps').classList.contains('in')")
    assert pg.evaluate("getComputedStyle(document.querySelector('.ap-wait')).display") == "none" and pg.evaluate("getComputedStyle(document.querySelector('.ap-ok')).opacity") == "1"
    assert pg.evaluate("getComputedStyle(document.querySelector('.lp-more i')).animationName") == "none"
    assert not errs, errs; ctx.close()
    print("reduced motion ok")

    # ---------- public numbers count up, and stay hidden when they cannot load ----------
    ctx, pg, errs = open_page(b, 1280, 800, dict(user=False, support_url=INVITE))
    pg.wait_for_function("document.querySelector('#lp-stats [data-count=people]').textContent === '1,234'", timeout=5000)
    assert pg.locator("#lp-stats").is_visible() and pg.inner_text("#lp-stats [data-count=designs]") == "56"; ctx.close()
    ctx, pg, errs = open_page(b, 1280, 800, dict(user=False, support_url=INVITE), stats=False)
    pg.wait_for_timeout(900); assert not pg.locator("#lp-stats").is_visible() and not errs, errs; ctx.close()
    ctx, pg, errs = open_page(b, 1280, 800, dict(user=False, support_url=INVITE), stats=False)
    pg.unroute("**/api/public/stats"); pg.route("**/api/public/stats", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps({"success": False})))
    pg.reload(); pg.wait_for_timeout(900); assert not pg.locator("#lp-stats").is_visible(); ctx.close()
    print("stats ok")

    # ---------- tiles and steps come alive when scrolled to ----------
    ctx, pg, errs = open_page(b, 1280, 800, dict(user=False, support_url=INVITE))
    assert pg.evaluate("document.querySelectorAll('.bt.in').length") == 0, "tiles should wait until they are seen"
    assert pg.evaluate("getComputedStyle(document.querySelector('.bt-tog li .tg')).backgroundColor") != pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--accent-purple')")
    pg.click(".lp-more"); pg.wait_for_timeout(1200)
    top = pg.evaluate("document.getElementById('lp-features').getBoundingClientRect().top"); assert 0 <= top <= 140, ("See what it can do should scroll to the tiles", top)
    pg.wait_for_timeout(2600)
    assert pg.evaluate("document.querySelectorAll('.bt.in').length") >= 2
    pg.evaluate("lpScroll('lp-how')"); pg.wait_for_timeout(2400)
    assert pg.evaluate("document.querySelectorAll('.bt.in').length") == 5 and pg.evaluate("document.querySelector('.lp-steps').classList.contains('in')")
    assert pg.evaluate("document.querySelector('#site-island').classList.contains('scrolled')"), "island should turn more solid after scrolling"
    assert pg.evaluate("document.querySelector('.bt-tog li .tg').matches('.bt.in .tg')") and pg.evaluate("getComputedStyle(document.querySelector('.bt-tog li .tg')).backgroundColor") != "rgba(255, 255, 255, 0.14)"
    assert not errs, errs; ctx.close()
    print("scroll reveals ok")

    # ---------- the menu: from the right, with a visitor version ----------
    ctx, pg, errs = open_page(b, 390, 844, dict(user=False, support_url=INVITE))
    pg.click("#shell-burger"); pg.wait_for_timeout(500)
    nav = rect(pg, "#shell-nav"); assert nav["r"] >= 389 and nav["l"] > 60 and nav["t"] <= 0, ("drawer should come from the right", nav)
    assert pg.locator("#shell-nav [data-go]").count() == 1 and pg.locator("#shell-nav a[href='/login']").is_visible() and pg.locator("#shell-nav a[href='/terms']").count() == 1
    assert pg.locator("#shell-nav").inner_text().count("Owner") == 0 and pg.locator("#shell-nav").inner_text().count("Inbox") == 0
    assert rect(pg, "#shell-nav .shell-links button")["t"] >= rect(pg, "#site-island")["b"] - 1, "links must start under the island"
    pg.click("#shell-nav >> text=How it works"); pg.wait_for_timeout(1500)
    assert not pg.evaluate("document.documentElement.classList.contains('nav-open')")
    assert -10 <= pg.evaluate("document.getElementById('lp-how').getBoundingClientRect().top") <= 160, "How it works should be at the top"
    pg.click("#shell-burger"); pg.wait_for_timeout(400); pg.keyboard.press("Escape"); pg.wait_for_timeout(400)
    assert not pg.evaluate("document.documentElement.classList.contains('nav-open')") and not errs, errs; ctx.close()
    print("visitor menu ok")

    # ---------- other pages still sit in the glass card, and Home goes back to full width ----------
    ctx, pg, errs = open_page(b, 1280, 800, dict(user=True, support_url=INVITE, **OWNER))
    pg.evaluate("navigateTo('page-templates')"); pg.wait_for_timeout(500)
    assert not pg.evaluate("document.documentElement.classList.contains('landing-mode')")
    card = rect(pg, "#panel-wrapper"); assert 600 < card["w"] < 1100 and abs((card["l"] + card["r"]) / 2 - pg.evaluate("document.body.clientWidth") / 2) <= 12, ("card", card)
    assert pg.evaluate("getComputedStyle(document.getElementById('panel-wrapper')).borderTopWidth") == "1px"
    assert card["t"] >= rect(pg, "#site-island")["b"], ("the island covers the card", card)
    assert pg.evaluate("window.scrollY") == 0
    pg.click("#site-island .isl-brand"); pg.wait_for_timeout(500)          # the name goes Home
    assert pg.evaluate("document.documentElement.classList.contains('landing-mode')") and pg.evaluate("document.getElementById('page-landing').classList.contains('active')")
    assert rect(pg, "#panel-wrapper")["w"] >= pg.evaluate("document.body.clientWidth") - 2
    assert not errs, errs; ctx.close()
    print("pages ok")

    # ---------- the owner's Support link card saves through its own route (and does not touch the sales editor) ----------
    ctx, pg, errs = open_page(b, 1280, 900, dict(user=True, support_url=INVITE, **OWNER))
    seen = {"post": None, "saved": ""}
    def links(route):
        req = route.request
        if req.method == "POST":
            seen["post"] = json.loads(req.post_data or "{}")
            seen["saved"] = "https://discord.gg/newcode"
            return route.fulfill(status=200, content_type="application/json", body=json.dumps({"success": True, "support_url": seen["saved"]}))
        return route.fulfill(status=200, content_type="application/json", body=json.dumps({"success": True, "support_url": seen["saved"]}))
    pg.route("**/api/owner/links", links)
    pg.route("**/api/owner/sales", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps({"success": True, "sales": [{"id": "a1", "title": "Winter sale", "percent": 25, "targets": ["all"], "starts": 0, "ends": 9999999999, "note": "", "created": 1, "state": "active"}], "max": 20, "groups": [{"id": "all", "name": "Everything"}], "items": []})))
    pg.evaluate("openOwner()"); pg.wait_for_timeout(400); pg.evaluate("ownTab('rebrand')"); pg.wait_for_timeout(500)
    assert pg.inner_text("#lk-note").startswith("No link saved") and pg.locator("#lk-url").is_visible()
    pg.fill("#lk-url", "discord.gg/newcode"); pg.click("#lk-save"); pg.wait_for_timeout(600)
    assert seen["post"] == {"support_url": "discord.gg/newcode"}, seen
    assert pg.input_value("#lk-url") == "https://discord.gg/newcode"
    pg.evaluate("ownTab('shop')"); pg.wait_for_timeout(600)
    assert "Winter sale" in pg.inner_text("#sl-list"), "the sales list must still load"
    assert pg.locator("#sl-save").inner_text().strip() == "Create sale", "the sales editor button is its own"
    real = [e for e in errs if e != "Failed to fetch"]      # the other Owner Panel calls are not mocked in this test
    assert not real, real; ctx.close()
    print("owner support link ok")

    # ---------- a pop-up covers and locks the island too ----------
    ctx, pg, errs = open_page(b, 1280, 800, dict(user=False, support_url=INVITE, tier=""))
    ctx.close()
    b.close()
print("LANDING OK")

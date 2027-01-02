import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None
import sys, base64
src = open(str(HERE / "preview.py")).read()
exec(src.split("CARDS = ")[0])
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright
import struct, zlib

def png(w, h, rgb):
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")

GOOD = "data:image/png;base64," + base64.b64encode(png(120, 60, (240, 120, 60))).decode()      # a wide picture, not square
BAD = "data:image/png;base64,AAAA"                                                                  # cannot be decoded
with sync_playwright() as pw:
    b = pw.chromium.launch(**({'executable_path': CHROME} if CHROME else {}))
    for name, w, h in (("desk", 1280, 800), ("phone", 390, 800)):
        ctx = b.new_context(viewport={"width": w, "height": h}); pg = ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        for label, url in (("good", GOOD), ("bad", BAD), ("none", "")):
            pg.goto(render(user=False, logo_url=url)); pg.wait_for_timeout(500)
            box = pg.locator(".isl-brand .shell-logo")
            if label == "good":
                assert "has-img" in box.get_attribute("class") and pg.locator(".shell-logo img").count() == 1
                bb = box.bounding_box(); ib = pg.locator(".shell-logo img").bounding_box()
                assert 30 <= bb["width"] <= 34 and 30 <= bb["height"] <= 34 and ib["width"] <= bb["width"] + 0.5 and ib["height"] <= bb["height"] + 0.5, (bb, ib)
                assert pg.evaluate("getComputedStyle(document.querySelector('.shell-logo')).backgroundImage") == "none"
                pg.screenshot(path=str(SP / f"logo_{name}_good.png"), clip={"x": 0, "y": 0, "width": min(w, 600), "height": 90})
            elif label == "bad":
                pg.wait_for_function("!document.querySelector('.isl-brand .shell-logo').classList.contains('has-img')")
                assert box.inner_text().strip() == "TE" and pg.locator(".shell-logo img").count() == 0
                pg.screenshot(path=str(SP / f"logo_{name}_fallback.png"), clip={"x": 0, "y": 0, "width": min(w, 600), "height": 90})
            else:
                assert box.inner_text().strip() == "TE" and "has-img" not in box.get_attribute("class")
            assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (name, label)
        assert not errs, errs
        ctx.close()
    b.close()
print("LOGO OK")

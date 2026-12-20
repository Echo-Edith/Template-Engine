"""Website designs. A design changes the layout, the shapes, the fonts and the colors of the whole website.

Each design is one CSS file in the folder `designs/` (the file name is the design key). To add a design: add the CSS file
and one line to DESIGNS below. The bot (/settings), the website and the Owner Panel all read this list.

Right now there is one design: Charcoal.
"""
import os

DESIGNS = {
    "charcoal": {"name": "Charcoal", "desc": "Sleek and dark: graphite surfaces, thin lines, and a bright highlight on whatever you click.", "icon": "fa-circle-half-stroke"},
}
DEFAULT_DESIGN = "charcoal"
_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "designs")
_CACHE = {}


def valid(key) -> bool:
    return isinstance(key, str) and key in DESIGNS


def pick(*keys) -> str:
    """The first valid key (for example the personal choice, then the owner default), else the default design."""
    for key in keys:
        if valid(key):
            return key
    return DEFAULT_DESIGN


def css(key: str) -> str:
    """The CSS of one design (an unknown key gets the default design)."""
    key = key if valid(key) else DEFAULT_DESIGN
    if key not in _CACHE:
        try:
            with open(os.path.join(_DIR, f"{key}.css"), encoding="utf-8") as f:
                _CACHE[key] = f.read()
        except OSError as e:
            print(f"[Design CSS Error] {key}: {e}")
            return ""
    return _CACHE[key]


def catalog() -> list:
    return [{"key": k, **v} for k, v in DESIGNS.items()]

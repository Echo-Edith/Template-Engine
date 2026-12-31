import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys, os
sys.path.insert(0, str(ROOT)); os.chdir(str(ROOT))
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
import keep_alive as K
q = {"waiting": 0, "oldest_wait": 0}
def w(h, month_gb=None): return K._health_warnings(True, 10, h, month_gb, 0, q)
assert w({"bw": {"mb": 1500.0, "pct": 29.3, "lvl": 0, "src": 1, "gb": 5.0}}) == []
x = w({"bw": {"mb": 3800.0, "pct": 74.2, "lvl": 1, "src": 1, "gb": 5.0}})
assert len(x) == 1 and x[0]["level"] == "warn" and "3.71 GB" in x[0]["text"] and "nothing is slowed" in x[0]["text"], x
x = w({"bw": {"mb": 4500.0, "pct": 88.0, "lvl": 2, "src": 1, "gb": 5.0}})
assert x[0]["level"] == "bad" and "saver" in x[0]["text"] and "4 times slower" in x[0]["text"], x
x = w({"bw": {"mb": 4900.0, "pct": 95.8, "lvl": 3, "src": 1, "gb": 5.0}})
assert x[0]["level"] == "bad" and "critical" in x[0]["text"] and "12 times" in x[0]["text"], x
# the measured number wins over the projection, so there is only one traffic warning
x = w({"bw": {"mb": 4500.0, "pct": 88.0, "lvl": 2, "src": 1, "gb": 5.0}}, month_gb=4.9); assert len(x) == 1
# an older bot without the measurement still gets the projection warning
x = w({}, month_gb=4.2); assert len(x) == 1 and "At this speed" in x[0]["text"]
assert w({"bw": "garbage"}, month_gb=1.0) == [] and w({"bw": {"lvl": "x"}}) == [] and w({"bw": {"lvl": 2, "mb": "bad"}}) == []
print("HEALTH WARNINGS TESTS PASSED")

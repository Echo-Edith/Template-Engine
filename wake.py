"""A tiny signed "wake up" message from the website to the bot.

Without it the bot finds new website jobs by looking in the database every few seconds. With it the website
knocks on the bot's door right after it queues a job, and the bot looks at once. Nothing is polled more often:
the knock is a few hundred bytes coming IN to the bot (Render only counts what goes OUT), the answer is two bytes,
and the old slow looking stays as the fallback if a knock gets lost.

Set the same WAKE_SECRET (any long random text) on the website and on the bot, and BOT_URL (the bot's public
address, e.g. https://your-bot.onrender.com) on the website. If one is missing the feature is simply off.
"""
import hashlib
import hmac
import os
import time
import urllib.request

WINDOW = 60          # seconds a knock stays valid
MIN_GAP = 0.4        # the bot ignores knocks closer together than this


def secret() -> str:
    return os.environ.get("WAKE_SECRET", "").strip()


def sign(ts: str, key: str) -> str:
    return hmac.new(key.encode("utf-8"), f"{ts}.wake".encode("utf-8"), hashlib.sha256).hexdigest()


def verify(ts: str, sig: str, key: str, now: float = None) -> bool:
    if not key or not ts or not sig:
        return False
    try:
        age = abs((now if now is not None else time.time()) - float(ts))
    except (TypeError, ValueError):
        return False
    if age > WINDOW:
        return False
    return hmac.compare_digest(sign(ts, key), sig)


def poke(url: str = None, key: str = None, timeout: float = 1.0) -> bool:
    """Website side. Never raises and never waits long: a lost knock only means the bot finds the job a few seconds later."""
    url = (url or os.environ.get("BOT_URL", "")).strip().rstrip("/")
    key = key or secret()
    if not url or not key or not url.startswith(("http://", "https://")):
        return False
    ts = str(int(time.time()))
    req = urllib.request.Request(url + "/wake", data=b"", method="POST",
                                 headers={"X-Wake-Ts": ts, "X-Wake-Sig": sign(ts, key)})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False

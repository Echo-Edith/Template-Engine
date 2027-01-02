"""Public site links the owner can edit (the Discord support server) and the cached public numbers.

Kept apart from keep_alive.py so the rules are small and testable: a support link is only ever a
Discord invite on discord.gg / discord.com/invite, never any other address, and the stats never
throw (a failing database simply hides the numbers on the page).
"""
import os
import re
import time

DOC_ID = "site_links"
_INVITE = re.compile(
    r"^https://(?:www\.)?(?:discord\.gg/|discord(?:app)?\.com/invite/)([A-Za-z0-9-]{2,32})/?$"
)
_STATS_TTL = 600           # seconds a counted number is reused
_stats = {"at": 0.0, "data": None}


def clean_support_url(raw):
    """Return (url, error). An empty value is allowed and means 'no support button'."""
    raw = str(raw or "").strip()
    if not raw:
        return "", None
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw.lstrip("/")
    raw = re.sub(r"^http://", "https://", raw)
    m = _INVITE.match(raw)
    if not m:
        return "", "Use a Discord invite like https://discord.gg/yourcode."
    return "https://discord.gg/" + m.group(1), None


def get_support_url(db_settings):
    """The saved link, else the DISCORD_SERVER_INVITE setting, else '' (the button is then hidden)."""
    saved = ""
    if db_settings is not None:
        try:
            saved = (db_settings.find_one({"_id": DOC_ID}) or {}).get("support_url", "") or ""
        except Exception as e:
            print(f"[Site Links Error] {e}")
    url, err = clean_support_url(saved)
    if url and not err:
        return url
    url, err = clean_support_url(os.getenv("DISCORD_SERVER_INVITE", ""))
    return url if not err else ""


def save_support_url(db_settings, raw):
    url, err = clean_support_url(raw)
    if err:
        return None, err
    if db_settings is None:
        return None, "The database is not connected."
    db_settings.update_one({"_id": DOC_ID}, {"$set": {"support_url": url}}, upsert=True)
    return url, None


def public_stats(db_web_users, db_designs, now=None):
    """{'people': n, 'designs': n} counted at most every 10 minutes, or None when unavailable."""
    t = time.time() if now is None else now
    if _stats["data"] is not None and t - _stats["at"] < _STATS_TTL:
        return _stats["data"]
    try:
        if db_web_users is None or db_designs is None:
            return _stats["data"]
        data = {
            "people": int(db_web_users.estimated_document_count()),
            "designs": int(db_designs.estimated_document_count()),
        }
    except Exception as e:
        print(f"[Public Stats Error] {e}")
        return _stats["data"]        # the last good numbers, or None
    _stats["at"], _stats["data"] = t, data
    return data


def reset_stats_cache():
    _stats["at"], _stats["data"] = 0.0, None

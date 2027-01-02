"""The website logo. The owner sets the LOGO variable to an image link (a Discord attachment).

Discord attachment links stop working after a while (the ex= part of the link is an expiry time), so the
site fetches the picture once, keeps a copy in the database and serves it itself. After that the link is never
used again for the same picture, and the logo keeps working when the link has expired. A different picture
(a different path) is fetched again. If nothing is set, or the picture cannot be read, the site shows the text mark.
"""
import hashlib
import time
from urllib.parse import urlsplit

ALLOWED_HOSTS = ("cdn.discordapp.com", "media.discordapp.net")
MAX_BYTES = 1_500_000
DOC_ID = "site_logo"
_MEM = {"fp": "", "data": b"", "kind": "", "tried": 0.0}
RETRY_AFTER = 300                                  # seconds before a failed fetch is tried again


def clean_logo_url(raw) -> str:
    """The link if it is an https Discord image link, otherwise an empty string."""
    raw = str(raw or "").strip().strip('"').strip("'")
    if not raw or len(raw) > 2000:
        return ""
    try:
        u = urlsplit(raw)
    except ValueError:
        return ""
    if u.scheme != "https" or (u.hostname or "") not in ALLOWED_HOSTS or u.username or u.password or (u.port not in (None, 443)):
        return ""
    if not u.path.startswith("/attachments/") and not u.path.startswith("/ephemeral-attachments/") and not u.path.startswith("/external/"):
        return ""
    return raw


def fingerprint(url: str) -> str:
    """Identifies the picture by its path, not by the signature, so a re-signed link to the same file is the same picture."""
    u = urlsplit(url)
    return hashlib.sha256(f"{u.hostname}{u.path}".encode()).hexdigest()[:16]


def sniff(data: bytes) -> str:
    """The real image type from the first bytes. SVG and anything else is refused (an SVG can carry scripts)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def fetch(url: str) -> bytes:
    """Downloads the picture: https Discord hosts only, no redirects, small, a few seconds at most."""
    import requests
    r = requests.get(url, timeout=6, stream=True, allow_redirects=False, headers={"User-Agent": "TemplateEngine/1.0 (+site logo)"})
    try:
        if r.status_code != 200:
            raise ValueError(f"Discord answered {r.status_code}")
        out = b""
        for chunk in r.iter_content(65536):
            out += chunk
            if len(out) > MAX_BYTES:
                raise ValueError("the picture is bigger than 1.5 MB")
        return out
    finally:
        r.close()


def get_logo(db_settings, url: str, fetcher=None, now=time.time):
    """(bytes, content type, fingerprint) for the picture at this link, or None. Reads the saved copy first."""
    fetcher = fetcher or fetch
    url = clean_logo_url(url)
    if not url:
        return None
    fp = fingerprint(url)
    if _MEM["fp"] == fp and _MEM["data"]:
        return _MEM["data"], _MEM["kind"], fp
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": DOC_ID}) or {}
            if doc.get("fp") == fp and doc.get("data"):
                data = bytes(doc["data"])
                _MEM.update(fp=fp, data=data, kind=sniff(data) or str(doc.get("kind") or ""), tried=0.0)
                return data, _MEM["kind"], fp
        except Exception as e:
            print(f"[Logo Read Error] {e}")
    if _MEM["fp"] == fp and now() - _MEM["tried"] < RETRY_AFTER:
        return None                                # failed a moment ago: do not ask Discord on every page view
    _MEM.update(fp=fp, data=b"", kind="", tried=now())
    try:
        data = fetcher(url)
    except Exception as e:
        print(f"[Logo Fetch Error] {type(e).__name__}: {str(e)[:160]}")
        return None
    kind = sniff(data)
    if not kind:
        print("[Logo Fetch Error] the link is not a PNG, JPEG, GIF or WebP picture")
        return None
    _MEM.update(fp=fp, data=data, kind=kind, tried=0.0)
    if db_settings is not None:
        try:
            db_settings.update_one({"_id": DOC_ID}, {"$set": {"fp": fp, "data": data, "kind": kind, "saved_at": now()}}, upsert=True)
        except Exception as e:
            print(f"[Logo Save Error] {e}")
    return data, kind, fp


def reset_cache():
    _MEM.update(fp="", data=b"", kind="", tried=0.0)

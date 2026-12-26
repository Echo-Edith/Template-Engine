"""Rules for the server auto mod: media-only channels and smart slowmode.
Pure functions with no Discord or database code, so the bot (cogs/guard.py), the dashboard code (cogs/features.py) and the tests all use the same checks."""
import re

MEDIA_KINDS = ("image", "video", "audio", "file", "sticker", "link")
MEDIA_KIND_NAMES = {"image": "Images and GIFs", "video": "Videos", "audio": "Audio", "file": "Other files", "sticker": "Stickers", "link": "Any link"}
DEFAULT_KINDS = ("image", "video")
MAX_MEDIA_RULES = 25
MAX_EXEMPT_ROLES = 10
MAX_SLOW_RULES = 25

# Discord only accepts these slowmode values (seconds)
SLOW_STEPS = (0, 1, 2, 3, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 14400, 21600)

_URL = re.compile(r"https?://[^\s<>]+", re.I)
_EXT = {
    "image": ("png", "jpg", "jpeg", "gif", "webp", "bmp", "avif", "apng", "heic"),
    "video": ("mp4", "webm", "mov", "mkv", "avi", "m4v"),
    "audio": ("mp3", "ogg", "wav", "flac", "m4a", "opus", "aac"),
}
_EXT_KIND = {e: k for k, exts in _EXT.items() for e in exts}
# pages that are always a GIF even without a file ending
_GIF_HOSTS = ("tenor.com", "giphy.com", "gfycat.com")


def _int_id(v):
    try:
        n = int(str(v).strip())
    except (TypeError, ValueError):
        return 0
    return n if 10 ** 15 <= n < 10 ** 21 else 0


def _bool(v, default):
    return default if v is None else bool(v)


def clean_media_rule(raw):
    """A safe media-only rule, or None when the entry is not usable."""
    if not isinstance(raw, dict):
        return None
    cid = _int_id(raw.get("channel_id"))
    if not cid:
        return None
    kinds = []
    for k in raw.get("kinds") or DEFAULT_KINDS:
        k = str(k)
        if k in MEDIA_KINDS and k not in kinds:
            kinds.append(k)
    if not kinds:
        kinds = list(DEFAULT_KINDS)
    roles = []
    for r in raw.get("exempt_roles") or []:
        rid = _int_id(r)
        if rid and rid not in roles:
            roles.append(rid)
    return {"channel_id": cid, "kinds": kinds, "caption": _bool(raw.get("caption"), True), "notice": _bool(raw.get("notice"), True),
            "exempt_roles": roles[:MAX_EXEMPT_ROLES], "exempt_mods": _bool(raw.get("exempt_mods"), True), "enabled": _bool(raw.get("enabled"), True)}


def clean_media_rules(raw_list):
    """One rule per channel (the first one wins), at most MAX_MEDIA_RULES."""
    out, seen = [], set()
    for raw in raw_list if isinstance(raw_list, list) else []:
        rule = clean_media_rule(raw)
        if rule and rule["channel_id"] not in seen:
            seen.add(rule["channel_id"])
            out.append(rule)
        if len(out) >= MAX_MEDIA_RULES:
            break
    return out


def _attachment_kind(content_type, filename) -> str:
    ct = str(content_type or "").lower()
    if ct.startswith("image/"):
        return "image"
    if ct.startswith("video/"):
        return "video"
    if ct.startswith("audio/"):
        return "audio"
    ext = str(filename or "").rsplit(".", 1)[-1].lower() if "." in str(filename or "") else ""
    return _EXT_KIND.get(ext, "file")


def _url_kind(url: str) -> str:
    """What a pasted link is: a picture, GIF, video or sound by its address, otherwise just a link."""
    m = re.match(r"https?://([^/?#]+)([^?#]*)", url, re.I)
    if not m:
        return "link"
    host, path = m.group(1).lower().split("@")[-1].split(":")[0], m.group(2).lower()
    ext = path.rsplit(".", 1)[-1] if "." in path.rsplit("/", 1)[-1] else ""
    if ext in _EXT_KIND:
        return _EXT_KIND[ext]
    if any(host == h or host.endswith("." + h) for h in _GIF_HOSTS):
        return "image"
    return "link"


def message_parts(content, attachments, sticker_count, embeds):
    """(kinds, text) of a message.
    attachments: [(content_type, filename)]; embeds: [embed type text]. kinds is the set of media kinds in it,
    text is what the person typed besides links."""
    kinds = set()
    for ct, name in attachments or []:
        kinds.add(_attachment_kind(ct, name))
    if sticker_count:
        kinds.add("sticker")
    for et in embeds or []:
        et = str(et or "").lower()
        if et in ("image", "gifv"):
            kinds.add("image")
        elif et == "video":
            kinds.add("video")
    content = str(content or "")
    for url in _URL.findall(content):
        kinds.add(_url_kind(url))
        kinds.add("link")
    # an address of a picture counts as a picture and as a link; only a plain page needs the "link" kind
    text = _URL.sub(" ", content).strip()
    return kinds, text


def media_violation(rule: dict, kinds, text) -> str:
    """Why a message breaks the rule, or an empty string when it is fine."""
    ok = set(kinds) & set(rule["kinds"])          # "link" is in kinds for every address, but only counts when the rule allows any link
    if not ok:
        if not kinds and not text:
            return "empty"                          # nothing to judge (for example an unsupported message type)
        return "no_media"
    if text and not rule.get("caption", True):
        return "text_not_allowed"
    return ""


def rule_notice(rule: dict, reason: str) -> str:
    names = ", ".join(MEDIA_KIND_NAMES[k].lower() for k in rule["kinds"])
    if reason == "text_not_allowed":
        return f"This channel is for {names} only, with no text."
    return f"This channel is for {names} only. Your message was removed."


# ----- smart slowmode -----
def snap_step(seconds: int) -> int:
    """The closest value Discord accepts."""
    seconds = max(0, min(21600, int(seconds)))
    return min(SLOW_STEPS, key=lambda s: (abs(s - seconds), s))


def clean_slow_rule(raw):
    if not isinstance(raw, dict):
        return None
    cid = _int_id(raw.get("channel_id"))
    if not cid:
        return None
    try:
        mn = snap_step(raw.get("min", 0))
        mx = snap_step(raw.get("max", 120))
        low = int(raw.get("low", 8))
        high = int(raw.get("high", 40))
        orig = snap_step(raw.get("orig", 0))
    except (TypeError, ValueError):
        return None
    if mx < mn:
        mn, mx = mx, mn
    if not (1 <= low <= 600 and 2 <= high <= 1200):
        return None
    if high <= low:
        high = min(1200, low + 1)
        if high <= low:
            return None
    return {"channel_id": cid, "min": mn, "max": mx, "low": low, "high": high, "orig": orig, "enabled": _bool(raw.get("enabled"), True)}


def clean_slow_rules(raw_list):
    out, seen = [], set()
    for raw in raw_list if isinstance(raw_list, list) else []:
        rule = clean_slow_rule(raw)
        if rule and rule["channel_id"] not in seen:
            seen.add(rule["channel_id"])
            out.append(rule)
        if len(out) >= MAX_SLOW_RULES:
            break
    return out


def target_slowmode(rule: dict, per_minute: float) -> int:
    """The slowmode that fits this chat speed: the minimum when the chat is calm, the maximum when it is flooded,
    and a step in between when it is somewhere in the middle."""
    mn, mx, low, high = rule["min"], rule["max"], rule["low"], rule["high"]
    if per_minute <= low:
        return mn
    if per_minute >= high:
        return mx
    frac = (per_minute - low) / float(high - low)
    return snap_step(mn + (mx - mn) * frac)


class SlowState:
    """What the bot remembers about one channel between checks (in memory only)."""
    __slots__ = ("cur", "lower_since", "edits", "blocked_until")

    def __init__(self, cur: int = 0):
        self.cur = cur
        self.lower_since = 0.0
        self.edits = []
        self.blocked_until = 0.0


EDIT_LIMIT = 2            # Discord allows 2 channel edits per 10 minutes
EDIT_WINDOW = 600.0
LOWER_AFTER = 60.0        # the chat must stay calmer this long before the slowmode goes down


def decide_slowmode(rule: dict, state: SlowState, per_minute: float, now: float):
    """The slowmode to set now, or None to leave it. Goes up at once, comes down only after the chat stayed calmer for LOWER_AFTER seconds,
    and never uses more than EDIT_LIMIT channel edits per EDIT_WINDOW."""
    want = target_slowmode(rule, per_minute)
    state.edits = [t for t in state.edits if now - t < EDIT_WINDOW]
    if want == state.cur:
        state.lower_since = 0.0
        return None
    if want < state.cur:
        if not state.lower_since:
            state.lower_since = now
            return None
        if now - state.lower_since < LOWER_AFTER:
            return None
    if len(state.edits) >= EDIT_LIMIT or now < state.blocked_until:
        return None
    return want


def note_edit(state: SlowState, value: int, now: float):
    state.cur = value
    state.lower_since = 0.0
    state.edits.append(now)


# ----- anti-raid (one server only, see cogs/antiraid.py) -----
from collections import deque

RAID_DEFAULTS = {"enabled": False, "join_count": 5, "join_window": 10, "young_days": 7, "young_count": 3, "young_window": 60,
                 "alert_channel_id": 0, "alert_role_id": 0, "skip_channel_ids": [], "auto_unlock_minutes": 30}
MAX_SKIP_CHANNELS = 30


def _num(v, default, lo, hi):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def clean_raid_config(raw, base=None):
    """A safe anti-raid config. Missing or broken values fall back to `base` (or the defaults)."""
    base = dict(RAID_DEFAULTS, **(base or {}))
    raw = raw if isinstance(raw, dict) else {}
    out = {
        "enabled": bool(raw["enabled"]) if "enabled" in raw else bool(base["enabled"]),
        "join_count": _num(raw.get("join_count", base["join_count"]), base["join_count"], 2, 50),
        "join_window": _num(raw.get("join_window", base["join_window"]), base["join_window"], 2, 300),
        "young_days": _num(raw.get("young_days", base["young_days"]), base["young_days"], 1, 365),
        "young_count": _num(raw.get("young_count", base["young_count"]), base["young_count"], 2, 50),
        "young_window": _num(raw.get("young_window", base["young_window"]), base["young_window"], 5, 600),
        "auto_unlock_minutes": _num(raw.get("auto_unlock_minutes", base["auto_unlock_minutes"]), base["auto_unlock_minutes"], 0, 1440),
    }
    for key in ("alert_channel_id", "alert_role_id"):
        out[key] = _int_id(raw[key]) if key in raw else int(base[key] or 0)
    if "skip_channel_ids" in raw:
        src = raw["skip_channel_ids"]
        if isinstance(src, str):
            src = src.replace(";", ",").split(",")
    else:
        src = base["skip_channel_ids"]
    skip = []
    for x in src if isinstance(src, (list, tuple)) else []:
        cid = _int_id(x)
        if cid and cid not in skip:
            skip.append(cid)
    out["skip_channel_ids"] = skip[:MAX_SKIP_CHANNELS]
    return out


class RaidWatch:
    """Counts recent joins in memory. note() says why the server should lock, or None."""

    def __init__(self):
        self.joins = deque(maxlen=500)      # (time, young, label)

    def clear(self):
        self.joins.clear()

    def note(self, cfg: dict, now: float, age_days: float, label: str):
        self.joins.append((now, age_days < cfg["young_days"], label))
        horizon = max(cfg["join_window"], cfg["young_window"])
        while self.joins and now - self.joins[0][0] > horizon:
            self.joins.popleft()
        recent = [j for j in self.joins if now - j[0] <= cfg["join_window"]]
        if len(recent) >= cfg["join_count"]:
            return "mass", recent
        young = [j for j in self.joins if j[1] and now - j[0] <= cfg["young_window"]]
        if len(young) >= cfg["young_count"]:
            return "young", young
        return None


def raid_reason(kind: str, cfg: dict, hits) -> str:
    if kind == "mass":
        return f"{len(hits)} people joined within {cfg['join_window']} seconds (the limit is {cfg['join_count']})."
    return f"{len(hits)} accounts younger than {cfg['young_days']} days joined within {cfg['young_window']} seconds (the limit is {cfg['young_count']})."

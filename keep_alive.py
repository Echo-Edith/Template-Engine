import os
import secrets
from datetime import datetime, timezone, timedelta
import json
import re
import hashlib
import hmac
import asyncio
import requests
from flask import Flask, render_template, request, jsonify, session, redirect, url_for, abort, render_template_string, g, make_response, Response
from pymongo import MongoClient

# Import ai_brain module
import ai_brain
import shop_items
import brand
import sitelinks
import sitelogo
import wake
import partners
import designs
import uuid
from typing import Optional

app = Flask(__name__)
app.secret_key = os.environ.get("SESSION_SECRET", "").strip()
if not app.secret_key:
    # No hard-coded secret (anyone could forge logins with it). Set SESSION_SECRET in production.
    # Without it, use a key made from the Discord client secret, so logins survive restarts and serverless cold starts.
    _base = os.environ.get("DISCORD_CLIENT_SECRET", "").strip()
    if _base:
        import hashlib
        app.secret_key = hashlib.sha256(("te-session|" + _base).encode()).hexdigest()
        print("[Warning] SESSION_SECRET is not set. Using a key made from DISCORD_CLIENT_SECRET.")
    else:
        print("[Warning] SESSION_SECRET is not set. Using a random key: logins reset on every restart.")
        app.secret_key = secrets.token_hex(32)

# Stay logged in: the login cookie lasts 30 days (it is refreshed every visit)
from datetime import timedelta as _td
app.permanent_session_lifetime = _td(days=30)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("DISCORD_REDIRECT_URI", "").strip().startswith("https://"),
)

DISCORD_CLIENT_ID = os.environ.get("DISCORD_CLIENT_ID", "").strip()
DISCORD_CLIENT_SECRET = os.environ.get("DISCORD_CLIENT_SECRET", "").strip()
DISCORD_REDIRECT_URI = os.environ.get("DISCORD_REDIRECT_URI", "").strip()

PREMIUM_DESIGN_CHANNEL_ID = "1563544108696477802"
NON_PREMIUM_DESIGN_CHANNEL_ID = "1563524101522464900"
DISCORD_BOT_TOKEN = (os.environ.get("DISCORD_BOT_TOKEN") or os.environ.get("BOT_TOKEN") or "").strip()

MONGO_URI = os.getenv("MONGO_URI")
db_premium = None
db_users = None
db_settings = None
db_designs = None
db_shop = None
db_web_users = None
db_inbox = None
db_promos = None
db_import_requests = None
db_shop_requests = None
LOCAL_IMPORTS = {}
db_sec_counters = None
db_sec_log = None
db_sec_blocks = None
db_sec_alerts = None
db_owner_jobs = None
db_updates = None
db_transcripts = None
db_transcript_files = None
LOCAL_WEB_USERS = {}
LOCAL_INBOX = []
db_tos_accept = None   # filled in below when there is a database
PS = None               # the partnership collections (partners.py), filled in below when there is a database
_TOS_LOCAL_RECORDS = {"versions": {}, "accepts": []}   # used only when there is no database
LOCAL_DESIGNS = []  # used only when there is no database

if MONGO_URI:
    try:
        mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000, socketTimeoutMS=20000)
        try:
            db = mongo_client.get_default_database()
        except Exception:
            db = mongo_client.get_database("static_studio_db")
        db_premium = db["premium_users"]
        db_users = db["persistent_users"]
        db_transcripts = db["ticket_transcripts"]
        db_transcript_files = db["ticket_transcript_files"]
        db_settings = db["settings"]
        brand.configure(db_settings, auto=True)      # the website reads the brand from the database (cached for 5 seconds)
        db_designs = db["web_designs"]
        db_shop = db["shop_items"]
        db_web_users = db["web_users"]
        db_inbox = db["web_inbox"]
        db_promos = db["promo_codes"]
        db_import_requests = db["import_requests"]
        db_shop_requests = db["shop_requests"]
        db_sec_counters = db["security_counters"]
        db_sec_log = db["security_log"]
        db_sec_blocks = db["security_blocks"]
        db_sec_alerts = db["security_alerts"]
        try:
            db_sec_counters.create_index("exp", expireAfterSeconds=0)
            db_sec_log.create_index([("at", -1)])
        except Exception as _e:
            print(f"[Security Index Error] {_e}")
        db_owner_jobs = db["owner_jobs"]
        db_updates = db["site_updates"]
        db_tos_accept = db["tos_acceptances"]
        try:
            db_tos_accept.create_index([("user_id", 1), ("version", -1)])
            db_tos_accept.create_index([("version", 1)])
        except Exception as _e:
            print(f"[ToS Index Error] {_e}")
        try:
            PS = partners.store_from(db)
            partners.ensure_indexes(PS)
        except Exception as _e:
            print(f"[Partnership Index Error] {_e}")
    except Exception as e:
        print(f"[MongoDB Warning in Flask] {e}")


SITE_THEMES = {"blueprint", "winter", "halloween", "christmas", "spring", "summer", "stpatrick"}


def get_free_mode() -> bool:
    """True while the owner has turned the build price off with /price off in the bot (same database)."""
    if db_settings is not None:
        try:
            return bool((db_settings.find_one({"_id": "free_mode"}) or {}).get("on", False))
        except Exception as e:
            print(f"[Free Mode Read Error] {e}")
    return False


def get_site_theme() -> str:
    """Theme chosen with the bot's /theme command (same database). Falls back to the default."""
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": "website_theme"}) or {}
            if doc.get("theme") in SITE_THEMES:
                return doc["theme"]
        except Exception as e:
            print(f"[Theme Read Error] {e}")
    return "blueprint"


# Permanent staff always have premium (same list as the bot's HARDCODED_STAFF)
HARDCODED_STAFF = {"1219266886143967245"}


_TIER_CACHE = {}


def user_tier(discord_id) -> str:
    """"owner", "staff" or "" (neither). Owners come from the owner list, staff are the people set as staff in the Owner Panel
    (plus the permanent staff). Looked at again every 15 seconds at most, because the page asks every few seconds."""
    uid = str(discord_id or "")
    if not uid or uid == "0":
        return ""
    if uid in OWNER_IDS:
        return "owner"
    if uid in HARDCODED_STAFF:
        return "staff"
    now = datetime.now().timestamp()
    hit = _TIER_CACHE.get(uid)
    if hit and hit[1] > now:
        return hit[0]
    tier = ""
    if db_premium is not None:
        try:
            if db_premium.find_one({"discord_id": uid, "staff": True}, {"_id": 1}):
                tier = "staff"
        except Exception as e:
            print(f"[Tier Check Error] {e}")
    if len(_TIER_CACHE) > 2000:
        _TIER_CACHE.clear()
    _TIER_CACHE[uid] = (tier, now + 15)
    return tier


def is_user_premium(discord_id: str) -> bool:
    if not discord_id or discord_id == "0":
        return False
    if str(discord_id) in HARDCODED_STAFF:
        return True
    if db_premium is not None:
        try:
            doc = db_premium.find_one({"discord_id": str(discord_id)})
            if doc:
                raw = doc.get("expires_at")
                if raw:
                    try:
                        exp = datetime.fromisoformat(str(raw))
                        if exp.tzinfo is None:
                            exp = exp.replace(tzinfo=timezone.utc)
                        if exp <= datetime.now(timezone.utc):
                            return False  # premium ran out
                    except ValueError:
                        pass
                return True
        except Exception as e:
            print(f"[Mongo Premium Check Error] {e}")
    return False


JST = timezone(timedelta(hours=9))
DEFAULT_AI_PER_DAY = 3
LOCAL_AI_USAGE = {}


def get_ai_per_day() -> int:
    """Daily AI limit for standard members, set with /change limits in the bot. 0 = no limit."""
    if db_settings is not None:
        try:
            value = (db_settings.find_one({"_id": "limits"}) or {}).get("ai_per_day")
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return _sec_ai_cap(value)
        except Exception as e:
            print(f"[Limits Read Error] {e}")
    return _sec_ai_cap(DEFAULT_AI_PER_DAY)


def ai_used_today(user_id: str) -> int:
    today = datetime.now(JST).strftime("%Y-%m-%d")
    doc = LOCAL_AI_USAGE.get(str(user_id), {})
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": f"usage:{user_id}"}) or {}
        except Exception as e:
            print(f"[Usage Read Error] {e}")
    return int(doc.get("ai_count", 0)) if doc.get("ai_day") == today else 0


def record_ai_use(user_id: str):
    today = datetime.now(JST).strftime("%Y-%m-%d")
    used = ai_used_today(user_id) + 1
    LOCAL_AI_USAGE[str(user_id)] = {"ai_day": today, "ai_count": used}
    if db_settings is not None:
        try:
            db_settings.update_one({"_id": f"usage:{user_id}"}, {"$set": {"ai_day": today, "ai_count": used}}, upsert=True)
        except Exception as e:
            print(f"[Usage Save Error] {e}")



# -------------------------------------------------------------
# TEMPLATE GALLERY: ready layouts anyone can open and edit
# -------------------------------------------------------------
def _channel(name, kind="text", emoji="\U0001F4AC", topic="", read_only=False):
    perms = {"view": True, "send": not read_only, "embed": True, "attach": True}
    return {"name": name, "type": kind, "topic": topic, "emoji": emoji, "read_only": read_only,
            "permissions": perms, "formatted_name": f"{emoji} │ {name}"}


def _category(name, emoji, channels):
    return {"name": name, "emoji": emoji, "channels": [_channel(*c) for c in channels]}


def _staff_roles(*extra):
    base = [("Owner", "#f1c40f"), ("Admin", "#e74c3c"), ("Moderator", "#3498db")]
    return [{"name": n, "color": c} for n, c in list(base) + list(extra) + [("Member", "#95a5a6")]]


INFO_CAT = ("INFORMATION", "\U0001F4E2", [
    ("welcome", "text", "\U0001F44B", "Welcome to the server", True),
    ("rules", "text", "\U0001F4DC", "Read the rules first", True),
    ("announcements", "announcement", "\U0001F4E3", "News and updates", True),
])
STAFF_CAT = ("STAFF", "\U0001F6E1", [
    ("staff-chat", "text", "\U0001F6E1", "Private staff talk"),
    ("mod-log", "text", "\U0001F4CB", "Moderation records", True),
])

TEMPLATE_LIBRARY = [
    {"id": "gaming", "name": "Gaming Community", "emoji": "\U0001F3AE",
     "description": "Game chat, LFG, clips and voice rooms for a gaming group.",
     "layout": {"server_name": "Gaming Community", "description": "A friendly place to play together.",
        "roles": _staff_roles(("VIP", "#9b59b6"), ("Gamer", "#2ecc71")),
        "categories": [
            _category(*INFO_CAT),
            _category("COMMUNITY", "\U0001F4AC", [("general", "text", "\U0001F4AC", "Talk about anything"), ("memes", "text", "\U0001F602", "Funny pictures"), ("bot-commands", "text", "\U0001F916", "Use bots here")]),
            _category("GAMING", "\U0001F3AE", [("looking-for-group", "text", "\U0001F91D", "Find teammates"), ("clips-and-highlights", "text", "\U0001F3AC", "Share your best moments"), ("game-news", "text", "\U0001F4F0", "Updates and patch notes")]),
            _category("VOICE", "\U0001F50A", [("Lounge", "voice", "\U0001F6CB", ""), ("Squad 1", "voice", "\U0001F3A7", ""), ("Squad 2", "voice", "\U0001F3A7", ""), ("AFK", "voice", "\U0001F4A4", "")]),
            _category(*STAFF_CAT)]}},
    {"id": "anime", "name": "Anime Fan Club", "emoji": "\U0001F338",
     "description": "Anime talk, manga, fan art and watch parties.",
     "layout": {"server_name": "Anime Fan Club", "description": "For anime and manga fans.",
        "roles": _staff_roles(("Otaku", "#ff69b4"), ("Artist", "#e67e22")),
        "categories": [
            _category(*INFO_CAT),
            _category("CHAT", "\U0001F4AC", [("general", "text", "\U0001F4AC", ""), ("introductions", "text", "\U0001F44B", "Say hello"), ("memes", "text", "\U0001F602", "")]),
            _category("ANIME", "\U0001F338", [("seasonal-anime", "text", "\U0001F4FA", "This season's shows"), ("manga-chat", "text", "\U0001F4D6", ""), ("recommendations", "text", "⭐", "Share what to watch"), ("spoilers", "text", "\U0001F6AB", "Spoilers only")]),
            _category("CREATIVE", "\U0001F3A8", [("fan-art", "text", "\U0001F3A8", "Show your art"), ("cosplay", "text", "\U0001F457", "")]),
            _category("VOICE", "\U0001F50A", [("Watch Party", "voice", "\U0001F4FA", ""), ("Chill Room", "voice", "\U0001F3B5", "")]),
            _category(*STAFF_CAT)]}},
    {"id": "study", "name": "Study Group", "emoji": "\U0001F4DA",
     "description": "Homework help, focus rooms and subject channels.",
     "layout": {"server_name": "Study Group", "description": "Study together and stay focused.",
        "roles": _staff_roles(("Tutor", "#1abc9c"), ("Student", "#3498db")),
        "categories": [
            _category(*INFO_CAT),
            _category("GENERAL", "\U0001F4AC", [("general", "text", "\U0001F4AC", ""), ("goals-and-progress", "text", "\U0001F3AF", "Share your goals"), ("resources", "text", "\U0001F4DA", "Useful links and notes")]),
            _category("SUBJECTS", "\U0001F4D6", [("math", "text", "➕", ""), ("science", "text", "\U0001F52C", ""), ("languages", "text", "\U0001F5E3", ""), ("coding", "text", "\U0001F4BB", ""), ("homework-help", "text", "\U0001F64B", "Ask your questions")]),
            _category("FOCUS ROOMS", "\U0001F3A7", [("Silent Study", "voice", "\U0001F92B", ""), ("Study Together", "voice", "\U0001F4DA", ""), ("Break Room", "voice", "☕", "")]),
            _category(*STAFF_CAT)]}},
    {"id": "business", "name": "Team Workspace", "emoji": "\U0001F4BC",
     "description": "A clean setup for a team, company or project group.",
     "layout": {"server_name": "Team Workspace", "description": "Work together in one place.",
        "roles": [{"name": n, "color": c} for n, c in [("Founder", "#f1c40f"), ("Manager", "#e74c3c"), ("Team Lead", "#3498db"), ("Developer", "#2ecc71"), ("Designer", "#e67e22"), ("Guest", "#95a5a6")]],
        "categories": [
            _category("COMPANY", "\U0001F3E2", [("announcements", "announcement", "\U0001F4E3", "Company news", True), ("handbook", "text", "\U0001F4D8", "Rules and guides", True), ("general", "text", "\U0001F4AC", "")]),
            _category("PROJECTS", "\U0001F4C1", [("project-updates", "text", "\U0001F4CA", ""), ("tasks", "text", "✅", ""), ("ideas", "text", "\U0001F4A1", ""), ("feedback", "text", "\U0001F4DD", "")]),
            _category("TEAMS", "\U0001F465", [("development", "text", "\U0001F4BB", ""), ("design", "text", "\U0001F3A8", ""), ("marketing", "text", "\U0001F4E3", "")]),
            _category("MEETINGS", "\U0001F3A4", [("Daily Standup", "voice", "\U0001F5E3", ""), ("Meeting Room", "voice", "\U0001F4BC", ""), ("Break Room", "voice", "☕", "")])]}},
    {"id": "creator", "name": "Creator & Streamer", "emoji": "\U0001F3A5",
     "description": "For streamers and video creators with a fan community.",
     "layout": {"server_name": "Creator Community", "description": "Where fans and the creator meet.",
        "roles": _staff_roles(("Creator", "#9146ff"), ("Subscriber", "#f1c40f"), ("Fan", "#2ecc71")),
        "categories": [
            _category(*INFO_CAT),
            _category("STREAM", "\U0001F3A5", [("live-now", "announcement", "\U0001F534", "Stream alerts", True), ("video-uploads", "text", "\U0001F4F9", "New videos", True), ("schedule", "text", "\U0001F4C5", "Stream times", True)]),
            _category("COMMUNITY", "\U0001F4AC", [("general", "text", "\U0001F4AC", ""), ("fan-art", "text", "\U0001F3A8", ""), ("clips", "text", "\U0001F3AC", ""), ("suggestions", "text", "\U0001F4A1", "")]),
            _category("VOICE", "\U0001F50A", [("Stream Hangout", "voice", "\U0001F3A4", ""), ("Fan Lounge", "voice", "\U0001F3A7", "")]),
            _category(*STAFF_CAT)]}},
    {"id": "roleplay", "name": "Roleplay World", "emoji": "\U0001F3F0",
     "description": "Story channels, character sheets and in-character chat.",
     "layout": {"server_name": "Roleplay World", "description": "Tell stories together.",
        "roles": _staff_roles(("Game Master", "#8e44ad"), ("Player", "#27ae60")),
        "categories": [
            _category(*INFO_CAT),
            _category("OUT OF CHARACTER", "\U0001F4AC", [("ooc-chat", "text", "\U0001F4AC", "Talk outside the story"), ("character-sheets", "text", "\U0001F4C4", ""), ("lore", "text", "\U0001F4DC", "World history", True)]),
            _category("IN CHARACTER", "\U0001F3AD", [("tavern", "text", "\U0001F37A", ""), ("town-square", "text", "\U0001F3D8", ""), ("adventure", "text", "⚔", ""), ("dm-scenes", "text", "\U0001F4D6", "")]),
            _category("VOICE", "\U0001F50A", [("Campfire", "voice", "\U0001F525", ""), ("Game Night", "voice", "\U0001F3B2", "")]),
            _category(*STAFF_CAT)]}},
    {"id": "minecraft", "name": "Minecraft Server", "emoji": "⛏",
     "description": "Survival server chat, builds, trading and support.",
     "layout": {"server_name": "Minecraft Community", "description": "Survive and build together.",
        "roles": _staff_roles(("Builder", "#e67e22"), ("Player", "#2ecc71")),
        "categories": [
            _category(*INFO_CAT),
            _category("SERVER", "\U0001F5A5", [("server-status", "text", "\U0001F7E2", "Online or not", True), ("ip-and-rules", "text", "\U0001F4CB", "How to join", True), ("support", "text", "\U0001F4E9", "Get help")]),
            _category("COMMUNITY", "\U0001F4AC", [("general", "text", "\U0001F4AC", ""), ("build-showcase", "text", "\U0001F3D7", "Show your builds"), ("trading", "text", "\U0001F4B1", ""), ("screenshots", "text", "\U0001F4F8", "")]),
            _category("VOICE", "\U0001F50A", [("Survival Chat", "voice", "\U0001F3A7", ""), ("Build Together", "voice", "\U0001F3D7", "")]),
            _category(*STAFF_CAT)]}},
    {"id": "music", "name": "Music & Art", "emoji": "\U0001F3B5",
     "description": "Share songs, art and creative work with others.",
     "layout": {"server_name": "Music & Art Hub", "description": "Create and share.",
        "roles": _staff_roles(("Musician", "#e91e63"), ("Artist", "#ff9800")),
        "categories": [
            _category(*INFO_CAT),
            _category("COMMUNITY", "\U0001F4AC", [("general", "text", "\U0001F4AC", ""), ("introductions", "text", "\U0001F44B", ""), ("collabs", "text", "\U0001F91D", "Find people to create with")]),
            _category("MUSIC", "\U0001F3B5", [("share-your-music", "text", "\U0001F3A7", ""), ("music-recommendations", "text", "⭐", ""), ("feedback", "text", "\U0001F4DD", "")]),
            _category("ART", "\U0001F3A8", [("share-your-art", "text", "\U0001F5BC", ""), ("work-in-progress", "text", "✏", ""), ("art-feedback", "text", "\U0001F4DD", "")]),
            _category("VOICE", "\U0001F50A", [("Listening Party", "voice", "\U0001F3B6", ""), ("Jam Room", "voice", "\U0001F3B8", ""), ("Art Stream", "voice", "\U0001F3A8", "")]),
            _category(*STAFF_CAT)]}},
]


def _template_by_id(template_id: str):
    return next((t for t in TEMPLATE_LIBRARY if t["id"] == template_id), None)


def _count_layout(layout: dict) -> tuple:
    cats = layout.get("categories", []) or []
    return len(cats), sum(len(c.get("channels", []) or []) for c in cats), len(layout.get("roles", []) or [])

# -------------------------------------------------------------
# SETUP WIZARD: a short quiz builds a layout with fixed rules (no AI, no cost)
# -------------------------------------------------------------
WIZARD_KINDS = {
    # id: (label, template id to borrow topic categories + roles from, or None)
    "gaming": "gaming", "anime": "anime", "study": "study", "business": "business",
    "creator": "creator", "roleplay": "roleplay", "minecraft": "minecraft", "music": "music",
    "community": None,
}
WIZARD_FEATURES = ("tickets", "levels", "giveaways", "verification", "events", "voice", "staff", "suggestions", "media")
WIZARD_SIZES = {"small": 1, "medium": 2, "large": 3}


def _staff_perms(staff_names):
    perms = {"@everyone": {"view": False}}
    for n in staff_names:
        perms[n] = {"view": True, "send": True, "history": True, "embed": True, "attach": True}
    return perms


def build_wizard_layout(answers: dict) -> dict:
    """answers: kind, name, size, features(list), emoji(bool), safe(bool). Always returns a valid layout."""
    kind = answers.get("kind") if answers.get("kind") in WIZARD_KINDS else "community"
    size = WIZARD_SIZES.get(answers.get("size"), 2)
    feats = {f for f in (answers.get("features") or []) if f in WIZARD_FEATURES}
    use_emoji = bool(answers.get("emoji", True))
    safe = bool(answers.get("safe", True))
    name = re.sub(r"\s+", " ", str(answers.get("name") or "").strip())[:40] or "My Server"

    base = _template_by_id(WIZARD_KINDS[kind]) if WIZARD_KINDS[kind] else None
    base_layout = json.loads(json.dumps(base["layout"])) if base else None

    # Topic categories come from the matching template (the part that is not info, voice or staff)
    skip = {"INFORMATION", "VOICE", "STAFF", "MEETINGS", "FOCUS ROOMS"}
    topic = [c for c in (base_layout["categories"] if base_layout else []) if c["name"] not in skip and not c["name"].startswith("VOICE")]
    if not topic:
        topic = [_category("COMMUNITY", "\U0001F4AC", [
            ("general", "text", "\U0001F4AC", "Talk about anything"), ("introductions", "text", "\U0001F44B", "Say hello"),
            ("memes", "text", "\U0001F602", "Funny pictures"), ("bot-commands", "text", "\U0001F916", "Use bots here")])]
    keep = {1: 1, 2: 3, 3: 99}[size]
    topic = topic[:keep]
    if size == 3:
        topic.append(_category("OFF TOPIC", "\U0001F389", [("off-topic", "text", "\U0001F389", "Anything else"), ("pets", "text", "\U0001F43E", "Show your pets"), ("music-and-media", "text", "\U0001F3B5", "Share what you like")]))

    # Roles
    roles = [("Owner", "#f1c40f"), ("Admin", "#e74c3c"), ("Moderator", "#3498db")]
    if size == 3:
        roles.append(("Helper", "#1abc9c"))
    if base_layout:
        extra = [(r["name"], r["color"]) for r in base_layout["roles"] if r["name"] not in ("Owner", "Admin", "Moderator", "Member")]
        roles += extra[: (1 if size == 1 else 3)]
    if "levels" in feats:
        roles += [("Level 5", "#7f8c8d"), ("Level 10", "#16a085")] + ([("Level 25", "#8e44ad")] if size >= 2 else [])
    if "giveaways" in feats:
        roles.append(("Giveaway Ping", "#e91e63"))
    if "events" in feats:
        roles.append(("Event Ping", "#ff9800"))
    roles.append(("Member", "#95a5a6"))
    seen, role_list = set(), []
    for n, c in roles:
        if n not in seen:
            seen.add(n)
            role_list.append({"name": n, "color": c})
    staff_names = [r["name"] for r in role_list if r["name"] in ("Owner", "Admin", "Moderator", "Helper")]

    cats = []
    info = [("welcome", "text", "\U0001F44B", "Welcome to the server", True), ("rules", "text", "\U0001F4DC", "Read the rules first", True),
            ("announcements", "announcement", "\U0001F4E3", "News and updates", True)]
    if "verification" in feats:
        info.insert(2, ("verify-here", "text", "✅", "Follow the steps to get access", True))
    if size >= 2:
        info.append(("roles-and-info", "text", "\U0001F3F7", "Pick roles and learn about the server", True))
    cats.append(_category("INFORMATION", "\U0001F4E2", info))
    cats += topic

    if "levels" in feats:
        cats.append(_category("LEVELS", "\U0001F4C8", [("level-ups", "text", "\U0001F389", "Level up messages", True), ("leaderboard", "text", "\U0001F3C6", "See the top members", True), ("bot-commands", "text", "\U0001F916", "Check your level here")]))
    if "giveaways" in feats:
        cats.append(_category("GIVEAWAYS", "\U0001F381", [("giveaways", "text", "\U0001F381", "Join and win prizes", True), ("winners", "text", "\U0001F3C6", "Past winners", True)]))
    if "events" in feats:
        ev = [("events", "announcement", "\U0001F4C5", "What is coming up", True), ("event-chat", "text", "\U0001F4AC", "Talk about events")]
        if "voice" in feats or size >= 2:
            ev.append(("Event Stage", "voice", "\U0001F3A4", ""))
        cats.append(_category("EVENTS", "\U0001F4C5", ev))
    if "suggestions" in feats:
        cats.append(_category("FEEDBACK", "\U0001F4A1", [("suggestions", "text", "\U0001F4A1", "Tell us your ideas"), ("bug-reports", "text", "\U0001F41B", "Report a problem")]))
    if "media" in feats:
        cats.append(_category("MEDIA", "\U0001F5BC", [("pictures", "text", "\U0001F4F7", "Share your pictures"), ("videos-and-clips", "text", "\U0001F3AC", "Share videos"), ("showcase", "text", "⭐", "Your best work")]))
    if "tickets" in feats:
        cats.append(_category("SUPPORT", "\U0001F3AB", [("open-a-ticket", "text", "\U0001F3AB", "Need help? Open a ticket here", True), ("faq", "text", "❓", "Common questions", True), ("help", "text", "\U0001F64B", "Ask the community")]))

    if "voice" in feats:
        n_voice = {1: 2, 2: 3, 3: 5}[size]
        names = [("Lounge", "\U0001F6CB"), ("Hangout", "\U0001F3A7"), ("Chill Room", "\U0001F3B5"), ("Room 1", "\U0001F3A7"), ("Room 2", "\U0001F3A7"), ("Music", "\U0001F3B6")]
        v = [(n, "voice", e, "") for n, e in names[:n_voice]]
        if size >= 2:
            v.append(("AFK", "voice", "\U0001F4A4", ""))
        cats.append(_category("VOICE", "\U0001F50A", v))

    if "staff" in feats:
        st = [("staff-chat", "text", "\U0001F6E1", "Private staff talk"), ("mod-log", "text", "\U0001F4CB", "Moderation records", True)]
        if size >= 2:
            st.append(("reports", "text", "\U0001F6A8", "Member reports"))
        if size == 3:
            st += [("staff-commands", "text", "\U0001F916", "Use bots here"), ("Staff Room", "voice", "\U0001F5E3", "")]
        sc = _category("STAFF", "\U0001F6E1", st)
        sc["permissions"] = _staff_perms(staff_names)
        cats.append(sc)

    # Safe mode: every category with a read-only look keeps @everyone from sending (channel flag already does it)
    if safe:
        for c in cats:
            for ch in c["channels"]:
                if ch["name"] in ("mod-log",):
                    ch["read_only"] = True

    if not use_emoji:
        for c in cats:
            c["emoji"] = ""
            for ch in c["channels"]:
                ch["emoji"] = ""
                ch["formatted_name"] = ch["name"]

    desc = {"gaming": "Play together.", "anime": "For anime and manga fans.", "study": "Study together and stay focused.",
            "business": "Work together in one place.", "creator": "Where fans and the creator meet.", "roleplay": "Tell stories together.",
            "minecraft": "Survive and build together.", "music": "Create and share.", "community": "A friendly place to hang out."}[kind]
    return {"server_name": name, "description": desc, "roles": role_list, "categories": cats}


@app.errorhandler(Exception)
def _any_error(e):
    """A crash in a route answers with a short message and a reference (the full error goes to the log), never with a stack trace.
    The website's scripts read JSON from every /api/ address, so those answers are JSON too."""
    from werkzeug.exceptions import HTTPException
    wants_json = request.path.startswith("/api/")
    if isinstance(e, HTTPException):
        if wants_json:
            return jsonify({"success": False, "error": e.description or e.name}), e.code
        return e
    ref = secrets.token_hex(3)
    print(f"[Website Error] ref={ref} {request.method} {request.path} {type(e).__name__}: {str(e)[:200]}")
    msg = f"Something went wrong on our side. Try again. If it keeps happening, tell the owner this reference: {ref}"
    if wants_json:
        return jsonify({"success": False, "error": msg, "ref": ref}), 500
    return msg, 500


@app.route("/api/wizard", methods=["POST"])
def api_wizard():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    answers = request.get_json(silent=True) or {}
    layout = build_wizard_layout(answers)
    n_cat, n_chan, n_role = _count_layout(layout)
    if n_chan > 120 or n_cat > 45:  # Discord limits are far higher; this is a safety net
        return jsonify({"success": False, "error": "That setup is too big. Pick fewer features."}), 400
    save_design(str(user.get("id", "0")), "template", f"Wizard: {layout['server_name']}", layout)
    return jsonify({"success": True, "blueprint": layout, "counts": {"categories": n_cat, "channels": n_chan, "roles": n_role}})



@app.route("/api/templates")
def api_templates():
    items = []
    for t in TEMPLATE_LIBRARY:
        cats, chans, roles = _count_layout(t["layout"])
        items.append({"id": t["id"], "name": t["name"], "emoji": t["emoji"], "description": t["description"],
                      "categories": cats, "channels": chans, "roles": roles})
    return jsonify({"success": True, "templates": items})


@app.route("/api/templates/<template_id>")
def api_template_use(template_id):
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    template = _template_by_id(template_id)
    if not template:
        return jsonify({"success": False, "error": "Template not found."}), 404
    layout = json.loads(json.dumps(template["layout"]))  # fresh copy
    save_design(str(user.get("id", "0")), "template", template["name"], layout)
    return jsonify({"success": True, "blueprint": layout})


# -------------------------------------------------------------
# MY DESIGNS: everything a member did (no limit)
# -------------------------------------------------------------
DESIGN_KINDS = {"generated", "ai_edit", "template", "submitted", "shared", "imported"}


def save_design(user_id: str, kind: str, title: str, layout: dict, extra: Optional[dict] = None):
    """Saves one history entry. Never raises: history must not break the site."""
    try:
        if kind not in DESIGN_KINDS or not isinstance(layout, dict) or len(json.dumps(layout)) > 400000:
            return
        doc = {
            "_id": uuid.uuid4().hex,
            "user_id": str(user_id),
            "kind": kind,
            "title": str(title or "Untitled")[:120],
            "layout": layout,
            "created_at": datetime.now(timezone.utc).timestamp(),
        }
        doc.update(extra or {})
        if db_designs is not None:
            db_designs.insert_one(doc)
        else:
            LOCAL_DESIGNS.append(doc)
    except Exception as e:
        print(f"[Design Save Error] {e}")


def _own_designs(user_id: str) -> list:
    if db_designs is not None:
        return list(db_designs.find({"user_id": str(user_id)}).sort("created_at", -1))
    return sorted([d for d in LOCAL_DESIGNS if d["user_id"] == str(user_id)], key=lambda d: d["created_at"], reverse=True)


@app.route("/api/designs")
def api_designs():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    try:
        items = []
        for d in _own_designs(user["id"]):
            cats, chans, roles = _count_layout(d.get("layout", {}))
            items.append({"id": d["_id"], "kind": d["kind"], "title": d.get("title", ""), "created_at": d["created_at"],
                          "categories": cats, "channels": chans, "roles": roles, "build_mode": d.get("build_mode", ""), "on_profile": bool(d.get("on_profile"))})
        return jsonify({"success": True, "designs": items})
    except Exception as e:
        print(f"[Designs List Error] {e}")
        return jsonify({"success": False, "error": "Could not load your designs."}), 500


@app.route("/api/designs/<design_id>", methods=["GET", "DELETE"])
def api_design_one(design_id):
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    uid = str(user["id"])
    try:
        if db_designs is not None:
            doc = db_designs.find_one({"_id": design_id, "user_id": uid})
        else:
            doc = next((d for d in LOCAL_DESIGNS if d["_id"] == design_id and d["user_id"] == uid), None)
        if not doc:
            return jsonify({"success": False, "error": "Design not found."}), 404
        if request.method == "DELETE":
            if db_designs is not None:
                db_designs.delete_one({"_id": design_id, "user_id": uid})
            else:
                LOCAL_DESIGNS.remove(doc)
            return jsonify({"success": True})
        return jsonify({"success": True, "blueprint": doc["layout"], "title": doc.get("title", "")})
    except Exception as e:
        print(f"[Design Error] {e}")
        return jsonify({"success": False, "error": "Something went wrong."}), 500



# -------------------------------------------------------------
# SHARE A DESIGN: a link anyone can open (after logging in) to copy the layout
# -------------------------------------------------------------
@app.route("/api/designs/<design_id>/share", methods=["POST"])
def api_design_share(design_id):
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    uid = str(user["id"])
    try:
        if db_designs is not None:
            doc = db_designs.find_one({"_id": design_id, "user_id": uid})
        else:
            doc = next((d for d in LOCAL_DESIGNS if d["_id"] == design_id and d["user_id"] == uid), None)
        if not doc:
            return jsonify({"success": False, "error": "Design not found."}), 404
        share_id = doc.get("share_id") or uuid.uuid4().hex[:10]
        if db_designs is not None:
            db_designs.update_one({"_id": design_id}, {"$set": {"share_id": share_id}})
        else:
            doc["share_id"] = share_id
        return jsonify({"success": True, "url": request.host_url.rstrip("/") + "/s/" + share_id})
    except Exception as e:
        print(f"[Share Error] {e}")
        return jsonify({"success": False, "error": "Could not create the link."}), 500


def _find_shared(share_id: str):
    if db_designs is not None:
        return db_designs.find_one({"share_id": share_id})
    return next((d for d in LOCAL_DESIGNS if d.get("share_id") == share_id), None)


@app.route("/s/<share_id>")
def shared_link(share_id):
    session["pending_share"] = share_id[:20]
    return redirect(url_for("index"))


@app.route("/api/shared/<share_id>")
def api_shared(share_id):
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    try:
        doc = _find_shared(share_id)
        if not doc:
            return jsonify({"success": False, "error": "This link is not valid anymore."}), 404
        layout = json.loads(json.dumps(doc["layout"]))
        layout.pop("build_meta", None)
        save_design(str(user["id"]), "shared", doc.get("title", "Shared design"), layout)
        return jsonify({"success": True, "blueprint": layout})
    except Exception as e:
        print(f"[Shared Open Error] {e}")
        return jsonify({"success": False, "error": "Something went wrong."}), 500


# -------------------------------------------------------------
# USAGE METER, POINTS PAGE, BUILD PROGRESS
# -------------------------------------------------------------
def _jst_week_key_and_reset():
    now = datetime.now(JST)
    iso = now.isocalendar()
    monday = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return f"{iso[0]}-W{iso[1]:02d}", int((monday + timedelta(days=7)).timestamp())


def _limit_settings(raw: bool = False) -> dict:
    limits = {"ai_per_day": DEFAULT_AI_PER_DAY, "builds_per_week": 1}
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": "limits"}) or {}
            for key in limits:
                value = doc.get(key)
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    limits[key] = value
        except Exception as e:
            print(f"[Limits Read Error] {e}")
    if not raw:
        limits["ai_per_day"] = _sec_ai_cap(limits["ai_per_day"])
    return limits


def _builds_used(user_id: str) -> int:
    week, _ = _jst_week_key_and_reset()
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": f"usage:{user_id}"}) or {}
            return int(doc.get("build_count", 0)) if doc.get("build_week") == week else 0
        except Exception as e:
            print(f"[Usage Read Error] {e}")
    return 0


@app.route("/api/usage")
def api_usage():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    uid = str(user["id"])
    premium = is_user_premium(uid)
    limits = _limit_settings()
    now = datetime.now(JST)
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return jsonify({
        "success": True,
        "premium": premium,
        "free_mode": get_free_mode(),
        "ai": {"used": ai_used_today(uid), "limit": limits["ai_per_day"], "resets": int(tomorrow.timestamp())},
        "builds": {"used": _builds_used(uid), "limit": limits["builds_per_week"], "resets": _jst_week_key_and_reset()[1]},
    })


_NAME_CACHE = {}


def _discord_name(user_id: str) -> str:
    cached = _NAME_CACHE.get(user_id)
    if cached and cached[1] > datetime.now().timestamp():
        return cached[0]
    name = f"User {user_id[-4:]}"
    if DISCORD_BOT_TOKEN:
        try:
            r = requests.get(f"https://discord.com/api/v10/users/{user_id}", headers={"Authorization": f"Bot {DISCORD_BOT_TOKEN}"}, timeout=4)
            if r.status_code == 200:
                j = r.json()
                name = j.get("global_name") or j.get("username") or name
        except Exception as e:
            print(f"[Name Lookup Error] {e}")
    _NAME_CACHE[user_id] = (name, datetime.now().timestamp() + 3600)
    return name


# =====================================================================
# COSMETICS SHOP: website themes and name colors (bought with TE points)
# Buying goes through the bot (it owns the points). Equipping only changes a setting, so the website does it.
# =====================================================================
_SHOP_LOG = {}
_PRICES = {"at": 0.0}


def load_cosmetic_prices(force: bool = False):
    """Loads the prices the owner changed (saved in the database, checked every 10 seconds)."""
    now = datetime.now().timestamp()
    if not force and now - _PRICES["at"] < 10:
        return
    _PRICES["at"] = now
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": "shop_prices"}) or {}
            shop_items.set_overrides(doc.get("prices") or {})
            shop_items.set_sales(doc.get("sales") or [])
        except Exception as e:
            print(f"[Shop Prices Error] {e}")


def _owned_items(uid: str) -> list:
    return list((_web_user(uid) or {}).get("owned") or [])


def _equipped(uid: str) -> dict:
    doc = _web_user(uid) or {}
    owned = set(doc.get("owned") or [])
    skin = doc.get("skin") if f"skin:{doc.get('skin')}" in owned else ""
    color = doc.get("name_color") if f"color:{doc.get('name_color')}" in owned else ""
    return {"skin": skin or "", "name_color": color or ""}


def _web_users_many(ids: list) -> dict:
    """One database read for several people (the page used to ask once per person)."""
    out = {}
    ids = [str(i) for i in ids]
    if db_web_users is not None and ids:
        try:
            for doc in db_web_users.find({"_id": {"$in": ids}}):
                out[str(doc["_id"])] = doc
        except Exception as e:
            print(f"[Web Users Batch Error] {e}")
    else:
        for i in ids:
            if i in LOCAL_WEB_USERS:
                out[i] = LOCAL_WEB_USERS[i]
    return out


def _equipped_from(doc: dict) -> dict:
    doc = doc or {}
    owned = set(doc.get("owned") or [])
    skin = doc.get("skin") if f"skin:{doc.get('skin')}" in owned else ""
    color = doc.get("name_color") if f"color:{doc.get('name_color')}" in owned else ""
    return {"skin": skin or "", "name_color": color or ""}


def _names_for(ids: list, docs: dict) -> dict:
    """Name per person: the name saved on their website account first, then the memory, and only then Discord (all missing ones at the same time)."""
    now = datetime.now().timestamp()
    names, missing = {}, []
    for i in ids:
        saved = (docs.get(i) or {}).get("name")
        cached = _NAME_CACHE.get(i)
        if saved:
            names[i] = saved
        elif cached and cached[1] > now:
            names[i] = cached[0]
        else:
            missing.append(i)
    if missing:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(8, len(missing))) as pool:
            for i, n in zip(missing, pool.map(_discord_name, missing)):
                names[i] = n
    return names


def _name_color_of(uid: str) -> str:
    try:
        return _equipped(str(uid))["name_color"]
    except Exception:
        return ""


@app.route("/api/shop/cosmetics")
def api_shop_cosmetics():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    load_cosmetic_prices()
    uid = str(user["id"])
    points = 0
    if db_users is not None:
        try:
            points = int((db_users.find_one({"discord_id": uid}) or {}).get("points", 0))
        except Exception as e:
            print(f"[Shop Points Error] {e}")
    me_doc = _web_user(uid) or {}
    owned = set(me_doc.get("owned") or [])
    eq = _equipped_from(me_doc)
    items = []
    for it in shop_items.catalog():
        it = dict(it)
        it["owned"] = it["id"] in owned
        it["equipped"] = (it["kind"] == "skin" and eq["skin"] == it["key"]) or (it["kind"] == "color" and eq["name_color"] == it["key"])
        items.append(it)
    return jsonify({"success": True, "points": points, "items": items, "equipped": eq,
                    "name": me_doc.get("name") or user.get("username") or "You"})


@app.route("/api/shop/buy", methods=["POST"])
def api_shop_buy():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    uid = str(user["id"])
    item = str((request.get_json(silent=True) or {}).get("id", ""))
    load_cosmetic_prices()
    if shop_items.price_of(item) is None:
        return jsonify({"success": False, "error": "This item does not exist."}), 400
    if item in _owned_items(uid):
        return jsonify({"success": False, "error": "You already own this item."}), 400
    if db_shop_requests is None:
        return jsonify({"success": False, "error": "The shop is not available right now."}), 503
    if not _rate_ok(_SHOP_LOG, uid, 12, 60):
        return jsonify({"success": False, "error": "Too many tries. Please wait a minute."}), 429
    rid = uuid.uuid4().hex[:12]
    db_shop_requests.insert_one({"rid": rid, "user_id": uid, "item": item, "status": "pending",
                                 "created_at": datetime.now(timezone.utc).timestamp()})
    wake.poke()
    return jsonify({"success": True, "id": rid})


@app.route("/api/shop/buy/<rid>")
def api_shop_buy_status(rid):
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    req = db_shop_requests.find_one({"rid": str(rid), "user_id": str(user["id"])}) if db_shop_requests is not None else None
    if not req:
        return jsonify({"success": False, "status": "missing"}), 404
    return jsonify({"success": True, "status": req["status"], "result": req.get("result") or {}})


@app.route("/api/shop/equip", methods=["POST"])
def api_shop_equip():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    uid = str(user["id"])
    data = request.get_json(silent=True) or {}
    kind, key = str(data.get("kind", "")), str(data.get("key", ""))
    field = {"skin": "skin", "color": "name_color"}.get(kind)
    if field is None:
        return jsonify({"success": False, "error": "Bad request."}), 400
    if key and f"{kind}:{key}" not in _owned_items(uid):
        return jsonify({"success": False, "error": "You do not own this item."}), 403
    _web_user_update(uid, {field: key})
    return jsonify({"success": True})


_POINTS_SHARED = {"at": 0.0, "data": None}


def _points_shared() -> dict:
    """The leaderboard and the shop list look the same for everybody, so they are built once and reused for 20 seconds."""
    now = datetime.now().timestamp()
    if _POINTS_SHARED["data"] is not None and now - _POINTS_SHARED["at"] < 20:
        return _POINTS_SHARED["data"]
    board, shop = [], []
    if db_users is not None:
        rows = list(db_users.find({"points": {"$gt": 0}}).sort("points", -1).limit(10))
        ids = [str(r.get("discord_id")) for r in rows]
        docs = _web_users_many(ids)
        names = _names_for(ids, docs)
        for r, rid in zip(rows, ids):
            board.append({"rid": rid, "name": names.get(rid) or f"User {rid[-4:]}", "points": int(r.get("points", 0)),
                          "color": _equipped_from(docs.get(rid))["name_color"]})
    load_cosmetic_prices()
    if db_shop is not None:
        for item in db_shop.find({}, {"_id": 0}):
            price = int(item.get("price", 0))
            sale_pct = shop_items.sale_percent("custom:item")
            sale_price = shop_items.discounted(price, sale_pct)
            stock = item.get("stock")
            shop.append({
                "name": item.get("name", "Item"), "price": price, "sale_price": sale_price, "sale_percent": sale_pct,
                "discount": int(item.get("premium_discount") or 0),
                "stock": "Unlimited" if stock is None else ("Sold out" if stock <= 0 else f"{stock} left"),
                "reward": ("Lifetime TE Premium" if item.get("permanent") else f"{int(item.get('premium_days', 0))} days TE Premium") if item.get("reward") == "premium"
                          else ("Discord role" if item.get("reward") == "role" else "Delivered by staff"),
            })
        shop.sort(key=lambda i: (i["price"], i["name"].lower()))
    _POINTS_SHARED.update({"at": now, "data": {"board": board, "shop": shop}})
    return _POINTS_SHARED["data"]


@app.route("/api/points")
def api_points():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    uid = str(user["id"])
    premium = is_user_premium(uid)
    points = 0
    try:
        if db_users is not None:
            doc = db_users.find_one({"discord_id": uid}) or {}
            points = int(doc.get("points", 0))
        shared = _points_shared()
        board = [dict(r, you=(r["rid"] == uid)) for r in shared["board"]]
        for r in board:
            r.pop("rid", None)
        shop = []
        for item in shared["shop"]:
            discount = item["discount"]
            your = max(1, round(item["sale_price"] * (100 - discount) / 100)) if (premium and discount > 0) else item["sale_price"]
            shop.append({k: v for k, v in item.items() if k != "_sort"} | {"your_price": your})
        return jsonify({"success": True, "points": points, "premium": premium, "leaderboard": board, "shop": shop})
    except Exception as e:
        print(f"[Points Page Error] {e}")
        return jsonify({"success": False, "error": "Could not load your points."}), 500


@app.route("/api/build-status/<build_id>")
def api_build_status(build_id):
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    stage = {"stage": "sent", "detail": "Waiting for the bot to pick it up...", "done": 0, "total": 0}
    try:
        if db_settings is not None:
            doc = db_settings.find_one({"_id": f"build:{build_id}"})
            if doc:
                if str(doc.get("user_id")) != str(user["id"]):
                    return jsonify({"success": False, "error": "Not your build."}), 403
                stage = {k: doc.get(k) for k in ("stage", "detail", "done", "total")}
        return jsonify({"success": True, **stage})
    except Exception as e:
        print(f"[Build Status Error] {e}")
        return jsonify({"success": False, "error": "Could not read the status."}), 500



# -------------------------------------------------------------
# SEND A DESIGN TO A PERSON (designs only, no text, so nobody can be harassed)
# Safety: people must opt in to being found, can block senders, sends are rate limited,
# and the sender's own text is never shown (no title, no message).
# -------------------------------------------------------------
import re as _re
SEND_LIMIT_PER_HOUR = 10
INBOX_MAX = 50
_SEND_LOG = {}
_SEARCH_LOG = {}
_DM_LOG = {}


def notify_design_received(to_id: str, from_id: str, from_name: str, counts: tuple):
    """DMs the receiver that a design arrived and who sent it. No text from the sender is included.
    Only one DM per sender and receiver per hour, so nobody can be spammed. Never raises."""
    try:
        target = _web_user(to_id) or {}
        if target.get("bot_dms") is False or target.get("inbox_notify") is False:
            return  # the receiver turned these DMs off with /settings
        if not DISCORD_BOT_TOKEN or not _rate_ok(_DM_LOG, f"{from_id}>{to_id}", 1, 3600):
            return
        headers = {"Authorization": f"Bot {DISCORD_BOT_TOKEN}", "Content-Type": "application/json"}
        site = (os.environ.get("WEBSITE_URL") or request.host_url).strip().rstrip("/")
        cats, chans, roles = counts
        embed = {
            "title": "New Design Received",
            "description": f"<@{from_id}> (`{from_name}`) sent you a server design.\nOpen the **Inbox** on the website to accept, decline or block.",
            "color": 0xC9962B,
            "fields": [
                {"name": "Categories", "value": f"`{cats}`", "inline": True},
                {"name": "Channels", "value": f"`{chans}`", "inline": True},
                {"name": "Roles", "value": f"`{roles}`", "inline": True},
            ],
            "footer": {"text": "Only designs can be sent, never text. You can block senders in the Inbox."},
        }
        dm = requests.post("https://discord.com/api/v10/users/@me/channels", headers=headers, json={"recipient_id": str(to_id)}, timeout=5)
        if dm.status_code not in (200, 201):
            return
        components = [{"type": 1, "components": [{"type": 2, "style": 5, "label": "Open Inbox", "url": site}]}]
        requests.post(f"https://discord.com/api/v10/channels/{dm.json()['id']}/messages", headers=headers,
                      json={"embeds": [embed], "components": components}, timeout=5)
    except Exception as e:
        print(f"[Design DM Error] {e}")


def _rate_ok(log: dict, key: str, limit: int, window: int) -> bool:
    if sec_level() >= 2 and not is_owner():
        limit = max(1, limit // 4)  # website lockdown: everything is 4 times stricter
    now = datetime.now().timestamp()
    hits = [t for t in log.get(key, []) if now - t < window]
    if len(hits) >= limit:
        log[key] = hits
        return False
    hits.append(now)
    log[key] = hits
    return True


def remember_web_user(user_id, display_name, username, avatar):
    """Saves who logged in, so other people can search for them (if they allow it)."""
    try:
        uid = str(user_id)
        fields = {"name": str(display_name or username or "User")[:40], "username": str(username or "")[:40],
                  "username_lower": str(username or "").lower()[:40], "avatar": avatar}
        if db_web_users is not None:
            res = db_web_users.update_one({"_id": uid}, {"$set": fields, "$setOnInsert": {"accepts": True, "blocked": [], "created_at": datetime.now(timezone.utc).timestamp()}}, upsert=True)
            if getattr(res, "upserted_id", None) is not None:
                sec_new_account()
        else:
            doc = LOCAL_WEB_USERS.setdefault(uid, {"_id": uid, "accepts": True, "blocked": []})
            doc.update(fields)
    except Exception as e:
        print(f"[Web User Save Error] {e}")


def _web_user(user_id: str):
    if db_web_users is not None:
        return db_web_users.find_one({"_id": str(user_id)})
    return LOCAL_WEB_USERS.get(str(user_id))


def _web_user_update(user_id: str, changes: dict):
    if db_web_users is not None:
        db_web_users.update_one({"_id": str(user_id)}, {"$set": changes}, upsert=True)
    else:
        LOCAL_WEB_USERS.setdefault(str(user_id), {"_id": str(user_id), "accepts": True, "blocked": []}).update(changes)


@app.route("/api/people/search")
def api_people_search():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    me = str(user["id"])
    q = str(request.args.get("q", "")).strip().lower().lstrip("@")
    if len(q) < 3:
        return jsonify({"success": True, "people": []})
    if not _rate_ok(_SEARCH_LOG, me, 30, 60):
        return jsonify({"success": False, "error": "Too many searches. Wait a minute."}), 429
    try:
        if db_web_users is not None:
            if q.isdigit():
                rows = list(db_web_users.find({"_id": q}).limit(1))
            else:
                rows = list(db_web_users.find({"username_lower": {"$regex": "^" + _re.escape(q)}}).limit(15))
        else:
            rows = [u for u in LOCAL_WEB_USERS.values() if u["_id"] == q or u.get("username_lower", "").startswith(q)]
        people = []
        rows = [u for u in rows if not is_blocked_user(u['_id'])]
        for u in rows:
            if u["_id"] == me or u.get("accepts") is False or me in (u.get("blocked") or []):
                continue
            people.append({"id": u["_id"], "name": u.get("name", "User"), "username": u.get("username", ""), "avatar": u.get("avatar")})
            if len(people) >= 5:
                break
        return jsonify({"success": True, "people": people})
    except Exception as e:
        print(f"[People Search Error] {e}")
        return jsonify({"success": False, "error": "Search failed."}), 500


@app.route("/api/designs/<design_id>/send", methods=["POST"])
def api_design_send(design_id):
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    me = str(user["id"])
    to = str((request.get_json() or {}).get("to", "")).strip()
    if not to.isdigit() or to == me:
        return jsonify({"success": False, "error": "Pick another person."}), 400
    if not _rate_ok(_SEND_LOG, me, SEND_LIMIT_PER_HOUR, 3600):
        return jsonify({"success": False, "error": f"You can send {SEND_LIMIT_PER_HOUR} designs per hour. Try again later."}), 429
    try:
        if db_designs is not None:
            doc = db_designs.find_one({"_id": design_id, "user_id": me})
        else:
            doc = next((d for d in LOCAL_DESIGNS if d["_id"] == design_id and d["user_id"] == me), None)
        if not doc:
            return jsonify({"success": False, "error": "Design not found."}), 404
        target = _web_user(to)
        if not target or target.get("accepts") is False:
            return jsonify({"success": False, "error": "This person can not receive designs."}), 404
        if me in (target.get("blocked") or []):
            return jsonify({"success": True})  # looks the same, so a blocked person is not told
        pending = (db_inbox.count_documents({"to": to}) if db_inbox is not None else len([i for i in LOCAL_INBOX if i["to"] == to]))
        if pending >= INBOX_MAX:
            return jsonify({"success": False, "error": "This person's inbox is full."}), 409
        layout = json.loads(json.dumps(doc["layout"]))
        layout.pop("build_meta", None)
        item = {"_id": uuid.uuid4().hex, "to": to, "from": me, "from_name": str(user.get("username", "User"))[:40],
                "read": False, "layout": layout, "created_at": datetime.now(timezone.utc).timestamp()}
        if db_inbox is not None:
            db_inbox.insert_one(item)
        else:
            LOCAL_INBOX.append(item)
        notify_design_received(to, me, item["from_name"], _count_layout(layout))
        return jsonify({"success": True})
    except Exception as e:
        print(f"[Send Design Error] {e}")
        return jsonify({"success": False, "error": "Could not send the design."}), 500


def _inbox_items(me: str) -> list:
    if db_inbox is not None:
        return list(db_inbox.find({"to": me}).sort("created_at", -1))
    return sorted([i for i in LOCAL_INBOX if i["to"] == me], key=lambda i: i["created_at"], reverse=True)


def _inbox_get(me: str, item_id: str):
    if db_inbox is not None:
        return db_inbox.find_one({"_id": item_id, "to": me})
    return next((i for i in LOCAL_INBOX if i["_id"] == item_id and i["to"] == me), None)


def _inbox_delete(item: dict):
    if db_inbox is not None:
        db_inbox.delete_one({"_id": item["_id"]})
    elif item in LOCAL_INBOX:
        LOCAL_INBOX.remove(item)


@app.route("/api/inbox")
def api_inbox():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    me = str(user["id"])
    try:
        items = []
        for i in _inbox_items(me):
            cats, chans, roles = _count_layout(i.get("layout", {}))
            items.append({"id": i["_id"], "from_name": i.get("from_name", "User"), "created_at": i["created_at"],
                          "categories": cats, "channels": chans, "roles": roles, "unread": not i.get("read", False)})
        me_doc = _web_user(me) or {}
        return jsonify({"success": True, "items": items, "unread": sum(1 for i in items if i["unread"]),
                        "accepts": me_doc.get("accepts") is not False,
                        "blocked_count": len(me_doc.get("blocked") or [])})
    except Exception as e:
        print(f"[Inbox Error] {e}")
        return jsonify({"success": False, "error": "Could not load your inbox."}), 500


@app.route("/api/inbox/mark-read", methods=["POST"])
def api_inbox_mark_read():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    me = str(user["id"])
    try:
        if db_inbox is not None:
            db_inbox.update_many({"to": me, "read": {"$ne": True}}, {"$set": {"read": True}})
        else:
            for i in LOCAL_INBOX:
                if i["to"] == me:
                    i["read"] = True
        return jsonify({"success": True})
    except Exception as e:
        print(f"[Inbox Read Error] {e}")
        return jsonify({"success": False, "error": "Something went wrong."}), 500


@app.route("/api/inbox/<item_id>/<action>", methods=["POST"])
def api_inbox_action(item_id, action):
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    me = str(user["id"])
    if action not in ("accept", "decline", "block"):
        return jsonify({"success": False, "error": "Unknown action."}), 400
    try:
        item = _inbox_get(me, item_id)
        if not item:
            return jsonify({"success": False, "error": "This design is not in your inbox anymore."}), 404
        if action == "accept":
            layout = item["layout"]
            save_design(me, "shared", f"From {item.get('from_name', 'a friend')}", layout)
            _inbox_delete(item)
            return jsonify({"success": True, "blueprint": layout})
        if action == "block":
            sender = item["from"]
            blocked = list((_web_user(me) or {}).get("blocked") or [])
            if sender not in blocked:
                blocked.append(sender)
            _web_user_update(me, {"blocked": blocked})
            sec_note_blocked_sender(sender)
            for other in [i for i in _inbox_items(me) if i["from"] == sender]:
                _inbox_delete(other)
            return jsonify({"success": True})
        _inbox_delete(item)
        return jsonify({"success": True})
    except Exception as e:
        print(f"[Inbox Action Error] {e}")
        return jsonify({"success": False, "error": "Something went wrong."}), 500


@app.route("/api/share-settings", methods=["POST"])
def api_share_settings():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    me = str(user["id"])
    data = request.get_json() or {}
    try:
        if "accepts" in data:
            _web_user_update(me, {"accepts": bool(data["accepts"])})
        if data.get("clear_blocked"):
            _web_user_update(me, {"blocked": []})
        return jsonify({"success": True})
    except Exception as e:
        print(f"[Share Settings Error] {e}")
        return jsonify({"success": False, "error": "Could not save."}), 500


# =====================================================================
# OWNER PANEL: only the IDs in OWNER_IDS can see or use this. Everyone else gets a plain 404.
# The website never changes data itself. It saves a "job" and the bot runs it with the same code as the slash commands.
# =====================================================================
OWNER_IDS = {"1219266886143967245"} | {x.strip() for x in os.environ.get("OWNER_IDS", "").split(",") if x.strip().isdigit()}
_OWNER_LOG = {}

# job type -> the only settings the website may send for it
OWNER_JOB_SPECS = {
    "antiraid_config": {"enabled", "join_count", "join_window", "young_days", "young_count", "young_window", "alert_channel_id", "alert_role_id", "skip", "auto_unlock_minutes"},
    "antiraid_lock": set(), "antiraid_unlock": set(), "antiraid_refresh": set(),
    "update_publish": {"title", "header", "body", "note", "dm"},
    "update_delete": {"id"},
    "panel": {"kind", "channel_id"},
    "ticket_setup": {"category_id", "staff_role_id", "log_channel_id", "channel_id"},
    "greeting": {"guild_id", "kind", "channel_id", "message", "enabled"},
    "messagelog": {"guild_id", "channel_id", "enabled"},
    "promo_create": {"code", "points", "premium_days", "duration", "max_uses"},
    "promo_update": {"code", "points", "premium_days", "duration", "max_uses"},
    "promo_delete": {"code"},
    "points": {"user_id", "amount"},
    "premium": {"user_id", "action", "days", "permanent"},
    "staff": {"user_id", "action"},
    "free": {"on"},
    "limit": {"key", "value"},
    "theme": {"theme"},
    "trivia": {"enabled", "channel_id", "interval", "ask_now"},
    "invite": {"guild_id"},
    "maintenance": {"on", "message"},
    "blacklist_add": {"kind", "id", "reason"},
    "blacklist_remove": {"kind", "id"},
    "sync_roles": set(),
}


def is_owner() -> bool:
    user = session.get("user") or {}
    return str(user.get("id", "")) in OWNER_IDS


def can_bypass_lock() -> bool:
    """Owner and staff still get in while the website is locked (so they can lift the lock)."""
    user = session.get("user") or {}
    uid = str(user.get("id", ""))
    return bool(uid) and (uid in OWNER_IDS or bool(user_tier(uid)))


def staff_only(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = session.get("user") or {}
        uid = str(user.get("id", ""))
        if not uid or not (uid in OWNER_IDS or user_tier(uid)):
            sec_wrong_access()
            abort(404)
        return fn(*args, **kwargs)
    return wrapper


def owner_only(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not is_owner():
            sec_wrong_access()
            abort(404)
        return fn(*args, **kwargs)
    return wrapper


def _names_fast(ids) -> dict:
    """Looks up many Discord names at the same time (one by one would be slow)."""
    from concurrent.futures import ThreadPoolExecutor
    ids = list(dict.fromkeys(str(i) for i in ids))
    if not ids:
        return {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip(ids, pool.map(_discord_name, ids)))


def _owner_user_info(uid: str) -> dict:
    uid = str(uid)
    info = {"id": uid, "name": _discord_name(uid), "points": 0, "premium": "none", "staff": False}
    if db_users is not None:
        try:
            doc = db_users.find_one({"discord_id": uid}) or {}
            info["points"] = int(doc.get("points", 0))
            info["roblox"] = (doc.get("roblox_data") or {}).get("name", "") if isinstance(doc.get("roblox_data"), dict) else ""
        except Exception as e:
            print(f"[Owner User Error] {e}")
    if uid in HARDCODED_STAFF:
        info["premium"], info["staff"] = "permanent (staff)", True
    elif db_premium is not None:
        try:
            doc = db_premium.find_one({"discord_id": uid}) or {}
            info["staff"] = bool(doc.get("staff"))
            raw = doc.get("expires_at")
            if doc:
                info["premium"] = "active" if not raw else str(raw)[:10]
                if raw:
                    exp = datetime.fromisoformat(str(raw))
                    if exp.tzinfo is None:
                        exp = exp.replace(tzinfo=timezone.utc)
                    if exp <= datetime.now(timezone.utc):
                        info["premium"] = "expired " + str(raw)[:10]
                    elif exp.year >= 2100:
                        info["premium"] = "permanent"
        except Exception as e:
            print(f"[Owner Premium Error] {e}")
    return info


# =====================================================================
# TICKET TRANSCRIPTS: the page the bot links to when a ticket closes. Looks like the Discord channel.
# The link contains a random secret, so only people who were given the link can open it. There is no
# menu entry or list that points to these pages.
# =====================================================================
_TRANSCRIPT_TOKEN = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
_TRANSCRIPT_HEADERS = {
    "X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
    "Cache-Control": "private, max-age=300", "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; img-src https: 'self' data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
}
_TRANSCRIPT_MISSING = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>Transcript not found</title><body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#313338;color:#dbdee1;font:16px system-ui,sans-serif;text-align:center;padding:24px">
<div><h1 style="margin:0 0 8px;font-size:24px;color:#f2f3f5">Transcript not found</h1><p style="margin:0;color:#949ba4;max-width:420px">This link is wrong, or the transcript was deleted. Online copies are kept for 180 days. The full text file stays in your server's log channel.</p></div>"""


_PRIVATE_HEADERS = {**_TRANSCRIPT_HEADERS, "Cache-Control": "private, no-store"}
_TRANSCRIPT_GATE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>Private transcript</title><body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#313338;color:#dbdee1;font:16px system-ui,sans-serif;text-align:center;padding:24px">
<div><h1 style="margin:0 0 8px;font-size:24px;color:#f2f3f5">{title}</h1><p style="margin:0 auto 18px;color:#949ba4;max-width:420px">{text}</p>{button}</div>"""
_WEBGUILDS_FRESH_DAYS = 14


def _transcript_roles(doc: dict):
    """Who this visitor is for this transcript: ('ok'|'login'|'denied', is_manager).
    Link-only transcripts are open to anyone with the link. Private ones need a Discord login, and then the person must be the one
    who opened the ticket, took part in it, closed or claimed it, an Administrator or owner of that server, or the site owner/staff."""
    user = session.get("user") or {}
    uid = str(user.get("id") or "")
    manager = False
    if uid:
        gid = str((doc.get("guild") or {}).get("id") or "")
        if uid in OWNER_IDS or uid in HARDCODED_STAFF:
            manager = True
        elif gid and db_settings is not None:
            try:
                w = db_settings.find_one({"_id": f"webguilds:{uid}"}) or {}
                fresh = datetime.now(timezone.utc).timestamp() - float(w.get("at", 0)) < _WEBGUILDS_FRESH_DAYS * 86400
                manager = fresh and any(str(g.get("id")) == gid for g in (w.get("guilds") or []))
            except Exception as e:
                print(f"[Transcript Access Error] {e}")
    if doc.get("access") != "private":
        return "ok", manager
    if not uid:
        return "login", False
    if manager or uid in [str(v) for v in (doc.get("viewers") or [])]:
        return "ok", manager
    return "denied", False


def _transcript_gate_page(state: str, token: str):
    if state == "login":
        page = _TRANSCRIPT_GATE.format(title="This transcript is private", text="Sign in with Discord to check if you have access. People who were in the ticket, and server Administrators, can open it.",
                                       button=f'<a href="/login?t={token}" style="display:inline-block;padding:10px 20px;border-radius:8px;background:#5865f2;color:#fff;text-decoration:none;font-weight:600">Sign in with Discord</a>')
        return page, 401, {"Content-Type": "text/html; charset=utf-8", **_PRIVATE_HEADERS}
    page = _TRANSCRIPT_GATE.format(title="You do not have access", text="This transcript is private. Only people who were in the ticket and server Administrators can open it. If you are an Administrator and just got the role, sign in again to refresh your access.",
                                   button=f'<a href="/login?t={token}&force=1" style="display:inline-block;padding:10px 20px;border-radius:8px;background:#4e5058;color:#fff;text-decoration:none;font-weight:600">Sign in again</a>')
    return page, 403, {"Content-Type": "text/html; charset=utf-8", **_PRIVATE_HEADERS}


def _transcript_csrf(token: str) -> str:
    uid = str((session.get("user") or {}).get("id") or "")
    return hmac.new(app.secret_key.encode(), f"transcript-delete|{token}|{uid}".encode(), hashlib.sha256).hexdigest()[:32]


def _load_transcript(token: str, projection=None):
    if _TRANSCRIPT_TOKEN.match(token) and db_transcripts is not None:
        try:
            return db_transcripts.find_one({"_id": token}, projection or {"expire_at": 0})
        except Exception as e:
            print(f"[Transcript Read Error] {e}")
    return None


@app.route("/t/<token>")
def ticket_transcript(token):
    doc = _load_transcript(token)
    if not doc:
        return _TRANSCRIPT_MISSING, 404, {"Content-Type": "text/html; charset=utf-8", **_TRANSCRIPT_HEADERS}
    state, manager = _transcript_roles(doc)
    if state != "ok":
        return _transcript_gate_page(state, token)
    data = {k: v for k, v in doc.items() if k not in ("_id", "viewers", "access")}
    data["token"] = token
    if manager:
        data["can_delete"] = True
        data["csrf"] = _transcript_csrf(token)
    headers = _PRIVATE_HEADERS if doc.get("access") == "private" else _TRANSCRIPT_HEADERS
    if manager:
        headers = {**headers, "Content-Security-Policy": headers["Content-Security-Policy"].replace("form-action 'none'", "form-action 'self'")}
    return render_template("transcript.html", data=data), 200, {"Content-Type": "text/html; charset=utf-8", **headers}


@app.route("/t/<token>/delete", methods=["POST"])
def ticket_transcript_delete(token):
    """An Administrator of the server (or the site owner) removes the saved copy. The text file in the Discord log stays."""
    doc = _load_transcript(token, {"guild": 1, "access": 1, "viewers": 1})
    if not doc:
        return _TRANSCRIPT_MISSING, 404, {"Content-Type": "text/html; charset=utf-8", **_TRANSCRIPT_HEADERS}
    state, manager = _transcript_roles(doc)
    if not manager or not hmac.compare_digest(str(request.form.get("csrf", "")), _transcript_csrf(token)):
        return "Not allowed", 403, {"Content-Type": "text/plain", **_PRIVATE_HEADERS}
    try:
        db_transcripts.delete_one({"_id": token})
        db_transcript_files.delete_many({"token": token})
    except Exception as e:
        print(f"[Transcript Delete Error] {e}")
        return "Could not delete it. Please try again.", 500, {"Content-Type": "text/plain", **_PRIVATE_HEADERS}
    return redirect(url_for("ticket_transcript", token=token))


@app.route("/t/<token>/f/<int:n>")
def ticket_transcript_file(token, n):
    """A picture somebody sent in the ticket. Discord links expire, so the bot saved a copy. Private transcripts check access here too."""
    doc = None
    private = False
    if _TRANSCRIPT_TOKEN.match(token) and 0 <= n < 100 and db_transcript_files is not None:
        try:
            owner_doc = _load_transcript(token, {"guild": 1, "access": 1, "viewers": 1})
            if owner_doc is not None:
                state, _ = _transcript_roles(owner_doc)
                if state != "ok":
                    return "Not found", 404, {"Content-Type": "text/plain", **_PRIVATE_HEADERS}
                private = owner_doc.get("access") == "private"
                doc = db_transcript_files.find_one({"_id": f"{token}:{n}"})
        except Exception as e:
            print(f"[Transcript File Error] {e}")
    if not doc or doc.get("mime") not in ("image/png", "image/jpeg", "image/gif", "image/webp"):
        return "Not found", 404, {"Content-Type": "text/plain", **_TRANSCRIPT_HEADERS}
    headers = {**_TRANSCRIPT_HEADERS, "Content-Type": doc["mime"], "Cache-Control": "private, no-store" if private else "private, max-age=86400", "Content-Security-Policy": "default-src 'none'; sandbox"}
    return bytes(doc["data"]), 200, headers


# =====================================================================
# TICKET DASHBOARD (for server admins and owners, not only the bot owner)
# The website never touches Discord for this. It queues a job, the bot does the work and checks AGAIN
# that the person is an Administrator (or the owner) of that server.
# =====================================================================
_DASH_LOG = {}
DASH_JOB_TYPES = ("ticket_scan", "ticket_apply", "server_apply")


def _dash_uid():
    user = session.get("user") or {}
    return str(user["id"]) if user.get("id") else None


def _dash_servers(uid: str) -> list:
    """The servers where this person is Administrator or owner. Saved when they signed in with Discord."""
    if db_settings is None:
        return []
    try:
        doc = db_settings.find_one({"_id": f"webguilds:{uid}"}) or {}
        return list(doc.get("guilds") or [])
    except Exception as e:
        print(f"[Ticket Dashboard Error] {e}")
        return []


def _dash_gid(raw) -> str:
    gid = str(raw or "").strip()
    return gid if gid.isdigit() and 15 <= len(gid) <= 21 else ""


def _dash_allowed(uid: str, gid: str) -> bool:
    return uid in OWNER_IDS or any(g.get("id") == gid for g in _dash_servers(uid))


def _dash_guard(gid_raw):
    """Returns (uid, gid, error_response). One place for the login, rate limit and permission checks."""
    uid = _dash_uid()
    if not uid:
        return None, None, (jsonify({"success": False, "error": "Please log in with Discord first."}), 401)
    if not _rate_ok(_DASH_LOG, uid, 30, 60):
        return None, None, (jsonify({"success": False, "error": "Too many requests. Wait a moment."}), 429)
    gid = _dash_gid(gid_raw)
    if not gid:
        return None, None, (jsonify({"success": False, "error": "That is not a server ID. Right-click the server in Discord and press Copy Server ID."}), 400)
    if not _dash_allowed(uid, gid):
        return None, None, (jsonify({"success": False, "error": "You need the Administrator permission, or to own that server. If you just got it, sign in again.", "relogin": True}), 403)
    return uid, gid, None


def _dash_queue(uid: str, jtype: str, params: dict):
    if db_owner_jobs is None:
        return jsonify({"success": False, "error": "No database connection."}), 503
    if db_owner_jobs.count_documents({"by": uid, "type": {"$in": list(DASH_JOB_TYPES)}, "status": {"$in": ["pending", "running"]}}) >= 3:
        return jsonify({"success": False, "error": "You already have jobs waiting. Wait for them to finish."}), 429
    jid = uuid.uuid4().hex[:12]
    db_owner_jobs.insert_one({"jid": jid, "type": jtype, "params": params, "by": uid, "status": "pending", "result": "",
                              "created_at": datetime.now(timezone.utc).timestamp()})
    print(f"[Ticket Dashboard] {uid} queued {jtype} ({jid})")
    wake.poke()
    return jsonify({"success": True, "id": jid})


@app.route("/api/ticketdash/servers")
def api_ticketdash_servers():
    uid = _dash_uid()
    if not uid:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    servers = _dash_servers(uid)
    known = None
    try:
        g = (db_settings.find_one({"_id": "owner_guilds"}) or {}) if db_settings is not None else {}
        ids = {x.get("id") for x in g.get("guilds", [])}
        known = ids if 0 < len(ids) < 100 else None  # the bot only lists its first 100 servers
    except Exception:
        pass
    out = [{"id": s["id"], "name": s.get("name", ""), "icon": s.get("icon") or "", "owner": bool(s.get("owner")),
            "bot_in": (s["id"] in known) if known is not None else None} for s in servers]
    return jsonify({"success": True, "servers": out, "loaded": bool(servers) or uid in OWNER_IDS})


@app.route("/api/ticketdash/scan", methods=["POST"])
def api_ticketdash_scan():
    data = request.get_json(silent=True) or {}
    uid, gid, err = _dash_guard(data.get("guild_id"))
    if err:
        return err
    return _dash_queue(uid, "ticket_scan", {"guild_id": gid})


@app.route("/api/ticketdash/scan/<gid>")
def api_ticketdash_scan_result(gid):
    uid, gid, err = _dash_guard(gid)
    if err:
        return err
    doc = db_settings.find_one({"_id": f"ticketscan:{gid}"}) if db_settings is not None else None
    if not doc:
        return jsonify({"success": False, "error": "Not scanned yet."}), 404
    doc.pop("_id", None)
    doc.pop("by", None)
    return jsonify({"success": True, "scan": doc})


@app.route("/api/ticketdash/job/<jid>")
def api_ticketdash_job(jid):
    uid = _dash_uid()
    if not uid:
        return jsonify({"status": "missing"}), 401
    job = db_owner_jobs.find_one({"jid": str(jid), "by": uid, "type": {"$in": list(DASH_JOB_TYPES)}}) if db_owner_jobs is not None else None
    if not job:
        return jsonify({"status": "missing"}), 404
    return jsonify({"status": job["status"], "result": job.get("result", "")})


def _dash_spec(v, parent: bool = False) -> dict:
    """Keeps only the fields the bot understands, with safe types and lengths."""
    if not isinstance(v, dict) or v.get("mode") not in ("existing", "new"):
        return {}
    out = {"mode": v["mode"]}
    if v["mode"] == "existing":
        out["id"] = str(v.get("id", ""))[:25]
    else:
        out["name"] = str(v.get("name", ""))[:100]
    if parent:
        p = v.get("parent")
        p = p if isinstance(p, dict) and p.get("mode") in ("none", "existing", "new") else {"mode": "none"}
        out["parent"] = {"mode": p["mode"], "id": str(p.get("id", ""))[:25], "name": str(p.get("name", ""))[:100]}
    return out


@app.route("/api/ticketdash/server", methods=["POST"])
def api_ticketdash_server():
    """Welcome messages, auto roles and role buttons. Same checks as the ticket setup; the bot checks again."""
    data = request.get_json(silent=True) or {}
    uid, gid, err = _dash_guard(data.get("guild_id"))
    if err:
        return err
    w = data.get("welcome") if isinstance(data.get("welcome"), dict) else {}
    welcome = {}
    for kind in ("join", "leave"):
        k = w.get(kind)
        if isinstance(k, dict):
            item = {"on": bool(k.get("on")), "message": str(k.get("message", ""))[:1500], "channel": _dash_spec(k.get("channel"), parent=True)}
            if item["on"] and not item["channel"]:
                return jsonify({"success": False, "error": f"Choose the channel for the {kind} message, or turn it off."}), 400
            welcome[kind] = item
    if isinstance(w.get("dm"), str):
        welcome["dm"] = w["dm"][:1000]
    params = {"guild_id": gid, "welcome": welcome}
    ml = data.get("messagelog") if isinstance(data.get("messagelog"), dict) else None
    if ml is not None:
        log = {"on": bool(ml.get("on")), "channel": _dash_spec(ml.get("channel"), parent=True)}
        if log["on"] and not log["channel"]:
            return jsonify({"success": False, "error": "Choose the channel for the message log, or turn it off."}), 400
        params["messagelog"] = log
    if isinstance(data.get("autoroles"), list):
        params["autoroles"] = [x for x in (_dash_gid(r) for r in data["autoroles"][:25]) if x]
    pn = data.get("panel") if isinstance(data.get("panel"), dict) else {}
    if pn.get("post"):
        roles = []
        for r in (pn.get("roles") if isinstance(pn.get("roles"), list) else [])[:25]:
            if isinstance(r, dict) and _dash_gid(r.get("id")):
                roles.append({"id": _dash_gid(r["id"]), "label": str(r.get("label", ""))[:80], "emoji": str(r.get("emoji", ""))[:60]})
        chan = _dash_spec(pn.get("channel"), parent=True)
        if not roles or not chan:
            return jsonify({"success": False, "error": "Choose a channel and at least one role for the role buttons, or turn them off."}), 400
        params["panel"] = {"post": True, "title": str(pn.get("title", ""))[:250], "description": str(pn.get("description", ""))[:2000],
                           "mode": "verify" if pn.get("mode") == "verify" else "toggle", "channel": chan, "roles": roles}
    dele = data.get("delete_panels") if isinstance(data.get("delete_panels"), list) else []
    params["delete_panels"] = [d for d in dele[:15] if isinstance(d, str) and re.fullmatch(r"[a-z0-9]{4,12}", d)]
    am = data.get("automod") if isinstance(data.get("automod"), dict) else None
    if am is not None:
        import guard_rules
        auto = {}
        if isinstance(am.get("mediaonly"), list):
            auto["mediaonly"] = guard_rules.clean_media_rules(am["mediaonly"])
            if am["mediaonly"] and not auto["mediaonly"]:
                return jsonify({"success": False, "error": "The media-only settings are not valid."}), 400
        if isinstance(am.get("slowmode"), list):
            auto["slowmode"] = guard_rules.clean_slow_rules(am["slowmode"])
            if am["slowmode"] and not auto["slowmode"]:
                return jsonify({"success": False, "error": "The slowmode settings are not valid. The flooded speed must be higher than the calm speed."}), 400
        if auto:
            params["automod"] = auto
    return _dash_queue(uid, "server_apply", params)


@app.route("/api/ticketdash/apply", methods=["POST"])
def api_ticketdash_apply():
    data = request.get_json(silent=True) or {}
    uid, gid, err = _dash_guard(data.get("guild_id"))
    if err:
        return err
    s = data.get("settings") if isinstance(data.get("settings"), dict) else {}
    settings = {}
    if isinstance(s.get("welcome"), str):
        settings["welcome"] = s["welcome"][:1000]
    for key, lo, hi in (("limit", 1, 10), ("autoclose_hours", 0, 720)):
        try:
            if key in s:
                settings[key] = max(lo, min(hi, int(s[key])))
        except (TypeError, ValueError):
            pass
    for key in ("claim", "user_close", "transcript_private"):
        if isinstance(s.get(key), bool):
            settings[key] = s[key]
    pn = data.get("panel") if isinstance(data.get("panel"), dict) else {}
    panel = {"post": bool(pn.get("post")), "title": str(pn.get("title", ""))[:250], "description": str(pn.get("description", ""))[:2000],
             "button_label": str(pn.get("button_label", ""))[:80], "channel": _dash_spec(pn.get("channel"), parent=True)}
    params = {"guild_id": gid, "category": _dash_spec(data.get("category")), "staff_role": _dash_spec(data.get("staff_role")),
              "log_channel": _dash_spec(data.get("log_channel"), parent=True), "settings": settings, "panel": panel}
    if not (params["category"] and params["staff_role"] and params["log_channel"]):
        return jsonify({"success": False, "error": "Choose the category, the staff role and the transcript channel first."}), 400
    if panel["post"] and not panel["channel"]:
        return jsonify({"success": False, "error": "Choose the channel for the panel, or turn the panel off."}), 400
    return _dash_queue(uid, "ticket_apply", params)


@app.route("/api/owner/overview")
@owner_only
def api_owner_overview():
    out = {"maintenance": get_maintenance(), "free_mode": get_free_mode(), "theme": get_site_theme(), "limits": _limit_settings(raw=True),
           "themes": sorted(SITE_THEMES), "db": db_owner_jobs is not None,
           "counts": {}, "guilds": [], "bot_online": False, "jobs": [], "trivia": {"enabled": True, "channel_id": "1569115319820230726", "interval": 30, "next_at": 0}}
    if db_settings is not None:
        try:
            t = db_settings.find_one({"_id": "trivia_event"}) or {}
            out["trivia"] = {"enabled": bool(t.get("enabled", True)), "channel_id": str(t.get("channel_id") or "1569115319820230726"),
                             "interval": int(t.get("interval") or 30), "next_at": float(t.get("next_at") or 0)}
            g = db_settings.find_one({"_id": "owner_guilds"}) or {}
            out["guilds"] = g.get("guilds", [])
            out["bot_online"] = (datetime.now(timezone.utc).timestamp() - float(g.get("updated_at", 0))) < 180
        except Exception as e:
            print(f"[Owner Overview Error] {e}")
    try:
        out["counts"] = {
            "premium": db_premium.count_documents({}) if db_premium is not None else 0,
            "staff": db_premium.count_documents({"staff": True}) if db_premium is not None else 0,
            "website_users": db_web_users.count_documents({}) if db_web_users is not None else 0,
            "designs": db_designs.count_documents({}) if db_designs is not None else 0,
            "codes": db_promos.count_documents({}) if db_promos is not None else 0,
        }
        if db_owner_jobs is not None:
            out["jobs"] = [{"id": j["jid"], "type": j["type"], "status": j["status"], "result": j.get("result", ""),
                            "at": j.get("created_at", 0)}
                           for j in db_owner_jobs.find({}).sort("created_at", -1).limit(15)]
    except Exception as e:
        print(f"[Owner Counts Error] {e}")
    return jsonify(out)


RENDER_FREE_GB = 5.0     # Render's free plan: 5 GB of outgoing traffic a month


def _health_warnings(online: bool, age: float, h: dict, month_gb, errors_recent: int, queue: dict) -> list:
    out = []
    if not online:
        out.append({"level": "bad", "text": "The bot has not reported for " + (f"{int(age // 60)} minutes" if age < 36000 else "a long time") + ". It may be asleep, crashed, or suspended by Render."})
        return out
    if h.get("down"):
        out.append({"level": "bad", "text": "A background task has stopped: " + ", ".join(h["down"]) + ". A restart will start it again."})
    if h.get("lat") is not None and h["lat"] > 1000:
        out.append({"level": "warn", "text": f"Discord is answering slowly ({h['lat']} ms)."})
    if h.get("mem") and h["mem"] > 400:
        out.append({"level": "warn" if h["mem"] < 470 else "bad", "text": f"The bot uses {h['mem']:.0f} MB of the 512 MB on Render's free plan."})
    bw = h.get("bw") if isinstance(h.get("bw"), dict) else None
    try:
        bw_lvl = int(bw.get("lvl") or 0) if bw else 0
        used_gb = float(bw.get("mb") or 0) / 1024 if bw else 0.0
        bw_lim = float(bw.get("gb") or RENDER_FREE_GB) if bw else RENDER_FREE_GB
    except (TypeError, ValueError):
        bw, bw_lvl = None, 0                      # a garbled report from the bot must never break the whole page
    if bw and bw_lvl >= 1:
        bw_lvl = min(bw_lvl, 3)
        texts = {1: "Traffic warning: nothing is slowed down yet.",
                 2: "Bandwidth saver is on: background work runs about 4 times slower, so website buttons can take up to half a minute.",
                 3: "Bandwidth is critical: background work runs about 12 times slower and optional reading is skipped."}
        out.append({"level": "warn" if bw_lvl == 1 else "bad", "text": f"The bot has sent about {used_gb:.2f} GB of Render's {bw_lim:g} GB this month ({bw.get('pct')}%). " + texts[bw_lvl]})
    elif month_gb is not None and month_gb > RENDER_FREE_GB * 0.7:
        out.append({"level": "bad" if month_gb > RENDER_FREE_GB else "warn", "text": f"At this speed the database traffic alone reaches about {month_gb:.1f} GB a month. Render's free limit is {RENDER_FREE_GB:.0f} GB."})
    if errors_recent:
        out.append({"level": "warn", "text": f"{errors_recent} error{'s' if errors_recent != 1 else ''} in the last hour. See the list below."})
    if queue.get("waiting", 0) > 10 or queue.get("oldest_wait", 0) > 120:
        out.append({"level": "warn", "text": "Website jobs are waiting for the bot longer than usual."})
    return out


@app.route("/api/owner/health")
@owner_only
def api_owner_health():
    """The Bot health tab: what the bot reported in its last once-a-minute message, plus a few checks the website does itself."""
    import time as _time
    now = datetime.now(timezone.utc).timestamp()
    out = {"success": True, "now": now, "limit_gb": RENDER_FREE_GB, "online": False, "age": None, "health": {}, "errors": [], "egress": {"history": [], "top": [], "month_gb": None},
           "queue": {"waiting": 0, "running": 0, "oldest_wait": 0, "failed_recent": 0}, "site": {"db": False, "db_ms": None}, "warnings": []}
    if db_settings is None:
        out["warnings"] = [{"level": "bad", "text": "The website has no database connection."}]
        return jsonify(out)
    try:
        t0 = _time.perf_counter()
        g = db_settings.find_one({"_id": "owner_guilds"}, {"guilds": 0}) or {}
        out["site"] = {"db": True, "db_ms": round((_time.perf_counter() - t0) * 1000)}
    except Exception as e:
        print(f"[Owner Health Error] {e}")
        out["warnings"] = [{"level": "bad", "text": "The website could not read the database."}]
        return jsonify(out)
    seen = float(g.get("updated_at") or 0)
    out["age"] = round(now - seen) if seen else None
    out["online"] = bool(seen) and now - seen < 180
    h = g.get("health") if isinstance(g.get("health"), dict) else {}
    out["health"] = h
    out["errors"] = [e for e in (g.get("health_errors") or []) if isinstance(e, dict)][-15:]
    eg = g.get("health_egress") if isinstance(g.get("health_egress"), dict) else {}
    hist = [e for e in (eg.get("history") or []) if isinstance(e, dict) and isinstance(e.get("mb"), (int, float))][-24:]
    # speed in MB per hour from the finished hours, plus the hour that is still running (if it has run long enough to mean something)
    mb = sum(float(e["mb"]) for e in hist)
    hrs = sum(max(float(e.get("hours") or 1), 0.01) for e in hist)
    if float(h.get("eg_h") or 0) >= 0.25:
        mb += float(h.get("eg_mb") or 0)
        hrs += float(h["eg_h"])
    month_gb = round(mb / hrs * 24 * 30 / 1024, 2) if hrs >= 0.25 else None
    out["egress"] = {"history": hist, "top": eg.get("top") or [], "month_gb": month_gb, "now_mb": h.get("eg_mb"), "now_hours": h.get("eg_h")}
    if db_owner_jobs is not None:
        try:
            out["queue"]["waiting"] = db_owner_jobs.count_documents({"status": "pending"})
            out["queue"]["running"] = db_owner_jobs.count_documents({"status": "running"})
            oldest = db_owner_jobs.find_one({"status": "pending"}, {"created_at": 1}, sort=[("created_at", 1)])
            out["queue"]["oldest_wait"] = max(0, round(now - float(oldest.get("created_at") or now))) if oldest else 0
            out["queue"]["failed_recent"] = db_owner_jobs.count_documents({"status": "error", "finished_at": {"$gt": now - 3600}})
        except Exception as e:
            print(f"[Owner Health Queue Error] {e}")
    recent = sum(int(e.get("n") or 1) for e in out["errors"] if now - float(e.get("at") or 0) < 3600)
    out["warnings"] = _health_warnings(out["online"], out["age"] or 0, h, month_gb, recent, out["queue"])
    return jsonify(out)


@app.route("/api/owner/antiraid")
@owner_only
def api_owner_antiraid():
    """What the bot saved about the anti-raid shield: settings, lock state and the channel and role lists."""
    import guard_rules
    doc = {}
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": "antiraid"}) or {}
        except Exception as e:
            print(f"[Owner Anti-Raid Error] {e}")
    cfg = guard_rules.clean_raid_config(doc.get("config"))
    st = doc.get("state") if isinstance(doc.get("state"), dict) else {}
    lists = doc.get("lists") if isinstance(doc.get("lists"), dict) else {}
    return jsonify({"success": True, "guild_id": "1284513257574629458", "seen": bool(doc), "updated": doc.get("updated") or 0,
                    "config": dict(cfg, alert_channel_id=str(cfg["alert_channel_id"] or ""), alert_role_id=str(cfg["alert_role_id"] or ""),
                                   skip_channel_ids=[str(x) for x in cfg["skip_channel_ids"]]),
                    "state": {"locked": bool(st.get("locked")), "since": st.get("since") or 0, "unlock_at": st.get("unlock_at") or 0,
                              "reason": str(st.get("reason") or "")[:300], "by": str(st.get("by") or "")[:100], "partial": str(st.get("partial") or "")[:300]},
                    "channels": (lists.get("channels") or [])[:250], "roles": (lists.get("roles") or [])[:200]})


# -------------------------------------------------------------
# STAFF PANEL: staff (and the owner) can moderate through the bot and lock or unlock the website
# -------------------------------------------------------------
_STAFF_LOG = {}
_STAFF_LOCK_LOG = {}
_STAFF_CFG = {"at": 0.0, "guilds": []}
STAFF_JOB_SPECS = {
    "staff_mod": {"guild_id", "user_id", "action", "reason", "duration", "message", "delete_days"},
    "staff_channel": {"guild_id", "channel_id", "action", "duration"},
    "staff_cases": {"guild_id", "user_id"},
    "staff_case_remove": {"guild_id", "case_id"},
}
STAFF_MOD_ACTIONS = ("warn", "mute", "unmute", "kick", "ban", "unban")
STAFF_CHANNEL_ACTIONS = ("lock", "unlock", "slowmode")


def get_staff_guild_ids() -> list:
    """The servers the owner switched on for the Staff panel."""
    now = datetime.now().timestamp()
    if now - _STAFF_CFG["at"] < 15:
        return _STAFF_CFG["guilds"]
    ids = []
    if db_settings is not None:
        try:
            ids = [str(g) for g in ((db_settings.find_one({"_id": "staff_panel"}) or {}).get("guilds") or [])]
        except Exception as e:
            print(f"[Staff Panel Settings Error] {e}")
            ids = _STAFF_CFG["guilds"]
    _STAFF_CFG["at"], _STAFF_CFG["guilds"] = now, ids
    return ids


def _owner_guild_docs() -> list:
    try:
        return list((db_settings.find_one({"_id": "owner_guilds"}) or {}).get("guilds", [])) if db_settings is not None else []
    except Exception as e:
        print(f"[Staff Guild List Error] {e}")
        return []


@app.route("/api/staff/overview")
@staff_only
def api_staff_overview():
    allowed = set(get_staff_guild_ids())
    guilds = [{"id": g["id"], "name": g.get("name", g["id"]), "channels": g.get("channels", [])[:300]}
              for g in _owner_guild_docs() if str(g.get("id")) in allowed]
    seen = {g["id"] for g in guilds}
    guilds += [{"id": i, "name": f"Server {i[-4:]}", "channels": [], "offline": True} for i in sorted(allowed - seen)]   # switched on, but the bot has not listed it yet
    m = get_maintenance()
    doc = (db_settings.find_one({"_id": "maintenance"}) or {}) if db_settings is not None else {}
    by = str(doc.get("by") or "")
    by_name = ((_web_user(by) or {}).get("name") if by.isdigit() else None) or (by or "")
    resp = jsonify({"success": True, "guilds": guilds,
                    "lockdown": {"on": bool(m["on"]), "message": str(doc.get("message") or ""), "by": by_name, "at": doc.get("at"),
                                 "auto": sec_level() >= 4}})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/staff/lockdown", methods=["POST"])
@staff_only
def api_staff_lockdown():
    if not request.is_json:
        return jsonify({"success": False, "error": "Bad request."}), 400
    me = str(session["user"]["id"])
    if not _rate_ok(_STAFF_LOCK_LOG, me, 20, 60):      # its own limit: busy moderating must never stop someone from lifting the lock
        return jsonify({"success": False, "error": "Too many actions. Wait a moment."}), 429
    data = request.get_json(silent=True) or {}
    on = bool(data.get("on"))
    message = str(data.get("message") or "").strip()[:300]
    if not on and sec_level() >= 4:
        return jsonify({"success": False, "error": "The automatic security lockdown is on. Only the owner can lift it, in the Security tab."}), 409
    if db_settings is None:
        return jsonify({"success": False, "error": "No database connection."}), 503
    try:
        db_settings.update_one({"_id": "maintenance"}, {"$set": {"on": on, "message": message, "by": me,
                               "at": datetime.now(timezone.utc).timestamp()}}, upsert=True)
    except Exception as e:
        print(f"[Staff Lockdown Error] {e}")
        return jsonify({"success": False, "error": "Could not save. Try again."}), 500
    _MAINT["at"] = 0.0
    print(f"[Staff Panel] {me} {'locked' if on else 'unlocked'} the website")
    return jsonify({"success": True, "on": on})


# ---------------------------------------------------------------- Partnership workspaces
# The database is the source of truth. Every route below re-checks who the person is and what they may do on the
# server, and the workspace always comes from their verified membership, never from anything the page claims.
_PARTNER_LOG = {}
_PARTNER_OWNER_LOG = {}


def _partner_job(jtype: str, params: dict, by: str) -> str:
    """Asks the bot to do the Discord part (post, DM, roles). The database change was already made here, so a slow or
    offline bot never loses anything: roles are always recomputed from the database."""
    if db_owner_jobs is None:
        return ""
    jid = uuid.uuid4().hex[:12]
    try:
        db_owner_jobs.insert_one({"jid": jid, "type": jtype, "params": params, "by": str(by), "status": "pending",
                                  "result": "", "created_at": datetime.now(timezone.utc).timestamp()})
        wake.poke()
    except Exception as e:
        print(f"[Partnership Job Error] {e}")
        return ""
    return jid


def partner_api(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*args, **kwargs):
        uid = str((session.get("user") or {}).get("id", ""))
        if not uid:
            return jsonify({"success": False, "error": "Log in with Discord first."}), 401
        if request.method != "GET" and not request.is_json:
            return jsonify({"success": False, "error": "Bad request."}), 400
        if not _rate_ok(_PARTNER_LOG, uid, 90, 60):
            return jsonify({"success": False, "error": "Too many requests. Wait a moment."}), 429
        try:
            return fn(uid, *args, **kwargs)
        except partners.PartnerError as e:
            return jsonify({"success": False, "error": e.message}), e.status
    return wrapper


def partner_owner_api(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*args, **kwargs):
        actor = str((session.get("user") or {}).get("id", ""))
        if request.method != "GET" and not request.is_json:
            return jsonify({"success": False, "error": "Bad request."}), 400
        if not _rate_ok(_PARTNER_OWNER_LOG, actor, 120, 60):
            return jsonify({"success": False, "error": "Too many requests. Wait a moment."}), 429
        try:
            return fn(actor, *args, **kwargs)
        except partners.PartnerError as e:
            return jsonify({"success": False, "error": e.message}), e.status
    return wrapper


def _applicant_app(a):
    """What the applicant may see of their own application (no reviewer ids, no delivery errors)."""
    if not a:
        return None
    v = partners.pub_app(a)
    for k in ("reviewed_by", "notify_error", "posted", "user_id"):
        v.pop(k, None)
    thread = v.get("thread") or []
    v["awaiting_answer"] = a.get("status") == "pending" and bool(thread) and thread[-1].get("from") == "admin"
    return v


@app.route("/api/partner/me")
@partner_api
def api_partner_me(uid):
    can, why = partners.apply_status(PS, uid)
    wss = []
    for ws, m in partners.my_workspaces(PS, uid):
        st = partners.effective_status(ws)
        wss.append(dict(partners.pub_ws(ws), role=m.get("role"), perms=m.get("perms") or {}, message=partners.STATE_MESSAGES.get(st, "")))
    pairs = partners.my_invites(PS, uid)
    names = _names_fast([i.get("invited_by") for i, _ in pairs]) if pairs else {}
    invites = [dict(partners.pub_invite(i), workspace=w.get("name", ""), invited_by_name=names.get(str(i.get("invited_by")), "")) for i, w in pairs]
    user = session.get("user") or {}
    ban = partners.get_ban(PS, uid)
    return jsonify({"success": True, "user": {"id": uid, "username": user.get("username", "")}, "banned": ban is not None,
                    "application": _applicant_app(partners.latest_application(PS, uid)), "can_apply": can, "apply_reason": why,
                    "workspaces": wss, "invites": invites, "limits": {"fields": {k: [v[1], v[2]] for k, v in partners.APP_FIELDS.items()}}})


@app.route("/api/partner/apply", methods=["POST"])
@partner_api
def api_partner_apply(uid):
    data = request.get_json(silent=True) or {}
    a = partners.submit_application(PS, uid, data)         # the account id always comes from the login, never from the form
    _partner_job("partner_notify", {"app_id": a["_id"]}, uid)
    return jsonify({"success": True, "application": _applicant_app(a)})


@app.route("/api/partner/reply", methods=["POST"])
@partner_api
def api_partner_reply(uid):
    data = request.get_json(silent=True) or {}
    a = partners.latest_application(PS, uid)
    if not a or a.get("status") != "pending":
        raise partners.PartnerError("You have no application waiting for an answer.", 409)
    partners.applicant_reply(PS, uid, a["_id"], data.get("text"))
    _partner_job("partner_reply", {"app_id": a["_id"]}, uid)
    return jsonify({"success": True, "application": _applicant_app(partners.latest_application(PS, uid))})


@app.route("/api/partner/invite/respond", methods=["POST"])
@partner_api
def api_partner_invite_respond(uid):
    data = request.get_json(silent=True) or {}
    accept = data.get("accept") is True
    ws = partners.respond_invite(PS, uid, str(data.get("id", "")), accept)
    if accept:
        _partner_job("partner_roles", {"user_ids": [uid]}, uid)
    return jsonify({"success": True, "accepted": accept, "workspace": (ws or {}).get("name", "")})


@app.route("/api/partner/ws/<ws_id>")
@partner_api
def api_partner_ws(uid, ws_id):
    acc = partners.get_access(PS, uid, str(ws_id))
    if acc["state"] == "none":                              # same answer for "does not exist" and "not yours"
        return jsonify({"success": False, "error": "That workspace does not exist or you are not part of it."}), 404
    ws, m = acc["ws"], acc["member"]
    st = partners.effective_status(ws)
    base = {"success": True, "you": uid, "workspace": partners.pub_ws(ws), "role": m.get("role"), "perms": m.get("perms") or {},
            "state": st, "message": partners.STATE_MESSAGES.get(st, "")}
    if acc["state"] != "ok":
        return jsonify(base)                                 # a suspended or closed workspace shows its status and nothing else
    owner = m.get("role") == "owner"
    members = partners.list_members(PS, ws["_id"])
    projects = partners.list_projects(PS, ws["_id"], m)
    invites = partners.list_invites(PS, ws["_id"]) if owner else []
    builds = partners.list_builds(PS, ws["_id"], m)
    can_build, build_note, _w, _m = partners.build_access(PS, uid, ws["_id"])
    names = _names_fast([x["user_id"] for x in members] + [i["user_id"] for i in invites] + [a for p in projects for a in p.get("assignees", [])]
                        + [b["user_id"] for b in builds] + [b.get("decided_by", "") for b in builds if b.get("decided_by")])
    base.update({
        "members": [dict(partners.pub_member(x), name=names.get(x["user_id"], "")) for x in members],
        "invites": [dict(partners.pub_invite(i), name=names.get(i["user_id"], "")) for i in invites],
        "projects": [dict(partners.pub_project(p), assignee_names=[names.get(a, a) for a in p.get("assignees", [])]) for p in projects],
        "builds": [dict(partners.pub_build(b), name=names.get(b["user_id"], ""), decided_name=names.get(b.get("decided_by", ""), "")) for b in builds],
        "settings": {"require_approval": partners.require_approval(ws), "require_client": partners.require_client(ws)}, "build_note": build_note,
        "can": {"owner": owner, "manage_projects": partners._can_manage(m), "all_projects": partners._can_see_all(m),
                "approve_builds": partners.is_approver(m), "build": bool(can_build)},
        "project_statuses": list(partners.PROJECT_STATUSES), "perm_labels": partners.PERM_LABELS,
        "free_build": bool(owner or (m.get("perms") or {}).get("free_build"))})
    return jsonify(base)


def _partner_build_submit(uid, ws, data):
    """A build made from the Workspace tab: free, logged to the workspace, and held for approval when the owner asked for that."""
    ok, why, _w, _m = partners.build_access(PS, uid, ws["_id"])
    if not ok:
        raise partners.PartnerError(why, 403)
    target = str(data.get("target_server_id", "")).strip()
    if target in get_blacklist()["guilds"]:
        raise partners.PartnerError("This server is blocked from using Template Engine.", 403)
    layout = data.get("layout")
    is_premium = is_user_premium(uid)
    build_mode = "add" if (is_premium and data.get("build_mode") == "add") else "rebuild"
    ok, took = cooldown_take(uid)
    if not ok:
        cfg = get_submit_cooldown(is_premium)
        return jsonify({"success": False, "retry_after": took,
                        "error": f"You can submit {cfg['max']} design{'s' if cfg['max'] != 1 else ''} every {cfg['minutes']} minute{'s' if cfg['minutes'] != 1 else ''}. Try again in {_fmt_wait(took)}."}), 429
    server_name = str(data.get("server_name") or "Custom Server")[:80]
    prompt_text = str(data.get("prompt") or "No prompt description provided.")[:900]
    blueprint = {"submitting_user_id": uid, "target_server_id": target, "server_name": server_name, "prompt": prompt_text,
                 "is_premium": is_premium, "build_mode": build_mode, "layout": layout}
    try:
        doc = partners.create_build(PS, uid, ws["_id"], {
            "target_server_id": target, "blueprint": blueprint, "server_name": server_name, "prompt": prompt_text, "build_mode": build_mode, "client": data.get("client"),
            "categories": data.get("categories_count", 0), "channels": data.get("channels_count", 0), "roles": data.get("roles_count", 0)})
    except Exception:
        cooldown_refund(uid, took)
        raise
    waiting = doc["status"] == "awaiting_approval"
    approval = "Waiting for approval" if waiting else ("Approved automatically (approver)" if doc.get("auto_approved") else "Not required")
    embed = {
        "title": "Workspace Build Submitted",
        "description": ai_brain.log_description([
            ("Workspace", ws.get("studio") or ws.get("name") or ws["_id"]),
            ("User", f"<@{uid}>"), ("User ID", uid), ("Account Age", ai_brain.calculate_account_age(uid)),
            ("Target Server ID", target), ("Categories", data.get("categories_count", 0)), ("Channels", data.get("channels_count", 0)),
            ("Roles", data.get("roles_count", 0)), ("Build Mode", "Add to existing server" if build_mode == "add" else "Rebuild from scratch"),
            ("Approval", approval)] + ([("Client", doc["client"])] if doc.get("client") else []) + [("Prompt", prompt_text)]),
        "color": 0xB4A7F5, "footer": {"text": brand.apply("Template Engine Infrastructure Log")},
        "timestamp": ai_brain.datetime.now(ai_brain.timezone.utc).isoformat()}
    channel_id = PREMIUM_DESIGN_CHANNEL_ID if is_premium else NON_PREMIUM_DESIGN_CHANNEL_ID
    message_id, error = _post_design_log(channel_id, embed, dict(blueprint, workspace_id=ws["_id"], workspace_build_id=doc["_id"],
                                                                  workspace_name=ws.get("studio") or ws.get("name") or ""))
    if error or not message_id:
        partners.fail_delivery(PS, doc["_id"], error or "The log message could not be sent.")
        cooldown_refund(uid, took)
        return jsonify({"success": False, "error": f"Your design was not sent. {error or 'Please try again later.'} Please try again later."}), 502
    partners.attach_delivery(PS, doc["_id"], channel_id, message_id)
    if waiting:
        _partner_job("partner_build_notify", {"build_id": doc["_id"]}, uid)
    if isinstance(layout, dict):
        save_design(uid, "submitted", server_name, layout, {"build_mode": build_mode, "target_server_id": target, "workspace": ws["_id"]})
    return jsonify({"success": True, "is_premium": is_premium, "build_id": message_id, "workspace_build_id": doc["_id"],
                    "awaiting_approval": waiting, "message": "Waiting for approval." if waiting else "Design submitted successfully!"}), 200


@app.route("/api/partner/ws/<ws_id>/<action>", methods=["POST"])
@partner_api
def api_partner_ws_action(uid, ws_id, action):
    data = request.get_json(silent=True) or {}
    acc = partners.get_access(PS, uid, str(ws_id))
    if acc["state"] == "none":
        return jsonify({"success": False, "error": "That workspace does not exist or you are not part of it."}), 404
    ws, m = acc["ws"], acc["member"]
    owner = m.get("role") == "owner"
    if action == "leave":
        partners.leave_workspace(PS, ws["_id"], uid)
        _partner_job("partner_roles", {"user_ids": [uid]}, uid)
        return jsonify({"success": True})
    if acc["state"] != "ok":
        raise partners.PartnerError(partners.STATE_MESSAGES.get(partners.effective_status(ws)) or "This workspace is not active.", 403)
    if action in ("invite", "revoke_invite", "remove_member", "set_perms", "settings") and not owner:
        raise partners.PartnerError("Only the workspace owner can do that.", 403)
    if action == "settings":
        if "require_approval" in data:                                    # only the switches that were sent are changed
            partners.set_require_approval(PS, ws["_id"], bool(data.get("require_approval")), uid)
        if "require_client" in data:
            partners.set_require_client(PS, ws["_id"], bool(data.get("require_client")), uid)
        fresh = PS.workspaces.find_one({"_id": ws["_id"]}) or ws
        return jsonify({"success": True, "settings": {"require_approval": partners.require_approval(fresh), "require_client": partners.require_client(fresh)}})
    if action == "build":
        return _partner_build_submit(uid, ws, data)
    if action == "build_decide":
        bid = str(data.get("id", ""))
        b0 = PS.builds.find_one({"_id": bid, "ws": ws["_id"]}, {"blueprint": 0})
        if b0 and b0.get("status") == "awaiting_approval" and not b0.get("message_id"):
            raise partners.PartnerError("This build is still being sent to the bot. Try again in a moment.", 409)
        b = partners.decide_build(PS, ws["_id"], bid, uid, bool(data.get("approve")), data.get("note", ""))
        _partner_job("partner_build_decision", {"build_id": b["_id"]}, uid)      # builds it (or tells the person it was declined)
        return jsonify({"success": True, "build": partners.pub_build(b)})
    if action == "build_cancel":
        b = partners.cancel_build(PS, ws["_id"], str(data.get("id", "")), uid)
        return jsonify({"success": True, "build": partners.pub_build(b)})
    if action == "invite":
        inv = partners.invite_member(PS, ws["_id"], uid, data.get("user_id"), data.get("perms"))
        _partner_job("partner_invite_dm", {"invite_id": inv["_id"]}, uid)
        return jsonify({"success": True, "invite": partners.pub_invite(inv)})
    if action == "revoke_invite":
        partners.revoke_invite(PS, ws["_id"], str(data.get("id", "")), uid)
        return jsonify({"success": True})
    if action == "remove_member":
        target = str(data.get("user_id", ""))
        partners.remove_member(PS, ws["_id"], target, uid)
        _partner_job("partner_roles", {"user_ids": [target]}, uid)
        return jsonify({"success": True})
    if action == "set_perms":
        perms = partners.set_member_perms(PS, ws["_id"], str(data.get("user_id", "")), data.get("perms"), uid)
        return jsonify({"success": True, "perms": perms})
    if action == "project_create":
        return jsonify({"success": True, "project": partners.pub_project(partners.create_project(PS, ws["_id"], m, data))})
    if action == "project_update":
        return jsonify({"success": True, "project": partners.pub_project(partners.update_project(PS, ws["_id"], m, str(data.get("id", "")), data))})
    if action == "project_delete":
        partners.delete_project(PS, ws["_id"], m, str(data.get("id", "")))
        return jsonify({"success": True})
    return jsonify({"success": False, "error": "Unknown action."}), 404


def _owner_partner_snapshot():
    cfg = partners.get_config(PS)
    lists = {}
    if db_settings is not None:
        try:
            lists = (db_settings.find_one({"_id": "antiraid"}) or {}).get("lists") or {}
        except Exception as e:
            print(f"[Owner Partnership Error] {e}")
    wss = partners.list_workspaces(PS, 200)
    bans = partners.list_bans(PS, 200)
    names = _names_fast([w.get("owner_id") for w in wss[:60]] + [b.get("user_id") for b in bans[:60]]) if (wss or bans) else {}
    return {"success": True, "overview": partners.overview(PS), "config": cfg,
            "bans": [partners.pub_ban(b, names.get(str(b.get("user_id")), "")) for b in bans],
            "channels": (lists.get("channels") or [])[:250], "main_guild_id": str(partners.MAIN_GUILD_ID),
            "role_id": str(partners.WORKSPACE_ROLE_ID),
            "workspaces": [dict(partners.pub_ws(w), owner_name=names.get(str(w.get("owner_id")), ""), members=w.get("member_count", 0),
                                projects=w.get("project_count", 0)) for w in wss],
            "applications": [partners.pub_app(a) for a in partners.list_applications(PS, None, 100)],
            "log": [partners.pub_log(e) for e in partners.recent_log(PS, None, 40)]}


@app.route("/api/owner/partners")
@owner_only
@partner_owner_api
def api_owner_partners(actor):
    return jsonify(_owner_partner_snapshot())


@app.route("/api/owner/partners/ws/<ws_id>")
@owner_only
@partner_owner_api
def api_owner_partner_ws(actor, ws_id):
    d = partners.workspace_detail(PS, str(ws_id))
    names = _names_fast([m["user_id"] for m in d["members"]] + [i["user_id"] for i in d["invites"]] + [d["ws"].get("owner_id")] + [b["user_id"] for b in d["builds"]])
    return jsonify({"success": True, "workspace": partners.pub_ws(d["ws"], owner_name=names.get(str(d["ws"].get("owner_id")), "")),
                    "members": [dict(partners.pub_member(m), name=names.get(m["user_id"], ""), status=m.get("status", "")) for m in d["members"]],
                    "invites": [dict(partners.pub_invite(i), name=names.get(i["user_id"], "")) for i in d["invites"]],
                    "projects": [partners.pub_project(p) for p in d["projects"]],
                    "builds": [dict(partners.pub_build(b), name=names.get(b["user_id"], "")) for b in d["builds"]],
                    "applications": [partners.pub_app(a) for a in d["applications"]],
                    "log": [partners.pub_log(e) for e in d["log"]]})


@app.route("/api/owner/partners/app/<app_id>/decide", methods=["POST"])
@owner_only
@partner_owner_api
def api_owner_partner_decide(actor, app_id):
    data = request.get_json(silent=True) or {}
    decision = str(data.get("decision", ""))
    if decision == "approve":
        partners.approve_application(PS, str(app_id), actor)
    elif decision == "deny":
        partners.deny_application(PS, str(app_id), actor, data.get("reason", ""))
    else:
        raise partners.PartnerError("Pick approve or deny.")
    jid = _partner_job("partner_decision", {"app_id": str(app_id)}, actor)     # roles, the applicant's DM and the channel message
    return jsonify({"success": True, "job": jid})


@app.route("/api/owner/partners/app/<app_id>/resend", methods=["POST"])
@owner_only
@partner_owner_api
def api_owner_partner_resend(actor, app_id):
    a = PS.apps.find_one({"_id": str(app_id)}) if PS is not None and PS.ready else None
    if a is None:
        raise partners.PartnerError("That application does not exist.", 404)
    if a.get("status") != "pending":
        raise partners.PartnerError("Only waiting applications can be sent again.", 409)
    return jsonify({"success": True, "job": _partner_job("partner_notify", {"app_id": str(app_id), "force": True}, actor)})


_OWNER_WS_STATUS = {"suspend": "suspended", "reactivate": "active", "close": "closed", "reopen": "active"}


@app.route("/api/owner/partners/ws/<ws_id>/action", methods=["POST"])
@owner_only
@partner_owner_api
def api_owner_partner_ws_action(actor, ws_id):
    data = request.get_json(silent=True) or {}
    action = str(data.get("action", ""))
    reason = str(data.get("reason", ""))[:300]
    wid = str(ws_id)
    users = []
    if action in _OWNER_WS_STATUS:
        partners.set_status(PS, wid, _OWNER_WS_STATUS[action], actor, reason)
    elif action in ("revoke", "restore"):
        partners.set_revoked(PS, wid, action == "revoke", actor, reason)
    elif action == "change_owner":
        old = (PS.workspaces.find_one({"_id": wid}) or {}).get("owner_id") if PS is not None and PS.ready else None
        partners.change_owner(PS, wid, data.get("user_id"), actor)
        users = [str(data.get("user_id", "")).strip(), old]
    elif action == "remove_member":
        partners.remove_member(PS, wid, str(data.get("user_id", "")), actor)
        users = [str(data.get("user_id", ""))]
    else:
        raise partners.PartnerError("Unknown action.")
    jid = _partner_job("partner_roles", {"ws_id": wid, "user_ids": [u for u in users if u]}, actor)
    return jsonify({"success": True, "job": jid})


@app.route("/api/owner/partners/ban", methods=["POST"])
@owner_only
@partner_owner_api
def api_owner_partner_ban(actor):
    data = request.get_json(silent=True) or {}
    target = str(data.get("user_id", "")).strip()
    if target and (target in OWNER_IDS or user_tier(target)):
        raise partners.PartnerError("Owners and staff cannot be banned from workspaces.", 409)
    res = partners.ban_user(PS, target, actor, data.get("reason", ""))
    jid = _partner_job("partner_roles", {"user_ids": res["users"]}, actor)          # takes the workspace role away from everyone affected
    return jsonify({"success": True, "job": jid, "suspended": len(res["suspended"])})


@app.route("/api/owner/partners/unban", methods=["POST"])
@owner_only
@partner_owner_api
def api_owner_partner_unban(actor):
    data = request.get_json(silent=True) or {}
    res = partners.unban_user(PS, str(data.get("user_id", "")).strip(), actor)
    jid = _partner_job("partner_roles", {"user_ids": res["users"]}, actor)
    return jsonify({"success": True, "job": jid})


@app.route("/api/owner/partners/config", methods=["POST"])
@owner_only
@partner_owner_api
def api_owner_partner_config(actor):
    data = request.get_json(silent=True) or {}
    cid = partners.set_channel(PS, data.get("channel_id"), actor)
    return jsonify({"success": True, "channel_id": cid})


@app.route("/api/owner/partners/job/<jid>")
@owner_only
def api_owner_partner_job(jid):
    job = db_owner_jobs.find_one({"jid": str(jid)}) if db_owner_jobs is not None else None
    if not job or not str(job.get("type", "")).startswith("partner_"):
        return jsonify({"status": "missing"}), 404
    return jsonify({"status": job["status"], "result": job.get("result", "")})


@app.route("/api/staff/job", methods=["POST"])
@staff_only
def api_staff_job():
    if not request.is_json:
        return jsonify({"success": False, "error": "Bad request."}), 400
    me = str(session["user"]["id"])
    if not _rate_ok(_STAFF_LOG, me, 30, 60):
        return jsonify({"success": False, "error": "Too many actions. Wait a moment."}), 429
    data = request.get_json(silent=True) or {}
    jtype = str(data.get("type", ""))
    spec = STAFF_JOB_SPECS.get(jtype)
    if spec is None:
        return jsonify({"success": False, "error": "Unknown action."}), 400
    if db_owner_jobs is None:
        return jsonify({"success": False, "error": "No database connection."}), 503
    params = {}
    for key, value in (data.get("params") or {}).items():
        if key in spec and isinstance(value, (str, int)) and not isinstance(value, bool) and not (isinstance(value, str) and len(value) > 600):
            params[key] = value.strip() if isinstance(value, str) else value
    if str(params.get("guild_id", "")) not in get_staff_guild_ids():
        return jsonify({"success": False, "error": "That server is not switched on for the Staff panel. Ask the owner."}), 403
    for key in ("user_id", "channel_id", "guild_id"):
        if key in spec and not (str(params.get(key, "")).isdigit() and 15 <= len(str(params.get(key, ""))) <= 21):
            return jsonify({"success": False, "error": "Enter a valid Discord ID (a number with 17 to 20 digits)."}), 400
    if jtype == "staff_mod" and params.get("action") not in STAFF_MOD_ACTIONS:
        return jsonify({"success": False, "error": "Pick what to do."}), 400
    if jtype == "staff_channel" and params.get("action") not in STAFF_CHANNEL_ACTIONS:
        return jsonify({"success": False, "error": "Pick what to do."}), 400
    if jtype == "staff_case_remove" and not str(params.get("case_id", "")).isdigit():
        return jsonify({"success": False, "error": "Enter a case number."}), 400
    jid = uuid.uuid4().hex[:12]
    db_owner_jobs.insert_one({"jid": jid, "type": jtype, "params": params, "by": me, "status": "pending",
                              "result": "", "created_at": datetime.now(timezone.utc).timestamp()})
    print(f"[Staff Panel] {me} queued {jtype} ({jid})")
    wake.poke()
    return jsonify({"success": True, "id": jid})


@app.route("/api/staff/job/<jid>")
@staff_only
def api_staff_job_status(jid):
    job = db_owner_jobs.find_one({"jid": str(jid)}) if db_owner_jobs is not None else None
    me = str(session["user"]["id"])
    if not job or not str(job.get("type", "")).startswith("staff_") or (str(job.get("by")) != me and me not in OWNER_IDS):
        return jsonify({"status": "missing"}), 404
    return jsonify({"status": job["status"], "result": job.get("result", ""), "type": job["type"]})


@app.route("/api/owner/staffpanel", methods=["GET", "POST"])
@owner_only
def api_owner_staffpanel():
    """Which servers the Staff panel may act in."""
    if request.method == "POST":
        if not request.is_json or db_settings is None:
            return jsonify({"success": False, "error": "No database connection." if db_settings is None else "Bad request."}), 400
        raw = (request.get_json(silent=True) or {}).get("guilds")
        if not isinstance(raw, list):
            return jsonify({"success": False, "error": "Bad request."}), 400
        ids = []
        for g in raw[:60]:
            g = str(g).strip()
            if not (g.isdigit() and 15 <= len(g) <= 21):
                return jsonify({"success": False, "error": f"`{g[:30]}` is not a valid server ID."}), 400
            if g not in ids:
                ids.append(g)
        if len(ids) > 25:
            return jsonify({"success": False, "error": "At most 25 servers."}), 400
        db_settings.update_one({"_id": "staff_panel"}, {"$set": {"guilds": ids, "by": str(session["user"]["id"]),
                               "at": datetime.now(timezone.utc).timestamp()}}, upsert=True)
        _STAFF_CFG["at"] = 0.0
        return jsonify({"success": True, "guilds": ids})
    selected = get_staff_guild_ids()
    return jsonify({"success": True, "selected": selected,
                    "available": [{"id": str(g["id"]), "name": g.get("name", str(g["id"])), "members": g.get("members", 0)} for g in _owner_guild_docs()]})


@app.route("/api/owner/staff-log")
@owner_only
def api_owner_staff_log():
    """The last 40 things staff did from the Staff panel (the bot keeps finished jobs for 14 days)."""
    items = []
    if db_owner_jobs is not None:
        try:
            jobs = list(db_owner_jobs.find({"type": {"$regex": "^staff_"}}).sort("created_at", -1).limit(40))
            docs = _web_users_many([str(j.get("by")) for j in jobs])
            for j in jobs:
                p = j.get("params") or {}
                items.append({"at": j.get("created_at"), "by": (docs.get(str(j.get("by"))) or {}).get("name") or str(j.get("by")),
                              "type": j.get("type"), "action": p.get("action") or "", "user_id": p.get("user_id") or p.get("case_id") or p.get("channel_id") or "",
                              "guild_id": p.get("guild_id") or "", "status": j.get("status"), "result": str(j.get("result") or "")[:200]})
        except Exception as e:
            print(f"[Staff Log Error] {e}")
    return jsonify({"items": items})


@app.route("/api/owner/job", methods=["POST"])
@owner_only
def api_owner_job():
    if not request.is_json:
        return jsonify({"success": False, "error": "Bad request."}), 400
    me = str(session["user"]["id"])
    if not _rate_ok(_OWNER_LOG, me, 40, 60):
        return jsonify({"success": False, "error": "Too many actions. Wait a moment."}), 429
    data = request.get_json(silent=True) or {}
    jtype = str(data.get("type", ""))
    spec = OWNER_JOB_SPECS.get(jtype)
    if spec is None:
        return jsonify({"success": False, "error": "Unknown action."}), 400
    if db_owner_jobs is None:
        return jsonify({"success": False, "error": "No database connection."}), 503
    params = {}
    for key, value in (data.get("params") or {}).items():
        if key in spec and isinstance(value, (str, int, bool)) and not (isinstance(value, str) and len(value) > 2000):
            params[key] = value.strip() if isinstance(value, str) else value
    jid = uuid.uuid4().hex[:12]
    db_owner_jobs.insert_one({"jid": jid, "type": jtype, "params": params, "by": me, "status": "pending",
                              "result": "", "created_at": datetime.now(timezone.utc).timestamp()})
    print(f"[Owner Panel] {me} queued {jtype} ({jid})")
    wake.poke()
    return jsonify({"success": True, "id": jid})


@app.route("/api/owner/job/<jid>")
@owner_only
def api_owner_job_status(jid):
    job = db_owner_jobs.find_one({"jid": str(jid)}) if db_owner_jobs is not None else None
    if not job:
        return jsonify({"status": "missing"}), 404
    return jsonify({"status": job["status"], "result": job.get("result", "")})


@app.route("/api/owner/promos")
@owner_only
def api_owner_promos():
    items = []
    if db_promos is not None:
        try:
            now = datetime.now(timezone.utc).timestamp()
            for d in db_promos.find({}, {"_id": 0}).sort("created_at", -1).limit(100):
                exp, mx = d.get("expires_at"), d.get("max_uses")
                active = not (exp is not None and exp <= now) and not (mx is not None and int(d.get("uses", 0)) >= int(mx))
                items.append({"code": d.get("code"), "points": d.get("points", 0), "premium_days": d.get("premium_days", 0),
                              "uses": d.get("uses", 0), "max_uses": mx, "expires_at": exp, "active": active})
        except Exception as e:
            print(f"[Owner Promos Error] {e}")
    return jsonify({"items": items})


@app.route("/api/owner/premium")
@owner_only
def api_owner_premium():
    items = []
    if db_premium is not None:
        try:
            for d in db_premium.find({}).sort("updated_at", -1).limit(60):
                uid = str(d.get("discord_id", ""))
                if uid:
                    items.append({"id": uid, "expires": str(d.get("expires_at") or "")[:10], "staff": bool(d.get("staff"))})
        except Exception as e:
            print(f"[Owner Premium List Error] {e}")
    names = _names_fast(it["id"] for it in items[:25])
    for it in items[:25]:
        it["name"] = names.get(it["id"], it["id"])
    return jsonify({"items": items})


@app.route("/api/owner/user/<uid>")
@owner_only
def api_owner_user(uid):
    if not (uid.isdigit() and 15 <= len(uid) <= 21):
        return jsonify({"error": "That is not a Discord ID."}), 400
    return jsonify(_owner_user_info(uid))


# =====================================================================
# BLACKLIST: blocked users cannot use the website. The owner changes it in the Owner Panel (the bot saves it).
# =====================================================================
_BL = {"at": 0.0, "data": {"users": {}, "guilds": {}}}


def get_blacklist() -> dict:
    now = datetime.now().timestamp()
    if now - _BL["at"] < 20:
        return _BL["data"]
    data = {"users": {}, "guilds": {}}
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": "blacklist"}) or {}
            data = {"users": dict(doc.get("users") or {}), "guilds": dict(doc.get("guilds") or {})}
        except Exception as e:
            print(f"[Blacklist Read Error] {e}")
    _BL["at"], _BL["data"] = now, data
    return data


_WB = {"at": 0.0, "data": {}}


def get_web_bans() -> dict:
    """People banned from the website only by the owner's /ban command. The bot does not read this list."""
    now = datetime.now().timestamp()
    if now - _WB["at"] < 20:
        return _WB["data"]
    data = _WB["data"]
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": "web_ban"}) or {}
            data = dict(doc.get("users") or {})
        except Exception as e:
            print(f"[Web Ban Read Error] {e}")
    _WB["at"], _WB["data"] = now, data
    return data


def is_web_banned(user_id) -> bool:
    uid = str(user_id or "")
    return bool(uid) and uid not in OWNER_IDS and uid not in HARDCODED_STAFF and uid in get_web_bans()


def is_blocked_user(user_id) -> bool:
    uid = str(user_id or "")
    if not uid or uid in OWNER_IDS or uid in HARDCODED_STAFF:
        return False
    return uid in get_blacklist()["users"] or is_web_banned(uid)


BANNED_PAGE = ("<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><meta name=robots content=noindex>"
               "<body style='font-family:system-ui,sans-serif;background:#1a1b1e;color:#f2f2f3;padding:24px;max-width:520px;margin:12vh auto'>"
               "<h2>Access blocked</h2><p style='color:#a7a8ae'>Your account is blocked from the Template Engine website. "
               "If you think this is a mistake, contact the staff.</p>")


@app.before_request
def block_blacklisted_users():
    user = session.get("user")
    if user and request.path.startswith("/api/") and is_blocked_user(user.get("id")):
        return jsonify({"success": False, "error": "Your account is blocked from Template Engine."}), 403


@app.route("/api/owner/blacklist")
@owner_only
def api_owner_blacklist():
    data = get_blacklist()
    guild_names = {}
    try:
        for g in (db_settings.find_one({"_id": "owner_guilds"}) or {}).get("guilds", []) if db_settings is not None else []:
            guild_names[g["id"]] = g["name"]
    except Exception:
        pass
    names = _names_fast(list(data["users"])[:60])
    users = [{"id": uid, "name": names.get(uid, uid), "reason": v.get("reason", ""), "at": v.get("at", 0)} for uid, v in list(data["users"].items())[:60]]
    guilds = [{"id": gid, "name": guild_names.get(gid, "Server " + gid[-4:]), "reason": v.get("reason", ""), "at": v.get("at", 0)} for gid, v in list(data["guilds"].items())[:60]]
    return jsonify({"users": users, "guilds": guilds})


# =====================================================================
# PUBLIC PROFILE: /u/<username>. Off by default. Shows only designs the owner of the profile chose.
# No Discord ID, no messages, no search. Search engines are told not to list it.
# =====================================================================
PROFILE_PAGE = """<!doctype html>
<html lang="en" data-theme="{{ theme }}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>{{ name }} - Template Engine</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600;700&display=swap">
<style>
:root{--bg:#1a1b1e;--panel:#222327;--edge:#36373d;--text:#f2f2f3;--sub:#a7a8ae;--acc:#6aa6ff;--gold:#d9b45a;--card:#2a2b30;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font-family:"Geist",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;line-height:1.5;padding:16px}
.wrap{max-width:720px;margin:0 auto;border:1px solid var(--edge);border-radius:16px;background:var(--panel);padding:28px}
.head{display:flex;gap:16px;align-items:center;flex-wrap:wrap}.ava{width:72px;height:72px;border-radius:50%;background:var(--acc);color:#08111f;display:flex;align-items:center;justify-content:center;font-size:2rem;font-weight:700;text-transform:uppercase}
h1{margin:0;font-size:1.5rem;font-weight:600;letter-spacing:-.02em;word-break:break-word}.badge.tier{border-color:#b9a2f0;color:#b9a2f0}.badge{display:inline-block;margin-top:6px;padding:2px 10px;border:1px solid var(--gold);border-radius:999px;color:var(--gold);font-size:.74rem;font-weight:600}
.sub{color:var(--sub);font-size:.85rem;margin-top:4px}.grid{display:grid;gap:12px;margin-top:22px}
.card{border:1px solid var(--edge);border-radius:12px;background:var(--card);padding:16px}.card h2{margin:0 0 4px;font-size:1rem;font-weight:600;word-break:break-word}
.meta{color:var(--sub);font-size:.8rem}.cats{margin:8px 0;font-size:.82rem;color:var(--sub);word-break:break-word}
a.btn{display:inline-block;margin-top:8px;padding:10px 16px;background:var(--acc);color:#08111f;text-decoration:none;border-radius:10px;font-weight:600;font-size:.86rem;transition:background .12s,box-shadow .12s}
a.btn:hover{background:#8dbcff;box-shadow:0 0 0 4px rgba(106,166,255,.12)}a.btn:focus-visible,.foot a:focus-visible{outline:2px solid #8dbcff;outline-offset:2px}
.foot{margin-top:22px;text-align:center}.foot a{color:var(--sub);font-size:.82rem}.foot a:hover{color:var(--text)}
{{ nc_css|safe }}
</style></head><body><div class="wrap">
<div class="head"><div class="ava">{{ name[:1] }}</div><div><h1 class="{{ 'nc-' + name_color if name_color else '' }}">{{ name }}</h1>
{% if tier == 'owner' %}<span class="badge tier">Owner</span>{% elif tier == 'staff' %}<span class="badge tier">Staff</span>{% elif premium %}<span class="badge">TE Premium</span>{% endif %}
<div class="sub">{{ designs|length }} public design{{ '' if designs|length == 1 else 's' }}</div></div></div>
<div class="grid">
{% for d in designs %}<div class="card"><h2>{{ d.title }}</h2>
<div class="meta">{{ d.categories }} categories, {{ d.channels }} channels, {{ d.roles }} roles</div>
{% if d.cat_names %}<div class="cats">{{ d.cat_names }}</div>{% endif %}
<a class="btn" href="/s/{{ d.share_id }}">Use this design</a></div>
{% else %}<div class="card"><div class="meta">No public designs yet.</div></div>{% endfor %}
</div>
<div class="foot"><a href="/">Open Template Engine</a></div></div></body></html>"""


@app.route("/api/profile/me")
def api_profile_me():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    doc = _web_user(user["id"]) or {}
    username = doc.get("username") or user.get("username") or ""
    return jsonify({"success": True, "public": bool(doc.get("profile_public")), "username": username,
                    "url": request.host_url.rstrip("/") + "/u/" + username})


@app.route("/api/profile/settings", methods=["POST"])
def api_profile_settings():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    data = request.get_json(silent=True) or {}
    _web_user_update(str(user["id"]), {"profile_public": bool(data.get("public"))})
    return jsonify({"success": True})


@app.route("/api/designs/<design_id>/profile", methods=["POST"])
def api_design_profile(design_id):
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    uid = str(user["id"])
    on = bool((request.get_json(silent=True) or {}).get("on"))
    try:
        if db_designs is not None:
            doc = db_designs.find_one({"_id": design_id, "user_id": uid})
        else:
            doc = next((d for d in LOCAL_DESIGNS if d["_id"] == design_id and d["user_id"] == uid), None)
        if not doc:
            return jsonify({"success": False, "error": "Design not found."}), 404
        changes = {"on_profile": on}
        if on and not doc.get("share_id"):
            changes["share_id"] = uuid.uuid4().hex[:10]
        if db_designs is not None:
            db_designs.update_one({"_id": design_id}, {"$set": changes})
        else:
            doc.update(changes)
        return jsonify({"success": True, "on": on})
    except Exception as e:
        print(f"[Profile Design Error] {e}")
        return jsonify({"success": False, "error": "Could not save."}), 500


@app.route("/u/<username>")
def public_profile(username):
    name_l = str(username).strip().lower()[:40]
    u = None
    if name_l:
        if db_web_users is not None:
            u = db_web_users.find_one({"username_lower": name_l, "profile_public": True})
        else:
            u = next((x for x in LOCAL_WEB_USERS.values() if x.get("username_lower") == name_l and x.get("profile_public")), None)
    if not u or is_blocked_user(u["_id"]):
        abort(404)  # same answer for "no such user" and "profile is private"
    uid = str(u["_id"])
    if db_designs is not None:
        docs = list(db_designs.find({"user_id": uid, "on_profile": True, "share_id": {"$exists": True}}).sort("created_at", -1).limit(30))
    else:
        docs = [d for d in _own_designs(uid) if d.get("on_profile") and d.get("share_id")][:30]
    designs = []
    for d in docs:
        cats, chans, roles = _count_layout(d.get("layout", {}))
        names = [str(c.get("name", ""))[:30] for c in (d.get("layout", {}).get("categories") or [])[:6]]
        designs.append({"title": d.get("title", "Untitled"), "categories": cats, "channels": chans, "roles": roles,
                        "cat_names": ", ".join(n for n in names if n), "share_id": d["share_id"]})
    viewer = session.get("user") or {}
    theme = ((_web_user(viewer["id"]) or {}).get("theme_mode") if viewer.get("id") else "") or ""
    return render_template_string(PROFILE_PAGE, name=u.get("name") or u.get("username") or "User",
                                  premium=is_user_premium(uid), tier=user_tier(uid), designs=designs, theme="light" if theme == "light" else "dark",
                                  name_color=_name_color_of(uid), nc_css=shop_items.name_color_css())


# =====================================================================
# MAINTENANCE MODE: everyone except the owner sees "Back soon". The login pages stay open so the owner can sign in.
# =====================================================================
_MAINT = {"at": 0.0, "data": {"on": False, "message": ""}}
DEFAULT_MAINTENANCE_TEXT = "Template Engine is being updated. Please try again in a little while."


def get_maintenance() -> dict:
    if sec_level() >= 4:  # automatic full lockdown acts like maintenance mode
        return {"on": True, "message": "The website is locked for a short time because of suspicious activity. Please try again later."}
    now = datetime.now().timestamp()
    if now - _MAINT["at"] < 10:
        return _MAINT["data"]
    data = {"on": False, "message": ""}
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": "maintenance"}) or {}
            data = {"on": bool(doc.get("on")), "message": str(doc.get("message") or "")}
        except Exception as e:
            print(f"[Maintenance Read Error] {e}")
    _MAINT["at"], _MAINT["data"] = now, data
    return data


@app.before_request
def maintenance_gate():
    if request.path.startswith(("/static/", "/brand/", "/login", "/callback", "/logout", "/api/live")):
        return None
    m = get_maintenance()
    if not m["on"] or can_bypass_lock() or request.path.startswith(("/api/owner/", "/api/staff/")):
        return None
    text = m["message"] or DEFAULT_MAINTENANCE_TEXT
    if request.path.startswith("/api/"):
        return jsonify({"success": False, "error": text, "maintenance": True}), 503, {"Retry-After": "60"}
    return render_template_string(MAINTENANCE_PAGE, text=text), 503, {"Retry-After": "60"}


MAINTENANCE_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="60"><meta name="robots" content="noindex"><title>Back soon - Template Engine</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600;700&display=swap">
<style>:root{color-scheme:dark}body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#1a1b1e;color:#f2f2f3;font-family:"Geist",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;line-height:1.5;padding:16px}
.box{max-width:480px;border:1px solid rgba(217,180,90,.42);border-radius:16px;background:#222327;padding:32px 28px}
h1{margin:0 0 10px;color:#f2f2f3;font-size:1.5rem;font-weight:600;letter-spacing:-.02em}p{margin:0 0 8px;word-break:break-word}small{color:#a7a8ae}</style></head>
<body><div class="box"><h1>Back soon</h1><p>{{ text }}</p><small>This page checks again every minute.</small></div></body></html>"""


# -------------------------------------------------------------
# IMPORT A REAL SERVER: the bot reads the server (only for people with Manage Server) and gives back a layout
# -------------------------------------------------------------
_IMPORT_LOG = {}


@app.route("/api/import/start", methods=["POST"])
def api_import_start():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    if not request.is_json:
        return jsonify({"success": False, "error": "Bad request."}), 400
    uid = str(user["id"])
    gid = str((request.get_json(silent=True) or {}).get("server_id", "")).strip()
    if not _re.fullmatch(r"\d{17,20}", gid):
        return jsonify({"success": False, "error": "That is not a valid server ID."}), 400
    if gid in get_blacklist()["guilds"]:
        return jsonify({"success": False, "error": "This server is blocked from using Template Engine."}), 403
    if not _rate_ok(_IMPORT_LOG, uid, 4, 600):
        return jsonify({"success": False, "error": "Too many imports. Please wait a few minutes."}), 429
    if db_import_requests is None:
        return jsonify({"success": False, "error": "Import is not available right now."}), 503
    rid = uuid.uuid4().hex[:14]
    db_import_requests.insert_one({"rid": rid, "user_id": uid, "guild_id": gid, "status": "pending",
                                   "created_at": datetime.now(timezone.utc).timestamp()})
    wake.poke()
    return jsonify({"success": True, "id": rid})


@app.route("/api/import/<rid>")
def api_import_status(rid):
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    req = db_import_requests.find_one({"rid": str(rid), "user_id": str(user["id"])}) if db_import_requests is not None else None
    if not req:
        return jsonify({"success": False, "error": "Not found."}), 404
    if req["status"] == "error":
        return jsonify({"success": False, "status": "error", "error": req.get("error", "Import failed.")})
    if req["status"] != "done":
        return jsonify({"success": True, "status": req["status"]})
    layout = req.get("layout") or {}
    truncated = bool(layout.pop("truncated", False))
    if not req.get("saved"):
        save_design(str(user["id"]), "imported", layout.get("server_name") or "Imported server", layout)
        db_import_requests.update_one({"_id": req["_id"]}, {"$set": {"saved": True}})
    return jsonify({"success": True, "status": "done", "blueprint": layout, "truncated": truncated})


# =====================================================================
# SECURITY: automatic website lockdown (levels 0 to 4). Everything is saved in the database,
# so it works on Vercel, where every request can run on a different machine.
#   Level 1  watch: only written to the log
#   Level 2  slow down: stricter limits, AI limit 1 per day, new accounts cannot use AI
#   Level 3  AI generate, AI edit, send, import and share are off (except for premium and the owner)
#   Level 4  full lockdown: like maintenance mode (only the owner gets in)
# The bot sends the owner a DM with an Unlock button when the level goes up.
# =====================================================================
SEC_LEVEL_NAMES = {0: "Normal", 1: "Watch", 2: "Slow down", 3: "Risky features off", 4: "Full lockdown"}
SEC_TRIGGERS = {
    "traffic": {"label": "Traffic spike: requests per IP per minute", "threshold": 240, "level": 2, "block_min": 15},
    "ai_abuse": {"label": "AI abuse: AI calls per account per 10 minutes", "threshold": 10, "level": 2, "block_min": 60},
    "ai_global": {"label": "AI abuse: AI calls from everyone per 10 minutes", "threshold": 80, "level": 3, "block_min": 0},
    "new_accounts": {"label": "Mass new accounts: new logins per 10 minutes", "threshold": 40, "level": 2, "block_min": 0},
    "submit_spam": {"label": "Submit spam: submits per account per 10 minutes", "threshold": 6, "level": 2, "block_min": 60},
    "same_server": {"label": "Same server ID used by this many accounts per hour", "threshold": 4, "level": 2, "block_min": 60},
    "harassment": {"label": "Harassment: designs sent per account per hour", "threshold": 20, "level": 2, "block_min": 360},
    "blocked_sender": {"label": "Harassment: people who blocked the same sender per day", "threshold": 3, "level": 2, "block_min": 360},
    "failed_requests": {"label": "Failed requests per IP per 5 minutes", "threshold": 60, "level": 2, "block_min": 15},
    "wrong_access": {"label": "Owner area tried by a non-owner per 10 minutes", "threshold": 3, "level": 3, "block_min": 1440},
    "share_abuse": {"label": "Share link opened this many times per 10 minutes", "threshold": 300, "level": 2, "block_min": 0},
}
SEC_UNCOUNTED = ("/api/live", "/api/owner/", "/api/build-status/", "/api/import/", "/api/inbox", "/api/usage")
SEC_FEATURES = [(_re.compile(r"^/generate-blueprint$"), "ai"), (_re.compile(r"^/edit-blueprint$"), "ai"),
                (_re.compile(r"^/api/designs/[^/]+/send$"), "send"), (_re.compile(r"^/api/import/start$"), "import"),
                (_re.compile(r"^/api/designs/[^/]+/share$"), "share")]
SEC_FEATURE_TEXT = {"ai": "AI tools", "send": "Sending designs", "import": "Importing servers", "share": "Share links"}
SEC_CACHE = {"state": [0.0, {}], "cfg": [0.0, None], "blocks": [0.0, {}], "prem": {}}
LOCAL_SEC = {"state": {}, "cfg": {}, "counters": {}, "blocks": {}, "log": [], "alerts": []}


def sec_default_config() -> dict:
    return {"enabled": True, "dry_run": False, "auto_unlock_minutes": 30,
            "triggers": {k: {"on": True, "threshold": v["threshold"]} for k, v in SEC_TRIGGERS.items()}}


def sec_config() -> dict:
    now = datetime.now().timestamp()
    if SEC_CACHE["cfg"][1] is not None and now - SEC_CACHE["cfg"][0] < 10:
        return SEC_CACHE["cfg"][1]
    cfg = sec_default_config()
    saved = LOCAL_SEC["cfg"]
    if db_settings is not None:
        try:
            saved = db_settings.find_one({"_id": "security_config"}) or {}
        except Exception as e:
            print(f"[Security Config Error] {e}")
    for key in ("enabled", "dry_run"):
        if isinstance(saved.get(key), bool):
            cfg[key] = saved[key]
    if isinstance(saved.get("auto_unlock_minutes"), int) and 1 <= saved["auto_unlock_minutes"] <= 1440:
        cfg["auto_unlock_minutes"] = saved["auto_unlock_minutes"]
    for name, t in (saved.get("triggers") or {}).items():
        if name in cfg["triggers"] and isinstance(t, dict):
            if isinstance(t.get("on"), bool):
                cfg["triggers"][name]["on"] = t["on"]
            if isinstance(t.get("threshold"), int) and 1 <= t["threshold"] <= 1000000:
                cfg["triggers"][name]["threshold"] = t["threshold"]
    SEC_CACHE["cfg"] = [now, cfg]
    return cfg


def sec_save_config(cfg: dict):
    saved = {"enabled": cfg["enabled"], "dry_run": cfg["dry_run"], "auto_unlock_minutes": cfg["auto_unlock_minutes"], "triggers": cfg["triggers"]}
    LOCAL_SEC["cfg"] = saved
    SEC_CACHE["cfg"] = [0.0, None]
    if db_settings is not None:
        db_settings.update_one({"_id": "security_config"}, {"$set": saved}, upsert=True)


def sec_state() -> dict:
    now = datetime.now().timestamp()
    if now - SEC_CACHE["state"][0] < 5:
        return SEC_CACHE["state"][1]
    state = LOCAL_SEC["state"]
    if db_settings is not None:
        try:
            state = db_settings.find_one({"_id": "security_state"}) or {}
        except Exception as e:
            print(f"[Security State Error] {e}")
    state = dict(state)
    SEC_CACHE["state"] = [now, state]
    if int(state.get("level", 0)) > 0 and state.get("auto_unlock_at") and now > float(state["auto_unlock_at"]):
        sec_set_level(0, "auto_unlock", "The lockdown time ended.", by="auto")
        return SEC_CACHE["state"][1]
    return state


def sec_level() -> int:
    try:
        return int(sec_state().get("level", 0))
    except Exception:
        return 0


def _sec_ai_cap(value: int) -> int:
    if sec_level() >= 2:
        return 1 if value == 0 or value > 1 else value  # lockdown: free AI limit is 1 per day
    return value


def sec_ip() -> str:
    fwd = request.headers.get("X-Forwarded-For", "")
    return (fwd.split(",")[0].strip() or request.remote_addr or "?")[:64]


def sec_hash(value: str) -> str:
    import hashlib
    return hashlib.sha256((str(app.secret_key) + "|" + str(value)).encode()).hexdigest()[:12]


def sec_log(kind: str, level: int, detail: str, action: str = "", subject: str = ""):
    entry = {"at": datetime.now(timezone.utc).timestamp(), "kind": kind, "level": level, "detail": str(detail)[:300], "action": str(action)[:200], "subject": str(subject)[:60]}
    LOCAL_SEC["log"] = ([entry] + LOCAL_SEC["log"])[:100]
    if db_sec_log is not None:
        try:
            db_sec_log.insert_one(dict(entry))
            if secrets_chance():
                db_sec_log.delete_many({"at": {"$lt": entry["at"] - 14 * 86400}})
        except Exception as e:
            print(f"[Security Log Error] {e}")
    print(f"[Security] {kind} L{level} {detail} {action}")


def secrets_chance() -> bool:
    import random
    return random.random() < 0.02


def sec_count(key: str, window: int) -> int:
    """Counts one more hit in the current time window and returns the total."""
    now = datetime.now().timestamp()
    cid = f"{key}:{int(now // window)}"
    if db_sec_counters is not None:
        try:
            doc = db_sec_counters.find_one_and_update(
                {"_id": cid}, {"$inc": {"n": 1}, "$setOnInsert": {"exp": datetime.utcnow() + timedelta(seconds=window * 2)}},
                upsert=True, return_document=True)
            return int(doc.get("n", 1))
        except Exception as e:
            print(f"[Security Count Error] {e}")
    exp, n = LOCAL_SEC["counters"].get(cid, (now + window * 2, 0))
    LOCAL_SEC["counters"][cid] = (exp, n + 1)
    if len(LOCAL_SEC["counters"]) > 5000:
        LOCAL_SEC["counters"] = {k: v for k, v in LOCAL_SEC["counters"].items() if v[0] > now}
    return n + 1


def sec_count_unique(key: str, window: int, member: str) -> int:
    now = datetime.now().timestamp()
    cid = f"{key}:{int(now // window)}"
    if db_sec_counters is not None:
        try:
            doc = db_sec_counters.find_one_and_update(
                {"_id": cid}, {"$addToSet": {"m": member}, "$setOnInsert": {"exp": datetime.utcnow() + timedelta(seconds=window * 2)}},
                upsert=True, return_document=True)
            return len(doc.get("m", []))
        except Exception as e:
            print(f"[Security Count Error] {e}")
    exp, members = LOCAL_SEC["counters"].get(cid, (now + window * 2, set()))
    members = set(members) | {member}
    LOCAL_SEC["counters"][cid] = (exp, members)
    return len(members)


def sec_is_exempt(uid: str) -> bool:
    """Allow list: the owner, permanent staff and TE Premium members are never slowed down or blocked."""
    if not uid:
        return False
    if uid in OWNER_IDS or uid in HARDCODED_STAFF:
        return True
    cached = SEC_CACHE["prem"].get(uid)
    now = datetime.now().timestamp()
    if cached and now - cached[0] < 60:
        return cached[1]
    value = bool(is_user_premium(uid))
    SEC_CACHE["prem"][uid] = (now, value)
    if len(SEC_CACHE["prem"]) > 2000:
        SEC_CACHE["prem"].clear()
    return value


def sec_blocks() -> dict:
    now = datetime.now().timestamp()
    if now - SEC_CACHE["blocks"][0] < 8:
        return SEC_CACHE["blocks"][1]
    items = {}
    docs = list(LOCAL_SEC["blocks"].values())
    if db_sec_blocks is not None:
        try:
            docs = list(db_sec_blocks.find({"until": {"$gt": now}}).limit(500))
        except Exception as e:
            print(f"[Security Blocks Error] {e}")
    for d in docs:
        if float(d.get("until", 0)) > now:
            items[(d["kind"], d["value"])] = d
    SEC_CACHE["blocks"] = [now, items]
    return items


def sec_block(kind: str, value: str, minutes: int, reason: str, trigger: str, label: str = ""):
    now = datetime.now().timestamp()
    doc = {"_id": f"{kind}:{value}", "kind": kind, "value": value, "until": now + minutes * 60, "reason": reason[:200],
           "trigger": trigger, "at": now, "label": label[:60]}
    LOCAL_SEC["blocks"][doc["_id"]] = doc
    SEC_CACHE["blocks"][1][(kind, value)] = doc
    if db_sec_blocks is not None:
        try:
            db_sec_blocks.replace_one({"_id": doc["_id"]}, doc, upsert=True)
        except Exception as e:
            print(f"[Security Block Save Error] {e}")


def sec_unblock(kind: str, value: str):
    LOCAL_SEC["blocks"].pop(f"{kind}:{value}", None)
    SEC_CACHE["blocks"][1].pop((kind, value), None)
    if db_sec_blocks is not None:
        db_sec_blocks.delete_one({"_id": f"{kind}:{value}"})


def sec_set_level(level: int, trigger: str, reason: str, detail: str = "", by: str = "auto"):
    """Changes the lockdown level and tells the bot to DM the owner."""
    level = max(0, min(4, int(level)))
    now = datetime.now().timestamp()
    old = int(SEC_CACHE["state"][1].get("level", 0)) if SEC_CACHE["state"][1] else 0
    cfg = sec_config()
    recent = list((SEC_CACHE["state"][1] or {}).get("recent", []))[-19:]
    if level > 0:
        recent.append({"t": trigger, "at": now})
    state = {"level": level, "since": now if level != old else (SEC_CACHE["state"][1] or {}).get("since", now),
             "reason": reason[:300], "trigger": trigger, "by": by, "recent": recent,
             "auto_unlock_at": (now + cfg["auto_unlock_minutes"] * 60) if level > 0 else 0}
    LOCAL_SEC["state"] = state
    SEC_CACHE["state"] = [now, state]
    if db_settings is not None:
        try:
            db_settings.replace_one({"_id": "security_state"}, {"_id": "security_state", **state}, upsert=True)
        except Exception as e:
            print(f"[Security State Save Error] {e}")
    sec_log("level", level, f"{SEC_LEVEL_NAMES[old]} -> {SEC_LEVEL_NAMES[level]}: {reason}", by)
    if by == "auto" and level != old and (level > old or old > 0):
        alert = {"kind": "lockdown" if level > old else "unlocked", "level": level, "old_level": old, "trigger": trigger, "reason": reason[:300],
                 "detail": detail[:300], "by": by, "at": now, "auto_unlock_at": state["auto_unlock_at"], "pending": True}
        LOCAL_SEC["alerts"].append(alert)
        if db_sec_alerts is not None:
            try:
                db_sec_alerts.insert_one(dict(alert))
            except Exception as e:
                print(f"[Security Alert Error] {e}")


def sec_raise(level: int, trigger: str, reason: str, detail: str = ""):
    cfg = sec_config()
    if not cfg["enabled"] or not cfg["triggers"].get(trigger, {"on": True})["on"] and trigger in cfg["triggers"]:
        return
    current = sec_level()
    if cfg["dry_run"]:
        sec_log(trigger, level, f"DRY RUN: would raise the lockdown to level {level}. {reason}", "dry-run")
        return
    # three different warnings in 10 minutes means something bigger is going on
    now = datetime.now().timestamp()
    recent = [r for r in (SEC_CACHE["state"][1] or {}).get("recent", []) if now - r["at"] < 600] + [{"t": trigger, "at": now}]
    if len({r["t"] for r in recent}) >= 3 and level < 4:
        level, reason = 4, "3 different warnings in 10 minutes. " + reason
    if level > current:
        sec_set_level(level, trigger, reason, detail)
    else:  # same level again: keep the lockdown going a bit longer
        state = dict(SEC_CACHE["state"][1] or {})
        if state.get("level"):
            state["auto_unlock_at"] = now + cfg["auto_unlock_minutes"] * 60
            state["recent"] = recent[-20:]
            SEC_CACHE["state"] = [now, state]
            LOCAL_SEC["state"] = state
            if db_settings is not None:
                try:
                    db_settings.update_one({"_id": "security_state"}, {"$set": {"auto_unlock_at": state["auto_unlock_at"], "recent": state["recent"]}})
                except Exception as e:
                    print(f"[Security State Save Error] {e}")


def sec_trip(trigger: str, kind: str, value: str, detail: str, label: str = ""):
    """One source (an IP or an account) went over a limit: block it. If three sources do this, lock the whole site a bit."""
    cfg = sec_config()
    meta = SEC_TRIGGERS[trigger]
    if not cfg["enabled"] or not cfg["triggers"][trigger]["on"]:
        return
    if cfg["dry_run"]:
        if sec_count(f"dry:{trigger}:{value}", 600) == 1:  # write it once, not on every request
            sec_log(trigger, 1, f"DRY RUN: would block {kind} {label or value}. {detail}", "dry-run", value)
        return
    sec_block(kind, value, meta["block_min"], meta["label"], trigger, label)
    sec_log(trigger, 1, detail, f"blocked {kind} for {meta['block_min']} min", value)
    if sec_count(f"strike:{trigger}", 600) >= 3:
        sec_raise(meta["level"], trigger, f"3 different sources broke the rule: {meta['label']}.", detail)


def sec_global(trigger: str, detail: str):
    cfg = sec_config()
    if cfg["enabled"] and cfg["triggers"][trigger]["on"]:
        sec_raise(SEC_TRIGGERS[trigger]["level"], trigger, SEC_TRIGGERS[trigger]["label"] + ".", detail)


def sec_over(trigger: str, count: int) -> bool:
    cfg = sec_config()
    return cfg["enabled"] and cfg["triggers"][trigger]["on"] and count > cfg["triggers"][trigger]["threshold"]


def sec_new_account():
    try:
        if sec_over("new_accounts", sec_count("newacc", 600)):
            sec_global("new_accounts", "Many new accounts logged in at the same time.")
    except Exception as e:
        print(f"[Security New Account Error] {e}")


def sec_note_blocked_sender(sender: str):
    try:
        if sec_over("blocked_sender", sec_count_unique(f"blocked_sender:{sender}", 86400, str(session.get("user", {}).get("id", "?")))):
            if not sec_is_exempt(str(sender)):
                sec_trip("blocked_sender", "user", str(sender), "Many people blocked this sender.", (_web_user(sender) or {}).get("name", ""))
    except Exception as e:
        print(f"[Security Block Note Error] {e}")


def sec_wrong_access():
    try:
        cfg = sec_config()
        if not cfg["enabled"] or not cfg["triggers"]["wrong_access"]["on"]:
            return
        ip = sec_hash(sec_ip())
        uid = str((session.get("user") or {}).get("id", ""))
        n = sec_count(f"wrong:{ip}", 600)
        if n > cfg["triggers"]["wrong_access"]["threshold"] - 1:
            sec_trip("wrong_access", "ip", ip, f"Someone tried the owner area {n} times (account {uid or 'not logged in'}).", f"account {uid}" if uid else "")
            if uid and not cfg["dry_run"]:
                sec_block("user", uid, SEC_TRIGGERS["wrong_access"]["block_min"], "Tried the owner area", "wrong_access", (_web_user(uid) or {}).get("name", ""))
            if n >= 10:
                sec_raise(4, "wrong_access", "The owner area was tried 10 times in 10 minutes.", f"Account {uid or 'not logged in'}")
            else:
                sec_raise(SEC_TRIGGERS["wrong_access"]["level"], "wrong_access", SEC_TRIGGERS["wrong_access"]["label"] + ".", f"Account {uid or 'not logged in'}")
    except Exception as e:
        print(f"[Security Wrong Access Error] {e}")


@app.before_request
def security_gate():
    try:
        path = request.path
        if path.startswith("/static/") or path == "/api/live":
            return None
        cfg = sec_config()
        if not cfg["enabled"]:
            return None
        uid = str((session.get("user") or {}).get("id", ""))
        g.sec_exempt = sec_is_exempt(uid)
        if g.sec_exempt:
            return None
        ip = sec_hash(sec_ip())
        g.sec_ip = ip
        blocks = sec_blocks()
        hit = blocks.get(("ip", ip)) or (blocks.get(("user", uid)) if uid else None)
        if hit:
            g.sec_skip = True
            mins = max(1, int((float(hit["until"]) - datetime.now().timestamp()) // 60) + 1)
            text = f"You are blocked for about {mins} more minute(s) because of suspicious activity. If this is a mistake, wait and try again."
            if path.startswith("/api/") or request.method != "GET" or path in ("/generate-blueprint", "/edit-blueprint"):
                return jsonify({"success": False, "error": text}), 429, {"Retry-After": str(mins * 60)}
            return text, 429
        level = sec_level()
        # features that are switched off during a lockdown
        for pattern, feature in SEC_FEATURES:
            if request.method == "POST" and pattern.match(path):
                if level >= 3:
                    return jsonify({"success": False, "locked": True, "error": f"{SEC_FEATURE_TEXT[feature]} are switched off for a short time for safety. Please try again later."}), 503
                if level == 2 and feature == "ai":
                    created = (_web_user(uid) or {}).get("created_at", 0) if uid else 0
                    if not created or datetime.now(timezone.utc).timestamp() - float(created) < 86400:
                        return jsonify({"success": False, "locked": True, "error": "New accounts cannot use the AI tools right now. Please try again later."}), 503
                break
        # counting
        if request.method == "POST":
            if path in ("/generate-blueprint", "/edit-blueprint") and uid:
                if sec_over("ai_abuse", sec_count(f"ai:{uid}", 600)):
                    sec_trip("ai_abuse", "user", uid, "One account used the AI tools too often.", (_web_user(uid) or {}).get("name", ""))
                if sec_over("ai_global", sec_count("ai_all", 600)):
                    sec_global("ai_global", "The AI tools were used very often by many people.")
            elif path == "/api/submit-design" and uid:
                # While the owner's submission limit is on for this person it already caps their rate exactly (and the 
                # clicks it turns away never reach Discord), so the older "submit spam" count only applies when the limit is off.
                if get_submit_cooldown(is_user_premium(uid))["max"] <= 0 and sec_over("submit_spam", sec_count(f"submit:{uid}", 600)):
                    sec_trip("submit_spam", "user", uid, "One account submitted designs too often.", (_web_user(uid) or {}).get("name", ""))
                sid = str((request.get_json(silent=True) or {}).get("target_server_id", ""))[:20]
                if sid.isdigit() and sec_over("same_server", sec_count_unique(f"srv:{sid}", 3600, uid) - 1 + 1):
                    sec_trip("same_server", "user", uid, f"Many accounts used the same server ID ({sid}).", (_web_user(uid) or {}).get("name", ""))
            elif _re.match(r"^/api/designs/[^/]+/send$", path) and uid:
                if sec_over("harassment", sec_count(f"send:{uid}", 3600)):
                    sec_trip("harassment", "user", uid, "One account tried to send too many designs.", (_web_user(uid) or {}).get("name", ""))
        elif path.startswith("/s/") or path.startswith("/api/shared/"):
            share_id = path.rsplit("/", 1)[-1][:20]
            if sec_over("share_abuse", sec_count(f"share:{share_id}", 600)):
                sec_revoke_share(share_id)
        if path.startswith("/api/") and not path.startswith(SEC_UNCOUNTED):
            if sec_over("traffic", sec_count(f"ip:{ip}", 60)):
                sec_trip("traffic", "ip", ip, "One IP sent too many requests in one minute.")
            if sec_count("all", 60) > 3000:
                sec_global("traffic", "The website got more than 3000 requests in one minute.")
    except Exception as e:  # security must never break the website
        print(f"[Security Gate Error] {e}")
    return None


@app.after_request
def security_after(resp):
    try:
        if resp.status_code in (401, 403, 404, 429) and request.path.startswith("/api/") and not request.path.startswith(("/api/live", "/api/usage", "/api/inbox")) \
                and not getattr(g, "sec_skip", False) and getattr(g, "sec_ip", None) and not getattr(g, "sec_exempt", False):
            if sec_over("failed_requests", sec_count(f"fail:{g.sec_ip}", 300)):
                sec_trip("failed_requests", "ip", g.sec_ip, "One IP got many error answers in 5 minutes.")
    except Exception as e:
        print(f"[Security After Error] {e}")
    return resp


_BRAND_JSON_KEYS = ("error", "message", "note", "description", "text", "reward", "title")


@app.after_request
def brand_after(resp):
    """Shows the current brand everywhere: every page and every text the website sends goes through brand.apply()."""
    try:
        if resp.direct_passthrough or resp.status_code in (204, 304) or request.path.startswith(("/api/owner/brand", "/t/")) or brand.get() == brand.DEFAULT:
            return resp
        if resp.mimetype == "text/html":
            resp.set_data(brand.apply(resp.get_data(as_text=True)))
        elif resp.mimetype == "application/json":
            data = resp.get_json(silent=True)       # only the message texts, never the saved designs
            if isinstance(data, dict):
                for key in _BRAND_JSON_KEYS:
                    if isinstance(data.get(key), str):
                        data[key] = brand.apply(data[key])
                resp.set_data(json.dumps(data))
    except Exception as e:
        print(f"[Brand After Error] {e}")
    return resp


# ----- Website designs -----
def get_default_design() -> str:
    """The design everybody gets until they pick their own (set by the owner)."""
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": "site_design"}) or {}
            return designs.pick(doc.get("design"))
        except Exception as e:
            print(f"[Design Read Error] {e}")
    return designs.DEFAULT_DESIGN


def design_of(user_id) -> str:
    """One person's design: their own choice, else the owner's default."""
    mine = ""
    if user_id:
        try:
            mine = (_web_user(str(user_id)) or {}).get("design") or ""
        except Exception as e:
            print(f"[Design Read Error] {e}")
    return designs.pick(mine, get_default_design())


@app.route("/api/design")
def api_design():
    user = session.get("user") or {}
    uid = str(user.get("id", ""))
    mine = ((_web_user(uid) or {}).get("design") if uid else "") or ""
    return jsonify({"designs": designs.catalog(), "current": design_of(uid), "mine": mine if designs.valid(mine) else "", "default": get_default_design()})


@app.route("/api/design", methods=["POST"])
def api_design_set():
    user = session.get("user")
    if not user or not user.get("id"):
        return jsonify({"success": False, "error": "Please log in with Discord first."}), 401
    key = str((request.get_json(silent=True) or {}).get("design", ""))
    if key != "default" and not designs.valid(key):
        return jsonify({"success": False, "error": "Unknown design."}), 400
    try:
        _web_user_update(str(user["id"]), {"design": "" if key == "default" else key})
    except Exception as e:
        print(f"[Design Save Error] {e}")
        return jsonify({"success": False, "error": "Could not save. Please try again."}), 500
    return jsonify({"success": True, "design": design_of(user["id"])})


@app.route("/api/owner/design", methods=["POST"])
@owner_only
def api_owner_design():
    key = str((request.get_json(silent=True) or {}).get("design", ""))
    if not designs.valid(key):
        return jsonify({"success": False, "error": "Unknown design."}), 400
    if db_settings is None:
        return jsonify({"success": False, "error": "The database is not connected."}), 503
    try:
        db_settings.update_one({"_id": "site_design"}, {"$set": {"design": key}}, upsert=True)
    except Exception as e:
        print(f"[Design Save Error] {e}")
        return jsonify({"success": False, "error": "Could not save. Please try again."}), 500
    return jsonify({"success": True, "design": key})


# ----- Owner Panel: heist times (the bot reads them from the database) -----
HEIST_DEFAULTS = {"wait": 90, "run": 60, "cooldown": 1800}
HEIST_RANGE = {"wait": (15, 600), "run": (10, 600), "cooldown": (0, 86400)}


def heist_config() -> dict:
    saved = {}
    if db_settings is not None:
        try:
            saved = db_settings.find_one({"_id": "heist_config"}) or {}
        except Exception as e:
            print(f"[Heist Config Error] {e}")
    out = {}
    for key, default in HEIST_DEFAULTS.items():
        lo, hi = HEIST_RANGE[key]
        try:
            out[key] = min(hi, max(lo, int(saved.get(key, default))))
        except (TypeError, ValueError):
            out[key] = default
    return out


@app.route("/api/owner/heist")
@owner_only
def api_owner_heist():
    return jsonify({"heist": heist_config(), "default": HEIST_DEFAULTS, "range": HEIST_RANGE})


@app.route("/api/owner/heist", methods=["POST"])
@owner_only
def api_owner_heist_save():
    data = request.get_json(silent=True) or {}
    if data.get("reset"):
        new = dict(HEIST_DEFAULTS)
    else:
        new = {}
        for key, label in (("wait", "Join time"), ("run", "Start wait"), ("cooldown", "Cooldown")):
            lo, hi = HEIST_RANGE[key]
            v = data.get(key)
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                return jsonify({"success": False, "error": f"{label} must be a whole number from {lo} to {hi} seconds."}), 400
            new[key] = v
    if db_settings is None:
        return jsonify({"success": False, "error": "The database is not connected."}), 503
    try:
        db_settings.update_one({"_id": "heist_config"}, {"$set": new}, upsert=True)
    except Exception as e:
        print(f"[Heist Config Save Error] {e}")
        return jsonify({"success": False, "error": "Could not save. Please try again."}), 500
    return jsonify({"success": True, "heist": new})


# ----- Owner Panel: Rebrand -----
@app.route("/api/owner/brand")
@owner_only
def api_owner_brand():
    brand.refresh(force=True)
    bot = None
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": "brand_bot"}) or {}
            if doc.get("at"):
                bot = {"name": doc.get("name"), "short": doc.get("short"), "age": int(datetime.now().timestamp() - float(doc["at"]))}
        except Exception as e:
            print(f"[Brand Bot Status Error] {e}")
    return jsonify({"brand": brand.get(), "default": brand.DEFAULT, "limits": brand.LIMITS, "bot": bot})


@app.route("/api/owner/brand", methods=["POST"])
@owner_only
def api_owner_brand_save():
    data = request.get_json(silent=True) or {}
    if data.get("reset"):
        brand.reset()
        return jsonify({"success": True, "brand": brand.get()})
    cfg, err = brand.validate(data)
    if err:
        return jsonify({"success": False, "error": err}), 400
    try:
        brand.save(cfg)
    except Exception as e:
        print(f"[Brand Save Error] {e}")
        return jsonify({"success": False, "error": "Could not save. Please try again."}), 500
    return jsonify({"success": True, "brand": brand.get()})


# ----- Public numbers for the landing page (cached 10 minutes) and the owner's support link -----
def _logo_url() -> str:
    """The address of the site logo, or an empty string when the LOGO variable is not set to a usable link."""
    link = sitelogo.clean_logo_url(os.environ.get("LOGO"))
    return f"/brand/logo?v={sitelogo.fingerprint(link)}" if link else ""


@app.route("/brand/logo")
def brand_logo():
    """The logo picture. The site keeps its own copy, because Discord attachment links run out."""
    got = sitelogo.get_logo(db_settings, os.environ.get("LOGO"))
    if not got:
        return Response("No logo", status=404, headers={"Cache-Control": "public, max-age=60"})
    data, kind, fp = got
    tag = f'"{fp}"'
    headers = {"Cache-Control": "public, max-age=86400", "ETag": tag, "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; img-src 'self' data:"}
    if request.headers.get("If-None-Match") == tag:
        return Response(status=304, headers=headers)
    return Response(data, mimetype=kind, headers=headers)


@app.route("/api/public/stats")
def api_public_stats():
    data = sitelinks.public_stats(db_web_users, db_designs)
    resp = jsonify({"success": bool(data), **(data or {})})
    resp.headers["Cache-Control"] = "public, max-age=600"
    return resp


@app.route("/api/owner/links")
@owner_only
def api_owner_links():
    return jsonify({"success": True, "support_url": sitelinks.get_support_url(db_settings)})


@app.route("/api/owner/links", methods=["POST"])
@owner_only
def api_owner_links_save():
    data = request.get_json(silent=True) or {}
    try:
        url, err = sitelinks.save_support_url(db_settings, data.get("support_url", ""))
    except Exception as e:
        print(f"[Site Links Save Error] {e}")
        return jsonify({"success": False, "error": "Could not save. Please try again."}), 500
    if err:
        return jsonify({"success": False, "error": err}), 400
    return jsonify({"success": True, "support_url": url})


def sec_revoke_share(share_id: str):
    cfg = sec_config()
    if not cfg["triggers"]["share_abuse"]["on"]:
        return
    if cfg["dry_run"]:
        sec_log("share_abuse", 1, f"DRY RUN: would turn off share link {share_id}.", "dry-run", share_id)
        return
    try:
        if db_designs is not None:
            db_designs.update_one({"share_id": share_id}, {"$unset": {"share_id": ""}, "$set": {"on_profile": False}})
        else:
            for d in LOCAL_DESIGNS:
                if d.get("share_id") == share_id:
                    d.pop("share_id", None)
                    d["on_profile"] = False
        sec_log("share_abuse", 1, f"Share link {share_id} was opened too often.", "link turned off", share_id)
        if sec_count("strike:share_abuse", 600) >= 3:
            sec_raise(2, "share_abuse", SEC_TRIGGERS["share_abuse"]["label"] + ".", f"Link {share_id}")
    except Exception as e:
        print(f"[Security Revoke Error] {e}")


# ----- Owner Panel: Security tab -----
@app.route("/api/owner/security")
@owner_only
def api_owner_security():
    now = datetime.now(timezone.utc).timestamp()
    state = dict(sec_state())
    state.pop("_id", None)
    blocks = [{"kind": d["kind"], "value": d["value"], "label": d.get("label", ""), "reason": d.get("reason", ""), "trigger": d.get("trigger", ""),
               "minutes": max(1, int((float(d["until"]) - now) // 60) + 1)} for d in sec_blocks().values()]
    events = LOCAL_SEC["log"][:50]
    if db_sec_log is not None:
        try:
            events = [{k: v for k, v in e.items() if k != "_id"} for e in db_sec_log.find({}).sort("at", -1).limit(50)]
        except Exception as e:
            print(f"[Security Events Error] {e}")
    return jsonify({"level": int(state.get("level", 0)), "level_name": SEC_LEVEL_NAMES[int(state.get("level", 0))], "state": state,
                    "config": sec_config(), "triggers": {k: {"label": v["label"], "level": v["level"], "block_min": v["block_min"]} for k, v in SEC_TRIGGERS.items()},
                    "levels": SEC_LEVEL_NAMES, "blocks": blocks, "events": events, "now": now})


@app.route("/api/owner/security/config", methods=["POST"])
@owner_only
def api_owner_security_config():
    if not request.is_json:
        return jsonify({"success": False, "error": "Bad request."}), 400
    data = request.get_json(silent=True) or {}
    cfg = sec_config()
    try:
        if isinstance(data.get("enabled"), bool):
            cfg["enabled"] = data["enabled"]
        if isinstance(data.get("dry_run"), bool):
            cfg["dry_run"] = data["dry_run"]
        if "auto_unlock_minutes" in data:
            mins = int(data["auto_unlock_minutes"])
            if not 1 <= mins <= 1440:
                return jsonify({"success": False, "error": "Auto-unlock must be from 1 to 1440 minutes."}), 400
            cfg["auto_unlock_minutes"] = mins
        for name, t in (data.get("triggers") or {}).items():
            if name in cfg["triggers"] and isinstance(t, dict):
                if isinstance(t.get("on"), bool):
                    cfg["triggers"][name]["on"] = t["on"]
                if "threshold" in t:
                    th = int(t["threshold"])
                    if not 1 <= th <= 1000000:
                        return jsonify({"success": False, "error": "A number is out of range."}), 400
                    cfg["triggers"][name]["threshold"] = th
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Please type numbers only."}), 400
    sec_save_config(cfg)
    sec_log("config", 0, "Security settings changed by the owner.", "owner", str(session["user"]["id"]))
    return jsonify({"success": True})


@app.route("/api/owner/security/level", methods=["POST"])
@owner_only
def api_owner_security_level():
    if not request.is_json:
        return jsonify({"success": False, "error": "Bad request."}), 400
    try:
        level = int((request.get_json(silent=True) or {}).get("level"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Choose a level from 0 to 4."}), 400
    if not 0 <= level <= 4:
        return jsonify({"success": False, "error": "Choose a level from 0 to 4."}), 400
    sec_set_level(level, "manual", "Set by the owner in the Owner Panel." if level else "Unlocked by the owner in the Owner Panel.", by=str(session["user"]["id"]))
    return jsonify({"success": True})


@app.route("/api/owner/security/unblock", methods=["POST"])
@owner_only
def api_owner_security_unblock():
    data = request.get_json(silent=True) or {}
    kind, value = str(data.get("kind", "")), str(data.get("value", ""))
    if kind not in ("ip", "user") or not value or len(value) > 64:
        return jsonify({"success": False, "error": "Bad request."}), 400
    sec_unblock(kind, value)
    sec_log("unblock", 0, f"Unblocked {kind} {value}.", "owner", value)
    return jsonify({"success": True})


# ----- Owner Panel: Shop prices (Discord shop items and website cosmetics) -----
@app.route("/api/owner/shop")
@owner_only
def api_owner_shop():
    load_cosmetic_prices(force=True)
    discord_items = []
    if db_shop is not None:
        try:
            for it in db_shop.find({}, {"_id": 0}):
                discord_items.append({"key": str(it.get("key", "")), "name": str(it.get("name", "Item")), "price": int(it.get("price", 0)),
                                      "stock": "Unlimited" if it.get("stock") is None else int(it.get("stock", 0)), "sold": int(it.get("sold", 0))})
            discord_items.sort(key=lambda i: (i["price"], i["name"].lower()))
        except Exception as e:
            print(f"[Owner Shop Error] {e}")
    cosmetics = [{"id": it["id"], "kind": it["kind"], "name": it["name"], "price": it["list_price"], "default": shop_items.base_price(it["id"]),
                  "changed": it["id"] in shop_items.OVERRIDES} for it in shop_items.catalog()]
    return jsonify({"discord": discord_items, "cosmetics": cosmetics})


@app.route("/api/owner/shop/price", methods=["POST"])
@owner_only
def api_owner_shop_price():
    data = request.get_json(silent=True) or {}
    source, key = str(data.get("source", "")), str(data.get("key", ""))
    reset = data.get("price") in (None, "")
    price = None
    if not reset:
        try:
            price = int(data.get("price"))
        except (TypeError, ValueError):
            return jsonify({"success": False, "error": "Please type a whole number."}), 400
        if not 1 <= price <= 1000000:
            return jsonify({"success": False, "error": "The price must be from 1 to 1,000,000."}), 400
    if source == "discord":
        if db_shop is None or reset:
            return jsonify({"success": False, "error": "Type a new price for this item."}), 400
        res = db_shop.update_one({"key": key}, {"$set": {"price": price}})
        if not getattr(res, "matched_count", 1):
            return jsonify({"success": False, "error": "This item does not exist anymore."}), 404
        return jsonify({"success": True})
    if source == "cosmetic":
        if shop_items.base_price(key) is None:
            return jsonify({"success": False, "error": "This item does not exist."}), 404
        if db_settings is None:
            return jsonify({"success": False, "error": "The database is not connected."}), 503
        load_cosmetic_prices(force=True)
        prices = dict(shop_items.OVERRIDES)
        if reset:
            prices.pop(key, None)
        else:
            prices[key] = price
        db_settings.update_one({"_id": "shop_prices"}, {"$set": {"prices": prices}}, upsert=True)
        shop_items.set_overrides(prices)
        return jsonify({"success": True})
    return jsonify({"success": False, "error": "Bad request."}), 400


# ----- Sales: set in the Owner Panel, shown to everyone on the Sale tab -----
_SALES_CACHE = {"at": 0.0, "data": None}


def _sale_item_rows(sale: dict, custom_items: list) -> list:
    """The items a sale touches, with the normal price and the price this sale gives."""
    rows = []
    for it in shop_items.catalog():
        if shop_items._targets_item(sale, it["id"]):
            rows.append({"name": it["name"], "kind": it["kind"], "list_price": it["list_price"],
                         "sale_price": shop_items.discounted(it["list_price"], sale["percent"])})
    if any(t in ("all", "custom") for t in sale["targets"]):
        for ci in custom_items:
            rows.append({"name": ci["name"], "kind": "shop", "list_price": ci["price"],
                         "sale_price": shop_items.discounted(ci["price"], sale["percent"])})
    return rows


def _targets_text(targets: list) -> str:
    names = []
    for t in targets:
        if t == "all":
            return "Everything in the points shop"
        if t == "skins":
            names.append("All website themes")
        elif t == "colors":
            names.append("All name colors")
        elif t == "custom":
            names.append("Items from the Discord shop")
        else:
            kind, _, key = t.partition(":")
            if kind == "skin" and key in shop_items.SKINS:
                names.append(shop_items.SKINS[key][0] + " theme")
            elif kind == "color" and key in shop_items.NAME_COLORS:
                names.append(shop_items.NAME_COLORS[key][0] + " name color")
    return ", ".join(names)


@app.route("/api/sales")
def api_sales():
    now = datetime.now().timestamp()
    if _SALES_CACHE["data"] is not None and now - _SALES_CACHE["at"] < 20:
        resp = jsonify(_SALES_CACHE["data"])
        resp.headers["Cache-Control"] = "public, max-age=20"
        return resp
    load_cosmetic_prices(force=True)
    custom_items = []
    if db_shop is not None and any(t in ("all", "custom") for sl in shop_items.SALES for t in sl["targets"]):
        try:
            custom_items = [{"name": str(i.get("name", "Item"))[:60], "price": int(i.get("price", 0))}
                            for i in db_shop.find({}, {"_id": 0, "name": 1, "price": 1}).limit(60)]
        except Exception as e:
            print(f"[Sales Error] {e}")
    out = []
    for sale in shop_items.SALES:
        state = shop_items.sale_state(sale, now)
        if state == "ended":
            continue
        rows = _sale_item_rows(sale, custom_items)
        out.append({"id": sale["id"], "title": sale["title"], "percent": sale["percent"], "state": state, "starts": sale["starts"],
                    "ends": sale["ends"], "note": sale["note"], "applies_to": _targets_text(sale["targets"]), "items": rows[:60],
                    "more": max(0, len(rows) - 60)})
    out.sort(key=lambda x: (x["state"] != "active", x["ends"] or 9e12, -x["percent"]))
    data = {"success": True, "now": now, "sales": out,
            "note": "A sale is taken off the normal price. If two sales cover the same item, you get the bigger one. Premium discounts come after a sale."}
    _SALES_CACHE.update({"at": now, "data": data})
    resp = jsonify(data)
    resp.headers["Cache-Control"] = "public, max-age=20"
    return resp


def _owner_sales_payload():
    now = datetime.now().timestamp()
    rows = [dict(sl, state=shop_items.sale_state(sl, now)) for sl in shop_items.SALES]
    groups = [{"id": "all", "name": "Everything"}, {"id": "skins", "name": "All website themes"},
              {"id": "colors", "name": "All name colors"}, {"id": "custom", "name": "Items from the Discord shop"}]
    singles = [{"id": it["id"], "name": it["name"] + (" theme" if it["kind"] == "skin" else " name color"), "list_price": it["list_price"]}
               for it in shop_items.catalog()]
    return {"sales": rows, "groups": groups, "items": singles, "max": shop_items.MAX_SALES}


@app.route("/api/owner/sales")
@owner_only
def api_owner_sales():
    load_cosmetic_prices(force=True)
    return jsonify(_owner_sales_payload())


@app.route("/api/owner/sales/save", methods=["POST"])
@owner_only
def api_owner_sales_save():
    data = request.get_json(silent=True) or {}
    action = str(data.get("action", ""))
    if db_settings is None:
        return jsonify({"success": False, "error": "The database is not connected."}), 503
    load_cosmetic_prices(force=True)
    sales = [dict(x) for x in shop_items.SALES]
    now = int(datetime.now().timestamp())
    if action == "delete":
        sid = str(data.get("id", ""))
        left = [x for x in sales if x["id"] != sid]
        if len(left) == len(sales):
            return jsonify({"success": False, "error": "This sale does not exist anymore."}), 404
        sales = left
    elif action in ("add", "edit"):
        cand = shop_items.clean_sale({
            "id": str(data.get("id") or "") if action == "edit" else uuid.uuid4().hex[:10],
            "title": data.get("title"), "percent": data.get("percent"), "targets": data.get("targets"),
            "starts": data.get("starts") or 0, "ends": data.get("ends") or 0, "note": data.get("note"),
            "created": now}, None)
        if cand is None:
            return jsonify({"success": False, "error": "Check the form: a title, a discount from 1 to 90, at least one item, and an end time after the start."}), 400
        if cand["ends"] and cand["ends"] <= now:
            return jsonify({"success": False, "error": "The end time has already passed."}), 400
        if action == "edit":
            idx = next((i for i, x in enumerate(sales) if x["id"] == cand["id"]), -1)
            if idx < 0:
                return jsonify({"success": False, "error": "This sale does not exist anymore."}), 404
            cand["created"] = sales[idx].get("created") or now
            sales[idx] = cand
        else:
            # sales that ended more than 30 days ago are dropped to keep room
            sales = [x for x in sales if not (x["ends"] and now - x["ends"] > 30 * 86400)]
            if len(sales) >= shop_items.MAX_SALES:
                return jsonify({"success": False, "error": f"You can keep up to {shop_items.MAX_SALES} sales. Delete an old one first."}), 400
            sales.append(cand)
    else:
        return jsonify({"success": False, "error": "Bad request."}), 400
    db_settings.update_one({"_id": "shop_prices"}, {"$set": {"sales": sales}}, upsert=True)
    shop_items.set_sales(sales)
    _SALES_CACHE["data"] = None
    out = _owner_sales_payload()
    out["success"] = True
    return jsonify(out)


@app.route("/api/live")
def api_live():
    """Small status check the page asks for every few seconds, so owner changes show up without a refresh."""
    user = session.get("user") or {}
    uid = str(user.get("id", ""))
    personal = ((_web_user(uid) or {}).get("theme_mode") if uid else "") or ""
    m = get_maintenance()
    resp = jsonify({
        "theme": personal if personal in ("dark", "light") else get_site_theme(),
        "free_mode": get_free_mode(),
        "skin": _equipped(uid)["skin"] if uid else "",
        "design": design_of(uid),
        "premium": bool(uid) and is_user_premium(uid),
        "tier": user_tier(uid) if uid else "",
        "maintenance": {"on": bool(m["on"]) and not can_bypass_lock(), "message": m["message"] or DEFAULT_MAINTENANCE_TEXT},
    })
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/")
def index():
    user = session.get("user")
    if user and is_blocked_user(user.get("id")):
        return BANNED_PAGE, 403
    roblox_user = session.get("roblox_user")
    is_premium = False
    if user and user.get("id") and not _web_user(user["id"]):
        remember_web_user(user["id"], user.get("username"), user.get("username"), user.get("avatar"))  # for people who logged in before
    personal_theme = ((_web_user(user["id"]) or {}).get("theme_mode") if user and user.get("id") else "") or ""
    pending_share = session.get("pending_share", "") if user else ""
    if pending_share:
        session.pop("pending_share", None)

    tier = ""
    if user and user.get("id"):
        is_premium = is_user_premium(user["id"])
        tier = user_tier(user["id"])
        if db_users is not None and not roblox_user:
            try:
                p_doc = db_users.find_one({"discord_id": str(user["id"])})
                if p_doc and p_doc.get("roblox_data"):
                    roblox_user = p_doc["roblox_data"]
                    session["roblox_user"] = roblox_user
            except Exception as e:
                print(f"[Mongo Fetch User Error] {e}")

    return render_template(
        "index.html",
        user=user,
        roblox_user=roblox_user,
        is_premium=is_premium,
        tier=tier,
        themed=bool(is_premium or tier),     # the gold or lavender look: TE Premium, staff and owner all get it
        discord_client_id=DISCORD_CLIENT_ID,
        site_theme=(personal_theme if personal_theme in ("dark", "light") else get_site_theme()),
        design=(user_design := design_of(user["id"] if user and user.get("id") else "")),
        design_css=designs.css(user_design),
        designs=designs.catalog(),
        default_design=get_default_design(),
        brand_short=brand.get()["short"],
        logo_url=_logo_url(),
        skin=(_equipped(str(user["id"]))["skin"] if user and user.get("id") else ""),
        skin_css=shop_items.skin_css() + "\n" + shop_items.name_color_css(),
        free_mode=get_free_mode(),
        support_url=sitelinks.get_support_url(db_settings),
        pending_share=pending_share,
        is_owner=bool(user and str(user.get('id', '')) in OWNER_IDS),
        tos_gate=not tos_accepted(include_owner=True),
    )


@app.route("/login")
def login():
    to = re.sub(r"[^a-z]", "", str(request.args.get("to", "")).lower())[:20]
    if to:
        session["after_login"] = to
    t = str(request.args.get("t", ""))
    if _TRANSCRIPT_TOKEN.match(t):      # a private transcript link: come back to it after signing in
        session["after_login_t"] = t
    if not DISCORD_CLIENT_ID or not DISCORD_REDIRECT_URI:
        return "Discord Auth configuration missing.", 500
    scope = "identify guilds"
    discord_auth_url = (
        f"https://discord.com/api/oauth2/authorize?client_id={DISCORD_CLIENT_ID}"
        f"&redirect_uri={requests.utils.quote(DISCORD_REDIRECT_URI)}&response_type=code&scope={scope}"
    )
    # prompt=none: if this Discord account already allowed the site, Discord signs in at once with no screen.
    # First time (or after the person removed access), Discord sends them back with an error and we ask normally.
    if not request.args.get("force"):
        discord_auth_url += "&prompt=none"
    return redirect(discord_auth_url)


@app.route("/callback")
def callback():
    code = request.args.get("code")
    if not code:
        # prompt=none cannot sign in silently (never allowed before, or Discord needs a login): show the normal screen
        if request.args.get("error") in ("interaction_required", "login_required", "consent_required"):
            return redirect(url_for("login", force=1))
        return redirect(url_for("index"))

    data = {
        "client_id": DISCORD_CLIENT_ID,
        "client_secret": DISCORD_CLIENT_SECRET,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": DISCORD_REDIRECT_URI
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}

    try:
        token_res = requests.post("https://discord.com/api/oauth2/token", data=data, headers=headers)
        token_json = token_res.json()
        access_token = token_json.get("access_token")

        if not access_token:
            return redirect(url_for("index"))

        user_res = requests.get(
            "https://discord.com/api/users/@me",
            headers={"Authorization": f"Bearer {access_token}"}
        )
        user_data = user_res.json()

        avatar_id = user_data.get("avatar")
        user_id = user_data.get("id")
        avatar_url = f"https://cdn.discordapp.com/avatars/{user_id}/{avatar_id}.png" if avatar_id else "https://cdn.discordapp.com/embed/avatars/0.png"

        try:  # servers where this person is Administrator or owner (used by the ticket dashboard)
            g_res = requests.get("https://discord.com/api/users/@me/guilds", headers={"Authorization": f"Bearer {access_token}"}, timeout=8)
            g_list = g_res.json() if g_res.ok else None
            if isinstance(g_list, list) and db_settings is not None:
                admin = [{"id": str(g["id"]), "name": str(g.get("name", ""))[:100], "icon": g.get("icon") or "", "owner": bool(g.get("owner"))}
                         for g in g_list if isinstance(g, dict) and (g.get("owner") or (int(g.get("permissions") or 0) & 0x8))]
                db_settings.update_one({"_id": f"webguilds:{user_id}"}, {"$set": {"guilds": admin[:200], "at": datetime.now(timezone.utc).timestamp()}}, upsert=True)
        except Exception as e:
            print(f"[OAuth Guilds Error] {e}")

        if is_web_banned(user_id):
            session.clear()
            return BANNED_PAGE, 403
        session.permanent = True
        remember_web_user(user_id, user_data.get("global_name") or user_data.get("username"), user_data.get("username"), avatar_url)
        session["user"] = {
            "id": user_id,
            "username": user_data.get("username"),
            "discriminator": user_data.get("discriminator"),
            "avatar": avatar_url
        }
    except Exception as e:
        print(f"[OAuth Callback Error] {e}")

    back_t = session.pop("after_login_t", "")
    if _TRANSCRIPT_TOKEN.match(back_t or ""):
        return redirect(url_for("ticket_transcript", token=back_t))
    back = session.pop("after_login", "")
    return redirect(url_for("index", page=back) if back else url_for("index"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/generate-blueprint", methods=["POST"])
def generate_blueprint_endpoint():
    try:
        data = request.get_json() or {}
        prompt = data.get("prompt", "").strip()
        server_id = data.get("server_id", "").strip()

        if not prompt:
            return jsonify({"success": False, "error": "Prompt is required."}), 400

        user = session.get("user")
        if not user:
            return jsonify({"success": False, "error": "Unauthorized. Please log in with Discord."}), 401

        # Free limit: standard members get a few AI generations per day (TE Premium has no limit)
        user_id = str(user.get("id", "0"))
        limit = 0 if is_user_premium(user_id) else get_ai_per_day()
        if limit > 0 and ai_used_today(user_id) >= limit:
            return jsonify({
                "success": False,
                "error": f"You used all {limit} free AI generations for today. They come back at 00:00 Tokyo time. TE Premium members have no limit."
            }), 429

        # Call ai_brain.generate_server_layout directly via asyncio
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            ai_result = loop.run_until_complete(
                ai_brain.generate_server_layout(
                    prompt=prompt,
                    server_id=server_id,
                    user_info=user
                )
            )
        finally:
            loop.close()

        if not ai_result or not ai_result.get("success"):
            error_msg = ai_result.get("error") if ai_result else "AI layout generation failed."
            return jsonify({"success": False, "error": error_msg}), 500

        if limit > 0:
            record_ai_use(user_id)  # only successful generations count
        blueprint = ai_result.get("data", {})
        save_design(user_id, "generated", prompt, blueprint)
        return jsonify({"success": True, "blueprint": blueprint}), 200

    except Exception as e:
        print(f"[Generate Blueprint Error] {e}")
        return jsonify({"success": False, "error": f"Generation failed: {str(e)}"}), 500


@app.route("/edit-blueprint", methods=["POST"])
def edit_blueprint_endpoint():
    """TE Premium only: change an existing layout with a short instruction."""
    try:
        user = session.get("user")
        if not user:
            return jsonify({"success": False, "error": "Unauthorized. Please log in with Discord."}), 401
        if not is_user_premium(str(user.get("id", "0"))):
            return jsonify({"success": False, "error": "Edit with AI is a TE Premium feature."}), 403

        data = request.get_json() or {}
        instruction = str(data.get("instruction", "")).strip()
        layout = data.get("layout")
        if not instruction or len(instruction) > 500:
            return jsonify({"success": False, "error": "Write what you want to change (up to 500 characters)."}), 400
        if not isinstance(layout, dict) or len(json.dumps(layout)) > 150000:
            return jsonify({"success": False, "error": "The layout is missing or too big."}), 400

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            result = loop.run_until_complete(ai_brain.edit_server_layout(layout, instruction))
        finally:
            loop.close()

        if not result.get("success"):
            return jsonify({"success": False, "error": result.get("error", "Edit failed.")}), 500
        save_design(str(user.get("id", "0")), "ai_edit", instruction, result["data"])
        return jsonify({"success": True, "blueprint": result["data"]}), 200
    except Exception as e:
        print(f"[Edit Blueprint Error] {e}")
        return jsonify({"success": False, "error": f"Edit failed: {str(e)}"}), 500


# =====================================================================
# SUBMIT COOLDOWN: one person can submit at most "max" designs in "minutes" minutes.
# The owner sets both numbers in the Owner Panel (Rules tab). max = 0 turns the limit off.
# Owner and staff are never limited. Submission times are kept in the database, because a
# serverless host forgets anything kept only in memory.
# =====================================================================
COOLDOWN_DEFAULT = {"max": 3, "minutes": 10, "p_max": 10, "p_minutes": 5}   # p_ = TE Premium: more designs, shorter wait
COOLDOWN_LIMITS = {"max": (0, 100), "minutes": (1, 1440), "p_max": (0, 100), "p_minutes": (1, 1440)}
_COOLDOWN_LOCAL = {}


def get_submit_cooldown(premium=None) -> dict:
    """premium=None gives all four numbers. premium=True/False gives {"max", "minutes"} for that kind of member."""
    cfg = dict(COOLDOWN_DEFAULT)
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": "submit_cooldown"}) or {}
            for key, (lo, hi) in COOLDOWN_LIMITS.items():
                v = doc.get(key)
                if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi:
                    cfg[key] = v
        except Exception as e:
            print(f"[Cooldown Read Error] {e}")
    if premium is None:
        return cfg
    return {"max": cfg["p_max"], "minutes": cfg["p_minutes"]} if premium else {"max": cfg["max"], "minutes": cfg["minutes"]}


def _fmt_wait(seconds: int) -> str:
    seconds = max(1, int(seconds))
    m, sec = divmod(seconds, 60)
    h, m = divmod(m, 60)
    parts = []
    if h:
        parts.append(f"{h} hour{'s' if h != 1 else ''}")
    if m:
        parts.append(f"{m} minute{'s' if m != 1 else ''}")
    if sec and not h:
        parts.append(f"{sec} second{'s' if sec != 1 else ''}")
    return " ".join(parts)


def cooldown_wait(user_id: str) -> int:
    """Seconds this person still has to wait, or 0 if they can submit now. Changes nothing."""
    uid = str(user_id)
    if uid in OWNER_IDS or uid in HARDCODED_STAFF:
        return 0
    cfg = get_submit_cooldown(is_user_premium(uid))
    if cfg["max"] <= 0:
        return 0
    now = datetime.now().timestamp()
    window = cfg["minutes"] * 60
    try:
        if db_settings is not None:
            stamps = (db_settings.find_one({"_id": f"subs:{uid}"}) or {}).get("ts") or []
        else:
            stamps = _COOLDOWN_LOCAL.get(uid, [])
    except Exception:
        return 0
    recent = sorted(float(t) for t in stamps if now - float(t) < window)
    return int(recent[len(recent) - cfg["max"]] + window - now) + 1 if len(recent) >= cfg["max"] else 0


def cooldown_take(user_id: str):
    """Reserves one submission. Returns (True, stamp) or (False, seconds_to_wait)."""
    uid = str(user_id)
    if uid in OWNER_IDS or uid in HARDCODED_STAFF:
        return True, None
    cfg = get_submit_cooldown(is_user_premium(uid))
    if cfg["max"] <= 0:
        return True, None
    now = datetime.now().timestamp()
    window = cfg["minutes"] * 60
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": f"subs:{uid}"}) or {}
            recent = sorted(float(t) for t in (doc.get("ts") or []) if now - float(t) < window)
            if len(recent) >= cfg["max"]:
                return False, int(recent[len(recent) - cfg["max"]] + window - now) + 1
            recent.append(now)
            db_settings.update_one({"_id": f"subs:{uid}"}, {"$set": {"ts": recent[-100:]}}, upsert=True)
            return True, now
        except Exception as e:
            print(f"[Cooldown Error] {e}")
    recent = sorted(t for t in _COOLDOWN_LOCAL.get(uid, []) if now - t < window)
    if len(recent) >= cfg["max"]:
        return False, int(recent[len(recent) - cfg["max"]] + window - now) + 1
    recent.append(now)
    _COOLDOWN_LOCAL[uid] = recent[-100:]
    return True, now


def cooldown_refund(user_id: str, stamp):
    """Gives the reservation back when the design could not be delivered."""
    if stamp is None:
        return
    uid = str(user_id)
    try:
        if db_settings is not None:
            db_settings.update_one({"_id": f"subs:{uid}"}, {"$pull": {"ts": stamp}})
        elif uid in _COOLDOWN_LOCAL and stamp in _COOLDOWN_LOCAL[uid]:
            _COOLDOWN_LOCAL[uid].remove(stamp)
    except Exception as e:
        print(f"[Cooldown Refund Error] {e}")


@app.route("/api/owner/cooldown")
@owner_only
def api_owner_cooldown():
    return jsonify({"success": True, "cooldown": get_submit_cooldown(), "limits": COOLDOWN_LIMITS})


@app.route("/api/owner/cooldown", methods=["POST"])
@owner_only
def api_owner_cooldown_save():
    data = request.get_json(silent=True) or {}
    current = get_submit_cooldown()
    names = {"max": "Designs", "minutes": "Minutes", "p_max": "TE Premium designs", "p_minutes": "TE Premium minutes"}
    cfg = {}
    for key, (lo, hi) in COOLDOWN_LIMITS.items():
        if key.startswith("p_") and key not in data:
            cfg[key] = current[key]            # not sent: keep what is saved
            continue
        v = data.get(key)
        if isinstance(v, bool) or not isinstance(v, int) or not (lo <= v <= hi):
            return jsonify({"success": False, "error": f"{names[key]} must be a whole number from {lo} to {hi}."}), 400
        cfg[key] = v
    if db_settings is None:
        return jsonify({"success": False, "error": "No database is connected, so this can't be saved."}), 503
    try:
        db_settings.update_one({"_id": "submit_cooldown"}, {"$set": cfg}, upsert=True)
    except Exception as e:
        print(f"[Cooldown Save Error] {e}")
        return jsonify({"success": False, "error": "Could not save. Please try again."}), 500
    return jsonify({"success": True, "cooldown": get_submit_cooldown()})


# =====================================================================
# TERMS OF SERVICE: shown inside the site (no page reload). The owner edits the text in the Owner Panel.
# Plain text only. "# Heading" lines and "- bullet" lines are the only formatting, and the page escapes everything.
# =====================================================================
TOS_MAX_CHARS = 20000
TOS_DEFAULT = """# Terms of Service

By signing in to or using Template Engine, you agree to these terms.

# What Template Engine does
Template Engine designs Discord server layouts and builds them with the Template Engine bot. You are responsible for what you ask it to build and for the servers you use it on.

# Your account
- You sign in with Discord. We keep your Discord ID, username and avatar to run the site.
- Keep your account to yourself. You are responsible for what is done with it.
- You must follow the Discord Terms of Service and Community Guidelines.

# What you can't do
- Use Template Engine on a server you do not own or manage.
- Build servers that break the law, harass people or share harmful content.
- Try to break, overload or get around the site, its limits or its payments.
- Submit designs faster than the submission limit allows.

# Your designs
You own the designs you create. We keep them so you can open them later. Designs you choose to share can be seen by anyone with the link.

# Building and TE Premium
While the build price is on, a standard build costs TE points, which you earn by being active, and a build starts only after payment is confirmed. TE Premium members build without paying and have no limits. TE Premium is bought with TE points in the shop. The price can be switched off or changed at any time, and standard members have a weekly limit on builds.

# Limits and availability
Some features have limits, such as how many designs you can submit in a short time. We can change limits, pause the site for maintenance, or change or remove features at any time.

# Blocks and bans
We can block a person or a server from Template Engine, or from the website only, if these terms are broken.

# Changes to these terms
We can update these terms. If you keep using Template Engine after a change, you accept the new terms.

# Contact
Questions? Ask the staff in the Template Engine Discord server.
"""
_TOS_LOCAL = {"text": None}


def get_tos() -> str:
    if db_settings is not None:
        try:
            text = (db_settings.find_one({"_id": "tos"}) or {}).get("text")
            if isinstance(text, str) and text.strip():
                return text
        except Exception as e:
            print(f"[ToS Read Error] {e}")
    return _TOS_LOCAL["text"] or TOS_DEFAULT


# The version goes up by one each time the owner publishes an update. Version 0 means nothing was ever published,
# and then nobody is asked to agree. Everyone who has not agreed to the current version gets the pop-up.
_TOSV = {"at": 0.0, "v": 0}


def tos_hash(text: str) -> str:
    """A short fingerprint of the text, so the record shows exactly which wording someone agreed to."""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


def tos_snapshot(version: int, text: str, how: str = "publish"):
    """Keeps the text of a published version. Called when the owner publishes, and (for versions published before
    this record existed) the first time someone agrees. A later quiet edit updates the saved text of the same version."""
    if version < 1:
        return
    now = datetime.now(timezone.utc).timestamp()
    doc = {"text": text, "hash": tos_hash(text), "edited_at": now}
    if db_settings is not None:
        try:
            db_settings.update_one({"_id": f"tosver:{version}"},
                                   {"$set": doc, "$setOnInsert": {"version": version, "at": now, "captured": how, "anon": 0}}, upsert=True)
        except Exception as e:
            print(f"[ToS Snapshot Error] {e}")
    else:
        _TOS_LOCAL_RECORDS["versions"].setdefault(version, {"version": version, "at": now, "captured": how, "anon": 0}).update(doc)


def tos_record_accept(version: int, user: dict):
    """Writes who agreed to which version and when (once per person per version; the first time is kept).
    Visitors who are not logged in cannot be named, so they are only counted."""
    now = datetime.now(timezone.utc).timestamp()
    text = get_tos()
    h = tos_hash(text)
    uid = str((user or {}).get("id") or "")
    try:
        if db_settings is not None:
            if db_settings.find_one({"_id": f"tosver:{version}"}, {"_id": 1}) is None:
                tos_snapshot(version, text, "first_accept")
            if not uid:
                db_settings.update_one({"_id": f"tosver:{version}"}, {"$inc": {"anon": 1}})
        elif version not in _TOS_LOCAL_RECORDS["versions"]:
            tos_snapshot(version, text, "first_accept")
        if not uid:
            if db_settings is None:
                _TOS_LOCAL_RECORDS["versions"][version]["anon"] += 1
            return
        row = {"user_id": uid, "version": version, "hash": h}
        name = str(user.get("username") or user.get("global_name") or "")[:64]
        if db_tos_accept is not None:
            db_tos_accept.update_one({"_id": f"{version}:{uid}"}, {"$setOnInsert": {**row, "username": name, "at": now}}, upsert=True)
        elif not any(a["user_id"] == uid and a["version"] == version for a in _TOS_LOCAL_RECORDS["accepts"]):
            _TOS_LOCAL_RECORDS["accepts"].append({**row, "username": name, "at": now})
    except Exception as e:
        print(f"[ToS Record Error] {e}")
_TOS_LOCAL_VERSION = {"v": 0}


def get_tos_version(fresh: bool = False) -> int:
    now = datetime.now().timestamp()
    if not fresh and now - _TOSV["at"] < 15:
        return _TOSV["v"]
    v = _TOS_LOCAL_VERSION["v"]
    if db_settings is not None:
        try:
            raw = (db_settings.find_one({"_id": "tos"}) or {}).get("version", 0)
            v = int(raw) if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0 else 0
        except Exception as e:
            print(f"[ToS Version Read Error] {e}")
    _TOSV["at"], _TOSV["v"] = now, v
    return v


def tos_accepted(include_owner: bool = False) -> bool:
    """True when this visitor already agreed to the current version, or nothing was published yet."""
    v = get_tos_version()
    if v < 1:
        return True
    user = session.get("user") or {}
    uid = str(user.get("id", ""))
    if uid and uid in OWNER_IDS and not include_owner:
        return True                                   # the owner can never be locked out of the owner panel
    if session.get("tos_v") == v or request.cookies.get("te_tos") == str(v):
        return True
    if uid:
        try:
            if (_web_user(uid) or {}).get("tos_v") == v:
                return True
        except Exception as e:
            print(f"[ToS Accept Read Error] {e}")
    return False


# paths a person must still reach before they have agreed
_TOS_OPEN_PATHS = ("/api/tos", "/api/live")


@app.before_request
def tos_gate():
    path = request.path
    if not (path.startswith("/api/") or path in ("/generate-blueprint", "/edit-blueprint")):
        return None
    if path.startswith(_TOS_OPEN_PATHS) or path.startswith("/api/owner/") or tos_accepted():
        return None
    return jsonify({"success": False, "tos_required": True, "error": "Please read and agree to the updated Terms of Service to keep using Template Engine."}), 403


# ---------- /terms: the Terms of Service as a page of its own (opens in a new tab, and Discord can unfurl the link) ----------
def _tos_blocks(text: str) -> list:
    """Turns the owner's plain text into [("h", str), ("p", [lines]), ("ul", [items])]. Nothing here is HTML; Jinja escapes it."""
    out, para, items = [], [], []
    def flush():
        nonlocal para, items
        if para:
            out.append(("p", para)); para = []
        if items:
            out.append(("ul", items)); items = []
    for raw in str(text or "").replace("\r", "").split("\n"):
        line = raw.strip()
        if not line:
            flush(); continue
        m = _re.match(r"^#{1,3}\s+(.+)$", line)
        b = _re.match(r"^[-*]\s+(.+)$", line)
        if m:
            flush(); out.append(("h", m.group(1)))
        elif b:
            if para:
                out.append(("p", para)); para = []
            items.append(b.group(1))
        else:
            if items:
                out.append(("ul", items)); items = []
            para.append(line)
    flush()
    if out and out[0][0] == "h" and out[0][1].strip().lower() == "terms of service":
        out.pop(0)                                   # the page already has this as its title
    return out


TERMS_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Terms of Service - Template Engine</title>
<meta name="description" content="{{ summary }}">
<meta property="og:type" content="website"><meta property="og:site_name" content="Template Engine">
<meta property="og:title" content="Terms of Service - Template Engine"><meta property="og:description" content="{{ summary }}">
<meta name="theme-color" content="#1a1b1e">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600;700&display=swap">
<style>
:root{--bg:#1a1b1e;--panel:#222327;--edge:#36373d;--text:#f2f2f3;--sub:#a7a8ae;--acc:#6aa6ff;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font-family:"Geist",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;line-height:1.65;padding:16px}
.wrap{max-width:720px;margin:0 auto;border:1px solid var(--edge);border-radius:16px;background:var(--panel);padding:28px}
h1{margin:0;font-size:1.6rem;font-weight:600;letter-spacing:-.02em}.sub{color:var(--sub);font-size:.82rem;margin:4px 0 22px}
h2{margin:26px 0 6px;font-size:1.05rem;font-weight:600;line-height:1.3}p{margin:0 0 12px;color:var(--sub)}ul{margin:0 0 12px;padding-left:22px;color:var(--sub)}li{margin:0 0 6px}
.foot{margin-top:28px;padding-top:16px;border-top:1px solid var(--edge);text-align:center}.foot a{color:var(--sub);font-size:.82rem}.foot a:hover{color:var(--text)}
a:focus-visible{outline:2px solid #8dbcff;outline-offset:2px}
@media (max-width:480px){.wrap{padding:20px 16px}h1{font-size:1.4rem}}
</style></head><body><main class="wrap">
<h1>Terms of Service</h1>
<div class="sub">Template Engine{% if version %} | Version {{ version }}{% endif %}{% if updated %} | Updated {{ updated }}{% endif %}</div>
{% for kind, val in blocks %}{% if kind == "h" %}<h2>{{ val }}</h2>{% elif kind == "ul" %}<ul>{% for i in val %}<li>{{ i }}</li>{% endfor %}</ul>{% else %}<p>{% for l in val %}{{ l }}{% if not loop.last %}<br>{% endif %}{% endfor %}</p>{% endif %}{% endfor %}
<div class="foot"><a href="/">Open Template Engine</a></div></main></body></html>"""


@app.route("/terms")
def terms_page():
    text = get_tos()
    blocks = _tos_blocks(text)
    first = next((v for k, v in blocks if k == "p"), None)
    summary = (" ".join(first) if first else "The Terms of Service for Template Engine.")[:200]
    updated = ""
    if db_settings is not None:
        try:
            at = (db_settings.find_one({"_id": "tos"}) or {}).get("at")
            if isinstance(at, (int, float)):
                updated = datetime.fromtimestamp(at, timezone.utc).strftime("%d %b %Y")
        except Exception as e:
            print(f"[Terms Read Error] {e}")
    resp = make_response(render_template_string(TERMS_PAGE, blocks=blocks, summary=summary, version=get_tos_version(), updated=updated))
    resp.headers["Cache-Control"] = "no-cache"
    return resp


_UPDATES_CACHE = {"at": 0.0, "items": []}


@app.route("/api/updates")
def api_updates():
    """The updates the owner published, for the What's new pop-up. Read at most once a minute per server instance."""
    now = datetime.now(timezone.utc).timestamp()
    if now - _UPDATES_CACHE["at"] > 60:
        items = []
        if db_updates is not None:
            try:
                for d in db_updates.find({}, {"_id": 0, "dm": 0, "by": 0}).sort("at", -1).limit(10):
                    items.append({
                        "id": str(d.get("id", "")), "at": float(d.get("at") or 0), "edited": float(d.get("edited") or 0),
                        "title": str(d.get("title") or "")[:100], "header": str(d.get("header") or "")[:150],
                        "body": str(d.get("body") or "")[:1400], "note": str(d.get("note") or "")[:250],
                    })
            except Exception as e:
                print(f"[Updates Read Error] {e}")
                items = _UPDATES_CACHE["items"]
        _UPDATES_CACHE.update(at=now, items=items)
    return jsonify({"success": True, "updates": _UPDATES_CACHE["items"]}), 200, {"Cache-Control": "public, max-age=60"}


@app.route("/api/owner/updates")
@owner_only
def api_owner_updates():
    """The published updates with their DM progress, and how many people a DM would reach."""
    items, recipients = [], 0
    if db_updates is not None:
        try:
            for d in db_updates.find({}).sort("at", -1).limit(20):
                dm = d.get("dm") or {}
                items.append({
                    "id": str(d.get("id") or d.get("_id")), "at": float(d.get("at") or 0),
                    "title": str(d.get("title") or ""), "header": str(d.get("header") or ""),
                    "body": str(d.get("body") or ""), "note": str(d.get("note") or ""),
                    "dm": {"state": str(dm.get("state") or "off"), "total": int(dm.get("total") or 0),
                           "sent": int(dm.get("sent") or 0), "failed": int(dm.get("failed") or 0)},
                })
        except Exception as e:
            print(f"[Owner Updates Error] {e}")
    if db_web_users is not None:
        try:
            # the same filter the bot uses when it sends: website users who have not opted out, minus banned and blacklisted ones
            recipients = sum(1 for d in db_web_users.find({"no_update_dms": {"$ne": True}}, {"_id": 1}).limit(5200)
                             if str(d["_id"]).isdigit() and not is_blocked_user(str(d["_id"])))
        except Exception as e:
            print(f"[Owner Updates Error] {e}")
    return jsonify({"success": True, "updates": items, "recipients": recipients})


@app.route("/api/tos")
def api_tos():
    return jsonify({"success": True, "text": get_tos(), "version": get_tos_version()})


@app.route("/api/tos/accept", methods=["POST"])
def api_tos_accept():
    v = get_tos_version(fresh=True)
    sent = (request.get_json(silent=True) or {}).get("version")
    if v < 1:
        return jsonify({"success": True, "version": v})
    if isinstance(sent, bool) or sent != v:
        return jsonify({"success": False, "error": "The Terms of Service were just updated. Please read the new version.", "version": v}), 409
    session["tos_v"] = v
    user = session.get("user") or {}
    tos_record_accept(v, user)
    if user.get("id"):
        try:
            _web_user_update(str(user["id"]), {"tos_v": v, "tos_at": datetime.now(timezone.utc).timestamp()})
        except Exception as e:
            print(f"[ToS Accept Save Error] {e}")
    resp = jsonify({"success": True, "version": v})
    resp.set_cookie("te_tos", str(v), max_age=31536000, samesite="Lax", httponly=True, secure=request.is_secure)
    return resp


# ----- where the "Terms of Service updated" notice is posted -----
_TOS_NOTICE_LOCAL = {"channel_id": None}


TOS_NOTICE_DEFAULT_CHANNEL = "1585198367137341440"   # used until the owner picks another channel or switches notices off


def get_tos_notice_channel() -> str:
    """The saved channel; an explicit empty value means the owner turned notices off. Nothing saved means the default."""
    if db_settings is not None:
        try:
            doc = db_settings.find_one({"_id": "tos_notice"}) or {}
            if "channel_id" in doc:
                cid = str(doc.get("channel_id") or "")
                return cid if _re.fullmatch(r"\d{17,20}", cid) else ""
            return TOS_NOTICE_DEFAULT_CHANNEL
        except Exception as e:
            print(f"[ToS Channel Read Error] {e}")
    v = _TOS_NOTICE_LOCAL["channel_id"]
    return TOS_NOTICE_DEFAULT_CHANNEL if v is None else v


def announce_tos_update(version: int, site_url: str):
    """Posts the notice with the bot. Returns (posted, note). A failure never undoes the update."""
    cid = get_tos_notice_channel()
    if not cid:
        return False, "No notice channel is set, so nothing was posted. Set one below or run /tosnotice in the channel."
    if not DISCORD_BOT_TOKEN:
        return False, "The bot token is not set on the website, so nothing was posted."
    embed = {
        "title": "Terms of Service updated",
        "description": f"We updated the Terms of Service. Please visit the website to read the new terms and agree to them so you can keep using it.\n\n{site_url}",
        "color": 0x6AA6FF,
        "footer": {"text": brand.apply(f"Template Engine | Terms of Service version {version}")},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    try:
        res = requests.post(f"https://discord.com/api/v10/channels/{cid}/messages", headers={"Authorization": f"Bot {DISCORD_BOT_TOKEN}"},
                            json={"embeds": [embed], "allowed_mentions": {"parse": []}}, timeout=15)
        if res.status_code in (200, 201):
            return True, "Posted in the notice channel."
        print(f"[ToS Notice] Discord answered {res.status_code}: {res.text[:200]}")
        return False, f"The update is live, but Discord refused the notice (HTTP {res.status_code}). Check the bot can send messages and embed links in that channel."
    except Exception as e:
        print(f"[ToS Notice Error] {e}")
        return False, "The update is live, but the notice could not be posted. Could not reach Discord."


@app.route("/api/owner/tos/info")
@owner_only
def api_owner_tos_info():
    return jsonify({"success": True, "version": get_tos_version(fresh=True), "channel_id": get_tos_notice_channel()})


def _tos_when(ts) -> str:
    try:
        return datetime.fromtimestamp(float(ts), timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return ""


@app.route("/api/owner/tos/record")
@owner_only
def api_owner_tos_record():
    """Owner panel: the saved versions with how many people agreed, or one person's agreements (?user_id=...)."""
    uid = str(request.args.get("user_id", "")).strip()
    if uid:
        if not _re.fullmatch(r"\d{15,22}", uid):
            return jsonify({"success": False, "error": "A Discord user ID is a number with 15 to 22 digits."}), 400
        if db_tos_accept is not None:
            try:
                rows = list(db_tos_accept.find({"user_id": uid}).sort("version", -1).limit(30))
            except Exception as e:
                print(f"[ToS Record Read Error] {e}")
                return jsonify({"success": False, "error": "Could not read the record. Please try again."}), 500
        else:
            rows = sorted((a for a in _TOS_LOCAL_RECORDS["accepts"] if a["user_id"] == uid), key=lambda a: -a["version"])
        current = get_tos_version(fresh=True)
        out = []
        for r in rows:
            v = int(r.get("version", 0))
            snap = (db_settings.find_one({"_id": f"tosver:{v}"}, {"hash": 1}) if db_settings is not None else _TOS_LOCAL_RECORDS["versions"].get(v)) or {}
            out.append({"version": v, "at": _tos_when(r.get("at")), "username": r.get("username", ""), "hash": r.get("hash", ""),
                        "text_changed_since": bool(snap.get("hash")) and snap.get("hash") != r.get("hash")})
        return jsonify({"success": True, "user_id": uid, "current": current, "agreements": out,
                        "agreed_current": any(a["version"] == current for a in out)})
    versions = []
    try:
        if db_settings is not None:
            docs = list(db_settings.find({"_id": {"$regex": r"^tosver:"}}, {"text": 0}).sort("version", -1).limit(50))
        else:
            docs = sorted(_TOS_LOCAL_RECORDS["versions"].values(), key=lambda d: -d["version"])
        for d in docs:
            v = int(d.get("version", 0))
            if db_tos_accept is not None:
                n = db_tos_accept.count_documents({"version": v})
            else:
                n = sum(1 for a in _TOS_LOCAL_RECORDS["accepts"] if a["version"] == v)
            versions.append({"version": v, "published": _tos_when(d.get("at")), "edited": _tos_when(d.get("edited_at")), "hash": d.get("hash", ""),
                             "how": d.get("captured", ""), "accepted": n, "anonymous": int(d.get("anon", 0))})
    except Exception as e:
        print(f"[ToS Versions Read Error] {e}")
        return jsonify({"success": False, "error": "Could not read the record. Please try again."}), 500
    return jsonify({"success": True, "current": get_tos_version(fresh=True), "versions": versions})


@app.route("/api/owner/tos/version/<int:v>")
@owner_only
def api_owner_tos_version(v):
    """The saved text of one version, as it was when people agreed to it."""
    doc = (db_settings.find_one({"_id": f"tosver:{v}"}) if db_settings is not None else _TOS_LOCAL_RECORDS["versions"].get(v)) or {}
    if not doc.get("text"):
        return jsonify({"success": False, "error": "No text was saved for that version."}), 404
    return jsonify({"success": True, "version": v, "text": doc["text"], "hash": doc.get("hash", ""), "saved": _tos_when(doc.get("edited_at"))})


@app.route("/api/owner/tos/channel", methods=["POST"])
@owner_only
def api_owner_tos_channel():
    cid = str((request.get_json(silent=True) or {}).get("channel_id", "")).strip()
    if cid and not _re.fullmatch(r"\d{17,20}", cid):
        return jsonify({"success": False, "error": "A channel ID is a number with 17 to 20 digits. Leave it empty to stop posting notices."}), 400
    _TOS_NOTICE_LOCAL["channel_id"] = cid
    if db_settings is not None:
        try:
            db_settings.update_one({"_id": "tos_notice"}, {"$set": {"channel_id": cid}}, upsert=True)
        except Exception as e:
            print(f"[ToS Channel Save Error] {e}")
            return jsonify({"success": False, "error": "Could not save. Please try again."}), 500
    return jsonify({"success": True, "channel_id": cid})


@app.route("/api/owner/tos", methods=["POST"])
@owner_only
def api_owner_tos_save():
    """Save the text quietly, or publish it as a new version (everyone agrees again and a notice is posted)."""
    data = request.get_json(silent=True) or {}
    reset = bool(data.get("reset"))
    publish = bool(data.get("publish")) and not reset
    text = "" if reset else data.get("text")
    if not reset:
        if not isinstance(text, str) or not text.strip():
            return jsonify({"success": False, "error": "The Terms of Service can't be empty."}), 400
        text = text.replace("\r\n", "\n").strip()
        if len(text) > TOS_MAX_CHARS:
            return jsonify({"success": False, "error": f"Too long. The limit is {TOS_MAX_CHARS} characters; this is {len(text)}."}), 400
    _TOS_LOCAL["text"] = None if reset else text
    version = get_tos_version(fresh=True)
    if db_settings is not None:
        try:
            if reset:
                db_settings.update_one({"_id": "tos"}, {"$unset": {"text": ""}}, upsert=True)
            else:
                changes = {"text": text, "at": datetime.now(timezone.utc).timestamp()}
                if publish:
                    doc = db_settings.find_one_and_update({"_id": "tos"}, {"$set": changes, "$inc": {"version": 1}}, upsert=True, return_document=True)
                    version = int(doc.get("version", 1))
                else:
                    db_settings.update_one({"_id": "tos"}, {"$set": changes}, upsert=True)
        except Exception as e:
            print(f"[ToS Save Error] {e}")
            return jsonify({"success": False, "error": "Could not save. Please try again."}), 500
    elif publish:
        _TOS_LOCAL_VERSION["v"] += 1
        version = _TOS_LOCAL_VERSION["v"]
    _TOSV["at"] = 0.0
    if not reset and version >= 1:
        tos_snapshot(version, text, "publish" if publish else "edit")    # keeps the text of this version (a quiet edit refreshes it)
    out = {"success": True, "text": get_tos(), "default": reset, "version": version, "published": publish}
    if publish:
        out["announced"], out["note"] = announce_tos_update(version, request.url_root)
    return jsonify(out)


def _post_design_log(channel_id, embed_payload, attachment_data):
    """Sends the log message (embed + blueprint.json) the bot builds from. Returns (message_id, error_text)."""
    if not DISCORD_BOT_TOKEN:
        return "", "The bot token is not configured on the server."
    try:
        url = f"https://discord.com/api/v10/channels/{channel_id}/messages"
        headers = {"Authorization": f"Bot {DISCORD_BOT_TOKEN}"}
        files = {
            "payload_json": (None, json.dumps({"embeds": [embed_payload]}), "application/json"),
            "files[0]": ("blueprint.json", json.dumps(attachment_data, indent=2).encode("utf-8"), "application/json")
        }
        res = requests.post(url, headers=headers, files=files, timeout=20)
        if res.status_code in (200, 201):
            try:
                return str(res.json().get("id", "")), ""
            except Exception:
                return "", ""
        print(f"[Discord API Log Drop] Status {res.status_code}: {res.text}")
        return "", f"Discord rejected the submission (HTTP {res.status_code})."
    except Exception as e:
        print(f"[Discord Log Exception] {e}")
        return "", "Could not reach Discord."


@app.route("/api/submit-design", methods=["POST"])
def submit_design_endpoint():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "error": "Unauthorized. Please log in with Discord."}), 401

    payload = request.get_json() or {}
    user_id = user.get("id", "0")
    is_premium = is_user_premium(user_id)

    target_channel_id = PREMIUM_DESIGN_CHANNEL_ID if is_premium else NON_PREMIUM_DESIGN_CHANNEL_ID

    target_server_id = payload.get("target_server_id", "Not Provided")
    if not _re.fullmatch(r"\d{17,20}", str(target_server_id).strip()):
        return jsonify({"success": False, "error": "Enter your Server ID (a number with 17 to 20 digits) before submitting."}), 400
    target_server_id = str(target_server_id).strip()
    if target_server_id in get_blacklist()["guilds"]:
        return jsonify({"success": False, "error": "This server is blocked from using Template Engine."}), 403
    ok, took = cooldown_take(user_id)
    if not ok:
        cfg = get_submit_cooldown(is_premium)
        return jsonify({
            "success": False, "retry_after": took,
            "error": f"You can submit {cfg['max']} design{'s' if cfg['max'] != 1 else ''} every {cfg['minutes']} minute{'s' if cfg['minutes'] != 1 else ''}. Try again in {_fmt_wait(took)}."
        }), 429
    prompt_text = payload.get("prompt", "No prompt description provided.")
    server_name = payload.get("server_name", "Custom Server")

    categories_count = payload.get("categories_count", 0)
    channels_count = payload.get("channels_count", 0)
    roles_count = payload.get("roles_count", 0)
    layout = payload.get("layout", {})
    # Only TE Premium can pick "add to my server". Everyone else always rebuilds.
    build_mode = "add" if (is_premium and payload.get("build_mode") == "add") else "rebuild"

    account_age = ai_brain.calculate_account_age(user_id)

    embed_title = "Premium Auto-Build Submitted" if is_premium else "Standard Design Submitted"
    embed_color = 0xC9962B if is_premium else 0xE0661A

    # Normal embed on purpose: the bot reads this message to start the build and send the DM.
    # The separator is a solid line (strikethrough over blank characters), so it has no gaps.
    embed_payload = {
        "title": embed_title,
        "description": ai_brain.log_description([
            ("User", f"<@{user_id}>"),
            ("User ID", user_id),
            ("Account Age", account_age),
            ("Target Server ID", target_server_id),
            ("Categories", categories_count),
            ("Channels", channels_count),
            ("Roles", roles_count),
            ("Build Mode", "Add to existing server" if build_mode == "add" else "Rebuild from scratch"),
            ("Prompt", prompt_text[:900] if len(str(prompt_text)) > 80 else prompt_text),
        ]),
        "color": embed_color,
        "footer": {"text": brand.apply("Template Engine Infrastructure Log")},
        "timestamp": ai_brain.datetime.now(ai_brain.timezone.utc).isoformat()
    }

    attachment_data = {
        "submitting_user_id": user_id,
        "target_server_id": target_server_id,
        "server_name": server_name,
        "prompt": prompt_text,
        "is_premium": is_premium,
        "build_mode": build_mode,
        "layout": layout
    }

    build_id, delivery_error = _post_design_log(target_channel_id, embed_payload, attachment_data)
    delivered = bool(build_id) or not delivery_error

    if not delivered:
        cooldown_refund(user_id, took)  # a failed delivery doesn't use up one of their submissions
        return jsonify({
            "success": False,
            "error": f"Your design was not sent. {delivery_error} Please try again later."
        }), 502

    if isinstance(layout, dict):
        save_design(user_id, "submitted", server_name, layout, {"build_mode": build_mode, "target_server_id": str(target_server_id)})
    return jsonify({
        "success": True,
        "is_premium": is_premium,
        "build_id": build_id,
        "message": "Design submitted successfully!"
    }), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=os.environ.get("FLASK_DEBUG") == "1")

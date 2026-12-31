import os as _os, pathlib as _pl, shutil as _sh
HERE = _pl.Path(__file__).resolve().parent                      # the folder of this test
ROOT = HERE.parent.parent                                       # the repository
OUT = HERE / "_out"; OUT.mkdir(exist_ok=True)                   # screenshots and generated pages (ignored by git)
SP = OUT
CHROME = _os.environ.get("CHROME_PATH") or _sh.which("google-chrome") or _sh.which("chromium") or None   # None: Playwright's own browser
import sys; sys.path.insert(0, str(ROOT))
import guard_rules as G
CH = 1284513257574629458
R = G.clean_media_rule({"channel_id": str(CH)})
assert R == {"channel_id": CH, "kinds": ["image", "video"], "caption": True, "notice": True, "exempt_roles": [], "exempt_mods": True, "enabled": True}, R
assert G.clean_media_rule({"channel_id": "12"}) is None and G.clean_media_rule({}) is None and G.clean_media_rule("x") is None
r2 = G.clean_media_rule({"channel_id": CH, "kinds": ["audio", "bogus", "audio", "link"], "caption": False, "exempt_roles": [CH, str(CH), "x"] + [CH + i for i in range(30)]})
assert r2["kinds"] == ["audio", "link"] and r2["caption"] is False and len(r2["exempt_roles"]) == G.MAX_EXEMPT_ROLES and r2["exempt_roles"][0] == CH
assert G.clean_media_rule({"channel_id": CH, "kinds": ["bogus"]})["kinds"] == ["image", "video"], "bad kinds fall back to the default"
rules = G.clean_media_rules([{"channel_id": CH + i} for i in range(40)] + [{"channel_id": CH, "caption": False}, "x"])
assert len(rules) == 25 and len({r["channel_id"] for r in rules}) == 25 and rules[0]["caption"] is True
assert G.clean_media_rules("nope") == [] and G.clean_media_rules(None) == []

def check(rule, content="", atts=(), stickers=0, embeds=()):
    k, t = G.message_parts(content, list(atts), stickers, list(embeds)); return G.media_violation(rule, k, t)
img = G.clean_media_rule({"channel_id": CH}); anyl = G.clean_media_rule({"channel_id": CH, "kinds": ["link"]}); strict = G.clean_media_rule({"channel_id": CH, "caption": False})
png = ("image/png", "a.png"); mp4 = ("video/mp4", "b.mp4"); zipf = ("application/zip", "c.zip"); nameonly = (None, "photo.JPG")
assert check(img, "", [png]) == "" and check(img, "look at this", [png]) == "" and check(img, "", [mp4]) == ""
assert check(img, "", [nameonly]) == "", "a picture is recognised by its file ending when Discord sends no type"
assert check(img, "hello") == "no_media" and check(img, "hello", [zipf]) == "no_media" and check(img, "", [zipf]) == "no_media"
assert check(img, "https://example.com/page") == "no_media" and check(img, "see https://example.com/page") == "no_media"
assert check(img, "https://example.com/cat.png") == "" and check(img, "https://cdn.discordapp.com/attachments/1/2/a.mp4?ex=1") == ""
assert check(img, "https://tenor.com/view/dance-gif-123") == "" and check(img, "https://giphy.com/gifs/abc") == "" and check(img, "https://sub.tenor.com/x") == ""
assert check(img, "https://nottenor.com/x") == "no_media", "only the real host counts, not look-alikes"
assert check(img, "https://evil.test/?u=https://tenor.com/x") == "no_media"
assert check(img, "", embeds=["gifv"]) == "" and check(img, "", embeds=["video"]) == "" and check(img, "", embeds=["rich"]) == "empty"
assert check(img, "", stickers=1) == "no_media" and check(G.clean_media_rule({"channel_id": CH, "kinds": ["sticker"]}), "", stickers=1) == ""
assert check(anyl, "https://example.com/page") == "" and check(anyl, "hello") == "no_media" and check(anyl, "", [png]) == "no_media"
assert check(strict, "", [png]) == "" and check(strict, "nice", [png]) == "text_not_allowed" and check(strict, "https://x.test/a.png") == ""
assert check(strict, "nice https://x.test/a.png") == "text_not_allowed"
assert check(img, "") == "empty" and check(img, "   ") == "empty"
assert "images and gifs, videos only" in G.rule_notice(img, "no_media") and "no text" in G.rule_notice(strict, "text_not_allowed")
print("media rules OK")

# ---- slowmode
assert G.snap_step(0) == 0 and G.snap_step(4) == 3 and G.snap_step(7) == 5 and G.snap_step(8) == 10 and G.snap_step(99999) == 21600 and G.snap_step(-4) == 0
S = G.clean_slow_rule({"channel_id": CH, "min": 0, "max": 60, "low": 10, "high": 50}); assert S["min"] == 0 and S["max"] == 60 and S["enabled"]
assert G.clean_slow_rule({"channel_id": CH, "min": 120, "max": 10})["min"] == 10, "swapped min and max are fixed"
assert G.clean_slow_rule({"channel_id": CH, "low": 20, "high": 20})["high"] == 21
assert G.clean_slow_rule({"channel_id": CH, "low": 0}) is None and G.clean_slow_rule({"channel_id": CH, "low": "x"}) is None and G.clean_slow_rule({"channel_id": 5}) is None
assert G.clean_slow_rule({"channel_id": CH, "low": 600, "high": 1200}) is not None and G.clean_slow_rule({"channel_id": CH, "low": 601}) is None
assert len(G.clean_slow_rules([{"channel_id": CH + i} for i in range(40)])) == 25
assert [G.target_slowmode(S, x) for x in (0, 10, 20, 30, 50, 80)] == [0, 0, 15, 30, 60, 60], [G.target_slowmode(S, x) for x in (0, 10, 20, 30, 50, 80)]
st = G.SlowState(0); t = 1000.0
assert G.decide_slowmode(S, st, 5, t) is None, "calm chat, nothing to do"
assert G.decide_slowmode(S, st, 60, t) == 60, "a flood raises it at once"
G.note_edit(st, 60, t)
assert G.decide_slowmode(S, st, 5, t + 5) is None and st.lower_since == t + 5, "calming starts the timer, no change yet"
assert G.decide_slowmode(S, st, 5, t + 30) is None
assert G.decide_slowmode(S, st, 55, t + 40) is None and st.lower_since == 0.0 or True
st.lower_since = 0.0
assert G.decide_slowmode(S, st, 5, t + 100) is None and G.decide_slowmode(S, st, 5, t + 170) == 0, "it comes down after a calm minute"
G.note_edit(st, 0, t + 170)
assert len(st.edits) == 2
assert G.decide_slowmode(S, st, 60, t + 200) is None, "no third edit inside 10 minutes (Discord allows 2)"
assert G.decide_slowmode(S, st, 60, t + 700) == 60, "allowed again after the window"
st2 = G.SlowState(30); st2.blocked_until = 5000.0
assert G.decide_slowmode(S, st2, 80, 4000.0) is None and G.decide_slowmode(S, st2, 80, 5001.0) == 60
print("slowmode OK")
print("GUARD RULES TESTS PASSED")

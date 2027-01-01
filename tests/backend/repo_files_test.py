import os, sys, re, json, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); os.chdir(ROOT)

code = [p for p in ROOT.rglob("*.py") if "tests" not in p.relative_to(ROOT).parts and "node_modules" not in p.parts and "__pycache__" not in p.parts]
text = {p: p.read_text(encoding="utf-8") for p in code}

# ---- no secret is written into the code
old = "template_engine_secret_key_1337"
assert not [p.name for p, t in text.items() if old in t], "the old hardcoded secret is back"
for p, t in text.items():
    for m in re.finditer(r"""(?:environ\.get|getenv)\(\s*["'](?:SESSION_SECRET|WAKE_SECRET|DISCORD_CLIENT_SECRET|DISCORD_BOT_TOKEN|BOT_TOKEN|GEMINI_API_KEY|MONGO_URI)["']\s*,\s*(["'])(.+?)\1""", t):
        raise AssertionError(f"{p.name}: a secret has a built-in fallback value: {m.group(0)[:80]}")
print("secrets ok")

# ---- package.json matches what server.js needs
pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
needed = set(re.findall(r"require\('([^'./][^']*)'\)", (ROOT / "server.js").read_text(encoding="utf-8")))
assert needed and needed <= set(pkg["dependencies"]), (needed, pkg["dependencies"])
assert pkg["scripts"]["start"] == "node server.js" and pkg["main"] == "server.js"
print("package.json ok", sorted(needed))

# ---- the README names every setting the code reads
readme = (ROOT / "README.md").read_text(encoding="utf-8")
names = set()
for t in text.values():
    names |= set(re.findall(r"""(?:environ\.get|getenv)\(\s*["']([A-Z][A-Z0-9_]+)["']""", t))
    names |= set(re.findall(r"""_env_float\(\s*["']([A-Z][A-Z0-9_]+)["']""", t))
internal = {"FLASK_DEBUG", "RENDER_GIT_COMMIT", "CHROME_PATH", "GEIST_DIR", "ORIG", "SP", "ROBLOSECURITY"}      # development switches and aliases
missing = sorted(n for n in names - internal if n not in readme)
assert not missing, f"the README does not mention: {missing}"
print("README mentions all", len(names - internal), "settings")
print("REPO FILES TESTS PASSED")

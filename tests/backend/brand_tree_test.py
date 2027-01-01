import os, sys, io, pathlib, contextlib, asyncio
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
import discord
from discord import app_commands
import brand

NEW = {"name": "𝘁𝗼𝗯𝗶", "short": "TE", "tagline": "Discord Architecture"}

async def main():
    client = discord.Client(intents=discord.Intents.none())
    tree = app_commands.CommandTree(client)

    @tree.command(name="points", description="Check your Template Engine points")
    @app_commands.describe(user="Optional user of Template Engine")
    async def points(interaction, user: discord.User = None): pass

    @tree.command(name="kind", description="Pick one")
    @app_commands.describe(kind="Which Template Engine thing")
    @app_commands.choices(kind=[app_commands.Choice(name="Template Engine premium", value="p"), app_commands.Choice(name="Plain", value="n")])
    async def kind(interaction, kind: app_commands.Choice[str]): pass

    long_text = "Template Engine " * 6                                   # 96 characters: longer than 100 once the brand is a bit longer
    @tree.command(name="long", description=long_text.strip()[:100])
    async def long_cmd(interaction): pass

    grp = app_commands.Group(name="set", description="Owner tools of Template Engine")
    @grp.command(name="code", description="Make a Template Engine code")
    @app_commands.describe(text="The code text")
    async def code(interaction, text: str): pass
    tree.add_command(grp)

    def snapshot():
        out = {}
        for c in tree.walk_commands():
            out[c.qualified_name] = c.description
            for pname, p in (getattr(c, "_params", None) or {}).items():
                out[f"{c.qualified_name}:{pname}"] = p.description
                for i, ch in enumerate(p.choices or []):
                    out[f"{c.qualified_name}:{pname}:choice{i}"] = ch.name
        return out
    text_of = lambda v: v.message if hasattr(v, "message") else v

    # the parameter texts really are locale_str in this discord.py (this is what used to break)
    before = snapshot()
    assert type(before["points:user"]).__name__ == "locale_str", type(before["points:user"])

    brand.configure(None, auto=False); brand.save(NEW)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        brand.rebrand_tree(tree)
    assert "[Brand Tree Error]" not in buf.getvalue(), buf.getvalue()
    after = snapshot()
    assert text_of(after["points"]) == "Check your 𝘁𝗼𝗯𝗶 points"
    assert text_of(after["points:user"]) == "Optional user of 𝘁𝗼𝗯𝗶"
    assert type(after["points:user"]).__name__ == "locale_str"               # the kind of text is kept
    assert text_of(after["kind:kind"]) == "Which 𝘁𝗼𝗯𝗶 thing" and text_of(after["kind:kind:choice0"]) == "𝘁𝗼𝗯𝗶 premium" and text_of(after["kind:kind:choice1"]) == "Plain"
    assert text_of(after["set"]) == "Owner tools of 𝘁𝗼𝗯𝗶" and text_of(after["set code"]) == "Make a 𝘁𝗼𝗯𝗶 code"
    assert all(len(text_of(v)) <= 100 for v in after.values())
    assert text_of(after["long"]) != long_text[:100] and len(text_of(after["long"])) <= 100
    print("rebrand ok")

    # running it again changes nothing, and the original words come back when the brand goes back
    with contextlib.redirect_stdout(io.StringIO()): brand.rebrand_tree(tree)
    assert {k: text_of(v) for k, v in snapshot().items()} == {k: text_of(v) for k, v in after.items()}
    brand.reset()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf): brand.rebrand_tree(tree)
    assert "[Brand Tree Error]" not in buf.getvalue()
    assert {k: text_of(v) for k, v in snapshot().items()} == {k: text_of(v) for k, v in before.items()}
    print("again and back ok")

    # the synced payload still builds with the rebranded texts
    brand.save(NEW)
    with contextlib.redirect_stdout(io.StringIO()): brand.rebrand_tree(tree)
    payload = {c.name: c.to_dict(tree) for c in tree.get_commands()}
    assert payload["points"]["description"] == "Check your 𝘁𝗼𝗯𝗶 points"
    assert payload["points"]["options"][0]["description"] == "Optional user of 𝘁𝗼𝗯𝗶"
    assert payload["kind"]["options"][0]["choices"][0]["name"] == "𝘁𝗼𝗯𝗶 premium"
    brand.reset()
    print("payload ok")
asyncio.run(main())
print("BRAND TREE TESTS PASSED")

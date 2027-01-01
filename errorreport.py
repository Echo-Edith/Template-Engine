"""One place that turns a crash into a short, safe message for the person and a full line in the log for the owner.

Before this, a slash command or a button that failed showed one of three things: the raw error text (which can contain a
database address), nothing ("The application did not respond"), or a message written differently in every command.

Now every unexpected failure shows the same card: what is known, what to do, and a short reference. The same reference
is printed in the log together with the real error, so the owner can find it. Known causes (a missing permission, a
message that no longer exists, a busy database) get their own plain sentence instead of a reference.

install(bot) connects it to every slash command, every button and every pop-up form of the bot."""
import asyncio
import secrets
import traceback
from typing import Optional, Tuple

import discord
from discord import app_commands

try:                                                   # the database library is optional for the tests of this module
    from pymongo.errors import PyMongoError
except Exception:                                      # pragma: no cover
    class PyMongoError(Exception):
        pass

COLOR = 0xF43F5E


def new_ref() -> str:
    return secrets.token_hex(3)


def _unwrap(error: BaseException) -> BaseException:
    """The real cause behind discord.py's CommandInvokeError wrapper."""
    for _ in range(4):
        inner = getattr(error, "original", None) if isinstance(error, app_commands.CommandInvokeError) else None
        if inner is None:
            break
        error = inner
    return error


def describe(error: BaseException) -> Tuple[Optional[str], Optional[str], bool]:
    """(title, text, unexpected). A title of None means: the check that failed already answered, say nothing.
    The raw message of an unexpected error is never returned, because it may contain private details."""
    error = _unwrap(error)
    if isinstance(error, app_commands.CommandOnCooldown):
        return "Slow down", f"Try again in {error.retry_after:.0f} seconds.", False
    if isinstance(error, app_commands.MissingPermissions):
        need = ", ".join(p.replace("_", " ") for p in error.missing_permissions) or "the right"
        return "Missing permission", f"You need the {need} permission to use this.", False
    if isinstance(error, app_commands.BotMissingPermissions):
        need = ", ".join(p.replace("_", " ") for p in error.missing_permissions) or "the right"
        return "I am missing a permission", f"Give me the {need} permission and try again.", False
    if isinstance(error, (app_commands.NoPrivateMessage, app_commands.MissingRole, app_commands.MissingAnyRole)):
        return "Not available here", "You cannot use this here.", False
    if isinstance(error, app_commands.CheckFailure):
        return None, None, False
    if isinstance(error, discord.Forbidden):
        return "I cannot do that here", "I am missing a permission. Check my role and the permissions of this channel.", False
    if isinstance(error, discord.NotFound):
        return "Not found", "That message, channel or member no longer exists.", False
    if isinstance(error, discord.HTTPException):
        if getattr(error, "status", 0) == 429:
            return "Discord is busy", "Discord asked the bot to wait. Try again in a moment.", False
        code = getattr(error, "code", None) or getattr(error, "status", None)
        text = f"Discord answered with error {code}. Try again in a moment." if code else "Discord could not complete that. Try again in a moment."
        return "Discord could not do that", text, False
    if isinstance(error, (asyncio.TimeoutError, TimeoutError)):
        return "That took too long", "Try again in a moment.", False
    if isinstance(error, PyMongoError):
        return "The database is busy", "Try again in a moment.", False
    return "Something went wrong", "Something went wrong on our side. Try again. If it keeps happening, tell the owner this reference:", True


def card(title: str, text: str, ref: Optional[str] = None) -> discord.Embed:
    body = f"{text} `{ref}`" if ref else text
    return discord.Embed(title=title, description=body, color=COLOR)


async def reply(interaction: discord.Interaction, embed: discord.Embed) -> bool:
    """Shows the card to the person who pressed the button or ran the command. Never raises: the interaction may already be gone."""
    try:
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)
        return True
    except Exception:
        return False


def _where(interaction: Optional[discord.Interaction]) -> str:
    if interaction is None:
        return "unknown"
    cmd = getattr(interaction, "command", None)
    name = getattr(cmd, "qualified_name", None)
    if name:
        return f"/{name}"
    data = getattr(interaction, "data", None) or {}
    return str(data.get("custom_id") or data.get("name") or "button")[:60]


async def report(interaction: Optional[discord.Interaction], error: BaseException, kind: str = "Command") -> Optional[str]:
    """Logs the error with a reference and tells the person. Returns the reference of an unexpected error, otherwise None."""
    title, text, unexpected = describe(error)
    cause = _unwrap(error)
    ref = new_ref() if unexpected else None
    if unexpected:
        user = getattr(getattr(interaction, "user", None), "id", "?")
        tb = "".join(traceback.format_exception_only(type(cause), cause)).strip()
        print(f"[{kind} Error] ref={ref} where={_where(interaction)} user={user} {type(cause).__name__}: {tb[:300]}")
        frames = traceback.extract_tb(cause.__traceback__)[-3:] if cause.__traceback__ else []
        for fr in frames:
            print(f"[{kind} Error] ref={ref}   at {fr.filename.split('/')[-1]}:{fr.lineno} in {fr.name}")
    if interaction is None:
        return ref
    if title is None:
        # a check said no. If it did not answer by itself, the person must still get an answer
        if not interaction.response.is_done():
            await reply(interaction, card("Not allowed", "You cannot use this."))
        return None
    await reply(interaction, card(title, text, ref))
    return ref


def install(bot) -> None:
    """Every slash command, button and pop-up form of the bot answers failures the same way."""
    async def tree_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
        await report(interaction, error, "Command")

    async def view_error(self, interaction: discord.Interaction, error: Exception, item):
        await report(interaction, error, "Button")

    async def modal_error(self, interaction: discord.Interaction, error: Exception):
        await report(interaction, error, "Form")

    bot.tree.on_error = tree_error
    discord.ui.View.on_error = view_error            # a view or form that has its own on_error keeps it
    discord.ui.Modal.on_error = modal_error

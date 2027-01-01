"""Restarts a background task (discord.ext.tasks) that crashed.

A task of discord.py stops for good when it meets an error nobody expected, for example a database that is briefly
unreachable. Without help it stays stopped until the whole bot restarts, and the Bot health tab only shows "A background
task has stopped". The watchdog looks at every task once a minute and starts a crashed one again.

A task that was stopped on purpose is left alone. A task that keeps crashing is restarted at most MAX_RESTARTS times in
WINDOW seconds, then it is left stopped and reported, so one broken task cannot restart itself forever and flood the log."""
import time
from typing import Callable, Dict, List

MAX_RESTARTS = 5
WINDOW = 3600


class Watchdog:
    def __init__(self, clock: Callable[[], float] = time.time):
        self._clock = clock
        self.history: Dict[str, List[float]] = {}
        self.gave_up = set()

    def check(self, loops: dict) -> List[str]:
        """Looks at {name: loop}. Returns one sentence for each thing that happened (restarted, gave up)."""
        notes = []
        now = self._clock()
        for name, loop in loops.items():
            try:
                if loop.is_running() or not loop.failed():
                    continue                                   # fine, or stopped on purpose
                times = [t for t in self.history.get(name, []) if now - t < WINDOW]
                if len(times) >= MAX_RESTARTS:
                    if name not in self.gave_up:
                        self.gave_up.add(name)
                        notes.append(f"{name} crashed {MAX_RESTARTS} times in an hour and stays stopped. Restart the bot after fixing the cause.")
                    continue
                cause = ""
                try:
                    task = loop.get_task()
                    err = task.exception() if task is not None and task.done() and not task.cancelled() else None
                    cause = f" after {type(err).__name__}: {str(err)[:120]}" if err else ""
                except Exception:
                    pass
                loop.start()
                times.append(now)
                self.history[name] = times
                self.gave_up.discard(name)
                notes.append(f"{name} had stopped{cause}. Started it again ({len(times)} of {MAX_RESTARTS} this hour).")
            except Exception as e:                             # looking at one task must never stop the watchdog
                notes.append(f"Could not check {name}: {e!r}")
        return notes


def loops_of(bot) -> dict:
    """Every background task of every loaded cog, by name."""
    from discord.ext import tasks
    found = {}
    for cog in list(bot.cogs.values()):
        for attr, member in vars(type(cog)).items():
            if isinstance(member, tasks.Loop):
                loop = getattr(cog, attr, None)
                if loop is not None:
                    found[attr] = loop
    return found

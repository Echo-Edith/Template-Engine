"""Measures the bot's real outgoing traffic and keeps a monthly total, so it can slow down before Render's free limit.

Render's free plan allows 5 GB of outgoing traffic a month. The bot reads the operating system's own counter for bytes sent
(`/proc/net/dev`), which counts everything: the database, Discord, the website and the health checks. The total for the
month is saved in the database every few minutes, so a restart does not lose it.

Levels (a share of the limit):
    0 normal    under 70%
    1 warning   70% or more: the owner is told, nothing slows down
    2 saver     85% or more: background polling runs several times slower
    3 critical  95% or more: background polling runs much slower, optional reading is skipped

Commands, buttons and the security features (raid protection, media-only, smart slowmode) are never slowed down.
This module needs no Discord and no database: both are handed in, which keeps it easy to test."""
import os
import threading
import time
from typing import Callable, Optional

DOC_ID = "bandwidth_meter"


def _env_float(name: str, default: float, low: float, high: float) -> float:
    try:
        value = float(os.environ.get(name, "") or default)
    except ValueError:
        value = default
    return max(low, min(high, value))


LIMIT_GB = _env_float("BANDWIDTH_LIMIT_GB", 5.0, 0.1, 1000.0)        # Render's free monthly allowance
SAFETY = _env_float("BANDWIDTH_SAFETY", 1.10, 1.0, 2.0)              # counts a little more than measured, because Render's own number may differ
THRESHOLDS = ((0.95, 3), (0.85, 2), (0.70, 1))                       # share of the limit -> level
FACTORS = {0: 1.0, 1: 1.0, 2: 4.0, 3: 12.0}                           # how many times slower background polling runs
NAMES = {0: "normal", 1: "warning", 2: "saver", 3: "critical"}
SAVE_EVERY = 300                                                     # seconds between two saves to the database


def month_key(ts: Optional[float] = None) -> str:
    return time.strftime("%Y-%m", time.gmtime(time.time() if ts is None else ts))


def read_tx_bytes(path: str = "/proc/net/dev") -> Optional[int]:
    """Bytes sent so far by this machine over every network interface except the local loopback. None if it cannot be read."""
    try:
        total, seen = 0, False
        with open(path, "r", encoding="ascii", errors="replace") as fh:
            for line in fh.readlines()[2:]:
                name, _, rest = line.partition(":")
                fields = rest.split()
                if not rest or name.strip() == "lo" or len(fields) < 9:
                    continue
                total += int(fields[8])               # the ninth number of a line is the bytes sent
                seen = True
        return total if seen else None
    except (OSError, ValueError):
        return None


class Meter:
    def __init__(self, reader: Callable[[], Optional[int]] = read_tx_bytes, clock: Callable[[], float] = time.time):
        self._reader, self._clock = reader, clock
        self._lock = threading.RLock()
        self.month = month_key(clock())
        self.total = 0.0                       # bytes sent this month, as measured
        self.last_raw: Optional[int] = None    # the counter's value at the last look
        self.source = "unavailable"            # "counter" once the operating system's number can be read
        self.alerted = 0                       # the highest level the owner was already told about this month
        self.saved_at = 0.0
        self.loaded = False
        self.tick()                            # the first look: traffic from now on is counted

    # ----- measuring -----
    def tick(self) -> int:
        """Looks at the counter and adds what was sent since the last look. Returns the current level."""
        with self._lock:
            key = month_key(self._clock())
            if key != self.month:
                self.month, self.total, self.alerted, self.loaded = key, 0.0, 0, True      # a new month: the allowance starts again
            raw = self._reader()
            if raw is None:
                self.source = "unavailable"
            else:
                self.source = "counter"
                if self.last_raw is not None:
                    self.total += raw - self.last_raw if raw >= self.last_raw else raw    # a smaller number means the counter restarted
                self.last_raw = raw
            return self.level()

    def add_estimate(self, nbytes: float) -> None:
        """Used only while the counter cannot be read: adds what the bot knows it sent (for example to the database)."""
        with self._lock:
            if self.source != "counter" and nbytes > 0:
                self.total += nbytes

    # ----- reading -----
    def used_bytes(self) -> float:
        with self._lock:
            return self.total * SAFETY

    def fraction(self) -> float:
        return self.used_bytes() / (LIMIT_GB * 1024 ** 3)

    def level(self) -> int:
        f = self.fraction()
        for limit, lvl in THRESHOLDS:
            if f >= limit:
                return lvl
        return 0

    def factor(self) -> float:
        return FACTORS[self.level()]

    def status(self) -> dict:
        with self._lock:
            lvl = self.level()
            return {"month": self.month, "used_mb": round(self.used_bytes() / 1048576, 1), "limit_gb": LIMIT_GB, "pct": round(self.fraction() * 100, 1),
                    "level": lvl, "name": NAMES[lvl], "factor": FACTORS[lvl], "source": self.source}

    # ----- saving -----
    def dump(self) -> dict:
        with self._lock:
            return {"month": self.month, "total": round(self.total), "alerted": self.alerted, "at": int(self._clock())}

    def load(self, doc: Optional[dict]) -> None:
        """Takes up the saved total of this month. Never lowers the number that was already counted in this run."""
        with self._lock:
            if self.loaded or not isinstance(doc, dict) or doc.get("month") != self.month:
                self.loaded = True
                return
            try:
                self.total += max(0.0, float(doc.get("total") or 0))
                self.alerted = max(self.alerted, int(doc.get("alerted") or 0))
            except (TypeError, ValueError):
                pass
            self.loaded = True

    def seed(self, gigabytes: float) -> None:
        """Adds traffic that was used before the bot started counting (for example the first month)."""
        with self._lock:
            self.total += max(0.0, gigabytes) * 1024 ** 3 / SAFETY

    def due_for_save(self) -> bool:
        return self._clock() - self.saved_at >= SAVE_EVERY

    def mark_saved(self) -> None:
        self.saved_at = self._clock()

    def level_to_announce(self) -> int:
        """The new level to tell the owner about, or 0 if there is nothing new this month."""
        with self._lock:
            lvl = self.level()
            if lvl > self.alerted:
                self.alerted = lvl
                return lvl
            return 0


METER = Meter()
LOOPS = []      # [(loop, normal seconds, longest allowed seconds)] background loops that may run slower


def register(loop, seconds: float, maximum: Optional[float] = None) -> None:
    """A background loop (discord.ext.tasks) that may run slower when the traffic is high. Registering twice only keeps the newest."""
    LOOPS[:] = [x for x in LOOPS if x[0] is not loop]
    LOOPS.append((loop, float(seconds), maximum))


def apply_to_loops() -> int:
    """Sets every registered loop to its waiting time for the current level. Returns how many were changed."""
    changed = 0
    for loop, seconds, maximum in list(LOOPS):
        want = round(scaled(seconds, maximum), 1)
        try:
            if abs((loop.seconds or 0) - want) > 0.05:
                loop.change_interval(seconds=want)
                changed += 1
        except Exception as e:                  # a loop that was removed or is stopping must not break the rest
            print(f"[Bandwidth] Could not change a loop: {e!r}")
    return changed


def factor() -> float:
    return METER.factor()


def level() -> int:
    return METER.level()


def scaled(seconds: float, maximum: Optional[float] = None) -> float:
    """A waiting time made longer for the current level. `maximum` keeps it from becoming too long for things that must stay timely."""
    value = seconds * METER.factor()
    return min(value, maximum) if maximum else value


def skip_optional() -> bool:
    """True when optional reading (such as the start-up message log read) should be skipped."""
    return METER.level() >= 3

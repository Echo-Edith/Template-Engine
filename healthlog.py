"""Keeps the last few error lines the bot printed, so the Owner Panel's Bot health tab can show them.

It copies lines that look like errors from the normal log output into a small list in memory. Nothing is sent anywhere
from here: the bot adds the list to its once-a-minute status message only when the list changed."""
import re
import sys
import threading
import time
from collections import deque

ERRORS = deque(maxlen=15)           # newest last: {"at": unix time, "msg": text, "n": how many times in a row}
STATE = {"version": 0}              # goes up whenever the list changes
_LOCK = threading.Lock()
# lines such as "[Owner Jobs Loop] process_x failed: ...", "[Transcript Read Error] ...", or a Python traceback's last line
_LOOKS_LIKE_ERROR = re.compile(r"^\[[^\]]{0,60}(error|failed|exception|warning)[^\]]{0,60}\]|^\[[^\]]{1,60}\].*(error|failed|exception|traceback|timed out)|^(\w+\.)*\w*(Error|Exception):", re.IGNORECASE)
_SKIP = re.compile(r"\[Egress\]")


def record(line: str) -> None:
    line = (line or "").strip()
    if not line or _SKIP.search(line) or not _LOOKS_LIKE_ERROR.search(line):
        return
    msg = re.sub(r"\s+", " ", line)[:240]
    with _LOCK:
        if ERRORS and ERRORS[-1]["msg"] == msg:         # the same thing again: count it, do not fill the list
            ERRORS[-1]["n"] += 1
            ERRORS[-1]["at"] = int(time.time())
        else:
            ERRORS.append({"at": int(time.time()), "msg": msg, "n": 1})
        STATE["version"] += 1


def snapshot() -> list:
    with _LOCK:
        return [dict(e) for e in ERRORS]


class _Tee:
    """Passes everything through to the real output and also records error-looking lines."""

    def __init__(self, inner):
        self._inner = inner
        self._buf = ""

    def write(self, text):
        n = self._inner.write(text)
        try:
            self._buf += text if isinstance(text, str) else ""
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                record(line)
            if len(self._buf) > 4000:
                self._buf = ""
        except Exception:
            self._buf = ""
        return n

    def __getattr__(self, name):           # flush, isatty, fileno, encoding ... come from the real output
        return getattr(self._inner, name)


def install() -> None:
    if not isinstance(sys.stdout, _Tee):
        sys.stdout = _Tee(sys.stdout)

"""Runaway guards for the lab's cron dispatch.

The lab calls a model on a timer with nobody watching, so two failures have to
be made impossible rather than merely unlikely. Both have happened.

Overlapping dispatches. Cron fires every 15 minutes and does not wait for the
one before it. One hung call once held a dispatch for 45 minutes, and every
tick that landed on top of it asked the model about the same characters again.
``DispatcherLock`` lets one dispatcher run at a time; the next one stands aside.

A storm of calls. A dead key or a dead endpoint fails every cycle, and a week
in late November 2026 ran to about 3,000 failed calls a day — 346,971 of them
in all. ``calls_today`` counts every call the ledger recorded today, the failed
ones included, and the dispatcher stops once ``MAX_CALLS_PER_DAY`` is reached,
until the next day. The ten characters on their cadences make about 100 calls
a day.
"""

from __future__ import annotations

import csv
import fcntl
import os
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from characters import resolve_base_path

# Calls the lab may make in one day, failed ones included. About three times
# a full day on every cadence, so a normal day never notices it and a loop
# does. Override with TEMPORAL_LAB_MAX_CALLS_PER_DAY.
MAX_CALLS_PER_DAY = 300
CALLS_PER_DAY_VAR = "TEMPORAL_LAB_MAX_CALLS_PER_DAY"

# A status that makes no call at all.
NOT_A_CALL = "dry-run"


def lock_path() -> Path:
    """The dispatcher's lock file, beside the journals and the ledger."""
    return resolve_base_path() / "dispatcher.lock"


class DispatcherLock:
    """One dispatcher at a time, for exactly as long as its process lives.

    The lock is the operating system's, held through an open file descriptor:
    it is released when the dispatcher exits, however it exits — cleanly, on a
    signal, on a crash — so there is no stale lock file to judge and no clock
    to agree on. The file stays behind, naming the dispatcher that last held it.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self.acquired = False
        self._fd: int | None = None

    def __enter__(self) -> DispatcherLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Owner-only: the lock is this user's dispatcher's and nobody else's.
        self._fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            # Held by a dispatcher that is still running.
            self.acquired = False
        else:
            self.acquired = True
            os.ftruncate(self._fd, 0)
            os.write(self._fd, f"{os.getpid()} {datetime.now().isoformat(timespec='seconds')}\n".encode())
        return self

    def __exit__(self, *_exc_info: object) -> None:
        # Closing the descriptor releases the lock.
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
        self.acquired = False

    @property
    def holder(self) -> str:
        """The dispatcher that holds the lock, when it is somebody else."""
        try:
            return self.path.read_text().strip() or "unknown"
        except OSError:
            return "unknown"


def max_calls_per_day(environ: Mapping[str, str] | None = None) -> int:
    """The day's ceiling: ``TEMPORAL_LAB_MAX_CALLS_PER_DAY``, or the default.

    A value that is not a whole number of calls is an error, not a typo that
    quietly becomes the default.
    """
    source: Mapping[str, str] = os.environ if environ is None else environ
    raw = (source.get(CALLS_PER_DAY_VAR) or "").strip()
    if not raw:
        return MAX_CALLS_PER_DAY
    try:
        limit = int(raw)
    except ValueError:
        raise ValueError(f"{CALLS_PER_DAY_VAR} must be a whole number of calls, got {raw!r}") from None
    if limit < 0:
        raise ValueError(f"{CALLS_PER_DAY_VAR} must not be negative, got {limit}")
    return limit


def calls_today(ledger_path: Path, today: str | None = None) -> int:
    """Calls the ledger has recorded today, failed ones included.

    A dry-run row records that no call was made, and does not count.
    """
    target = today or datetime.now().strftime("%Y-%m-%d")
    if not ledger_path.exists():
        return 0
    count = 0
    with ledger_path.open(newline="") as f:
        for row in csv.DictReader(f):
            if (row.get("ts") or "").startswith(target) and row.get("status") != NOT_A_CALL:
                count += 1
    return count


def at_daily_cap(ledger_path: Path, environ: Mapping[str, str] | None = None, today: str | None = None) -> bool:
    """True once the day's calls have reached the cap."""
    return calls_today(ledger_path, today) >= max_calls_per_day(environ)

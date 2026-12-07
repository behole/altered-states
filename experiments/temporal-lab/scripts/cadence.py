"""Per-substance cadence — how often each character should fire a cycle.

Each substance fires at an interval that loosely matches the *narrative
spacing between trips* — not the real dose duration (which would mean
salvia firing every 10 minutes and producing too much noise to read).

Adjust freely. Cron should run frequently (every 15 min recommended) and
the dispatcher decides which characters are due — see DISPATCH_SLOT_MINUTES:
a character is due on a tick, not on a second.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

# Minutes between cycles per substance.
# Faster = more frequent voice. Slower = more weight per cycle.
CYCLE_MINUTES: dict[str, int] = {
    "5-meo-dmt": 60,  # 2-20 min real arc, but heavy — once an hour
    "dmt": 60,  # 10-20 min real arc — once an hour
    "salvia": 60,  # 5-15 min real arc, dysphoric — once an hour
    "ketamine": 120,  # 30-60 min IV — twice an hour ish, slowed to 2hr
    "psilocybin": 360,  # 4-6 hr arc — every 6 hr
    "mdma": 360,  # 3-5 hr arc — every 6 hr
    "ayahuasca": 720,  # 4-6 hr arc, ceremonial — twice a day
    "lsd": 720,  # 8-12 hr arc — twice a day
    "mescaline": 720,  # 10-14 hr arc — twice a day (was: 12hr)
    "ibogaine": 1440,  # 12-24 hr arc, demanding — once a day
}

# How many recent journal entries to feed back into the next cycle as memory.
# Larger = more continuity, more tokens. Smaller = cheaper, more drift.
JOURNAL_HISTORY_DEPTH = 3

# Default cadence for a substance that is not in the table.
DEFAULT_CYCLE_MINUTES = 360

# How often the dispatcher runs. Keep in step with its crontab line.
DISPATCH_SLOT_MINUTES = 15


def _slot(when: datetime) -> datetime:
    """The dispatcher tick a moment belongs to: its minutes floored to the slot."""
    return when.replace(minute=when.minute - when.minute % DISPATCH_SLOT_MINUTES, second=0, microsecond=0)


def cycle_minutes(substance: str) -> int:
    """Default: 6 hours if substance not in table."""
    return CYCLE_MINUTES.get(substance, DEFAULT_CYCLE_MINUTES)


def is_due(character: dict[str, Any], now: datetime | None = None) -> bool:
    """Has enough time passed since this character's last cycle?

    ``last_cycle`` is when the last cycle finished — some seconds after the
    tick that started it — and the tick one interval later lands moments
    before that interval is up. Judged to the second, every character
    therefore slipped one slot on every cycle: measured in the cost ledger,
    the hourly characters ran every 75 minutes. So a character is judged by
    the slot it last ran in, not by the second it finished: it is due on the
    first tick a whole interval after that slot.
    """
    now = now or datetime.now()
    last = character.get("last_cycle")
    if not last:
        return True  # never run — always due
    last_dt = datetime.fromisoformat(last)
    interval = timedelta(minutes=cycle_minutes(character["substance"]))
    return _slot(now) - _slot(last_dt) >= interval


def next_cycle_at(substance: str, from_time: datetime | None = None) -> str:
    """Compute next-cycle ISO timestamp from `from_time` (default now)."""
    base = from_time or datetime.now()
    return (base + timedelta(minutes=cycle_minutes(substance))).isoformat()


def due_characters(characters_dir: Path, now: datetime | None = None) -> list[dict[str, Any]]:
    """Return all characters whose next_cycle is due."""
    due: list[dict[str, Any]] = []
    for path in sorted(characters_dir.glob("*.json")):
        with open(path) as fh:
            character: dict[str, Any] = json.load(fh)
        if is_due(character, now):
            due.append(character)
    return due

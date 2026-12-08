#!/usr/bin/env python3
"""Run a cycle for every character whose cadence is due.

Cron target. Recommended schedule: every 15 minutes.
Per-substance cadence is in cadence.CYCLE_MINUTES — a fast character (e.g.
salvia at 60min) fires once per hour; a slow one (e.g. ibogaine at 1440min)
fires once per day. The dispatcher decides each run who's actually due.

Nothing here runs unchecked (dispatch.py): one dispatcher at a time, no more
calls in a day than the cap allows, and a run whose cycles keep failing is
cut short. A character left for the next run stays due and is not lost.
"""

import sys
from datetime import datetime
from typing import Any

import dispatch
from cadence import due_characters
from logger import daily_cost_summary, ledger_path
from temporal_init import TemporalLab

# Cycles that may fail in a row before the rest are left for the next run.
# One can be a bad draw; two in a row is a key, a balance or an endpoint —
# and the remaining characters would fail the same way.
MAX_CONSECUTIVE_FAILURES = 2

EXIT_OK = 0
EXIT_CYCLES_FAILED = 2
EXIT_CUT_SHORT = 3


def _stop_before(consecutive_failures: int) -> str | None:
    """Why the dispatcher should stop before the next character, or None to go ahead."""
    if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
        return f"{consecutive_failures} cycles failed in a row"
    if dispatch.at_daily_cap(ledger_path()):
        return f"the day's call cap ({dispatch.max_calls_per_day()}) is reached"
    return None


def run_due(lab: TemporalLab, due: list[dict[str, Any]]) -> int:
    """Run every due character in turn. Returns a process exit code."""
    failures = 0
    consecutive_failures = 0
    for index, char in enumerate(due):
        stopped = _stop_before(consecutive_failures)
        if stopped is not None:
            remaining = len(due) - index
            print(f"🛑  Stopping: {stopped}. The remaining {remaining} character(s) stay due for the next run.")
            break
        if lab.run_cycle(char["substance"]):
            consecutive_failures = 0
        else:
            failures += 1
            consecutive_failures += 1
        print("-" * 60)
    else:
        stopped = None

    summary = daily_cost_summary()
    print(f"📊 Today so far: {summary['calls']} calls  ${summary['cost_usd']:.4f}")
    made_today, allowed = dispatch.calls_today(ledger_path()), dispatch.max_calls_per_day()
    print(f"   Calls made today, failed ones included: {made_today} of {allowed}")
    if stopped is not None:
        return EXIT_CUT_SHORT
    print(f"🎭 Done. {len(due) - failures}/{len(due)} cycles succeeded.")
    return EXIT_OK if failures == 0 else EXIT_CYCLES_FAILED


def main() -> int:
    now = datetime.now()
    lab = TemporalLab()
    due = due_characters(lab.characters_path, now)

    if not due:
        print(f"⏸  Nothing due at {now.strftime('%Y-%m-%d %H:%M:%S')}")
        return EXIT_OK

    with dispatch.DispatcherLock(dispatch.lock_path()) as lock:
        if not lock.acquired:
            print(f"⏭  Another dispatcher (pid {lock.holder.split()[0]}) is still running; standing aside.")
            return EXIT_OK

        print(f"🔄 {len(due)} character(s) due at {now.strftime('%Y-%m-%d %H:%M:%S')}")
        print("=" * 60)
        return run_due(lab, due)


if __name__ == "__main__":
    sys.exit(main())

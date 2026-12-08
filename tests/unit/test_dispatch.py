"""The lab's runaway guards: one dispatcher at a time, a ceiling on calls per
day, and a run that stops when it keeps failing.

Every row written here goes to the isolated ``lab_root`` runtime.
"""

from __future__ import annotations

import csv
import importlib.util
import os
import stat
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from types import ModuleType

import dispatch
import pytest
from logger import LEDGER_FIELDS, CallRecord, ledger_path, log_call

from tests.conftest import SCRIPTS_DIR

TODAY = datetime.now().strftime("%Y-%m-%d")
YESTERDAY = "2026-01-01T09:00:00"
NOW = f"{TODAY}T09:00:00"

# A dispatcher in another process: takes the lock, says so, and holds it until
# the release file appears (or 30 s pass, so a failing test cannot hang).
OTHER_DISPATCHER = """
import sys, time
from pathlib import Path
import dispatch
with dispatch.DispatcherLock(Path(sys.argv[1])) as lock:
    print("held" if lock.acquired else "refused", flush=True)
    deadline = time.time() + 30
    while time.time() < deadline and not Path(sys.argv[2]).exists():
        time.sleep(0.05)
"""


def load_dispatcher() -> ModuleType:
    """``run-all-cycles.py`` has a hyphen in its name; load it by path."""
    name = "run_all_cycles"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, SCRIPTS_DIR / "run-all-cycles.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def write_ledger(rows: list[tuple[str, str]], path: Path) -> None:
    """rows of (ts, status)."""
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(LEDGER_FIELDS)
        for ts, status in rows:
            writer.writerow([ts, "lsd", "deepseek-v4.1-flash", "10", "5", "0.0", status, ""])


class TestDispatcherLock:
    def test_a_free_lock_is_taken_and_names_its_holder(self, lab_root: Path) -> None:
        path = dispatch.lock_path()
        with dispatch.DispatcherLock(path) as lock:
            assert lock.acquired is True
            assert lock.holder.split()[0] == str(os.getpid())
        assert path.exists()

    def test_the_lock_file_is_readable_by_its_owner_alone(self, lab_root: Path) -> None:
        # It names a process and nothing secret, but nobody else needs it.
        with dispatch.DispatcherLock(dispatch.lock_path()):
            pass
        assert stat.S_IMODE(dispatch.lock_path().stat().st_mode) == 0o600

    def test_a_second_dispatcher_on_a_held_lock_stands_aside(self, lab_root: Path) -> None:
        path = dispatch.lock_path()
        with dispatch.DispatcherLock(path) as first, dispatch.DispatcherLock(path) as second:
            assert second.acquired is False
            # It can say who is holding things up.
            assert second.holder == first.holder

    def test_the_lock_is_free_again_once_the_holder_has_exited(self, lab_root: Path) -> None:
        path = dispatch.lock_path()
        with dispatch.DispatcherLock(path) as first:
            assert first.acquired is True
        with dispatch.DispatcherLock(path) as second:
            assert second.acquired is True

    def test_a_crash_inside_the_dispatch_releases_the_lock(self, lab_root: Path) -> None:
        path = dispatch.lock_path()

        def crash() -> None:
            with dispatch.DispatcherLock(path):
                raise RuntimeError("mid-dispatch crash")

        with pytest.raises(RuntimeError, match="mid-dispatch crash"):
            crash()
        with dispatch.DispatcherLock(path) as after:
            assert after.acquired is True

    def test_locks_on_different_paths_do_not_see_each_other(self, tmp_path: Path) -> None:
        with (
            dispatch.DispatcherLock(tmp_path / "one.lock") as first,
            dispatch.DispatcherLock(tmp_path / "two.lock") as second,
        ):
            assert (first.acquired, second.acquired) == (True, True)

    def test_a_held_lock_names_its_holder_as_unknown_when_the_file_cannot_be_read(self, tmp_path: Path) -> None:
        with dispatch.DispatcherLock(tmp_path / "absent.lock") as lock:
            lock.path = tmp_path / "never-created.lock"
            assert lock.holder == "unknown"

    def test_a_lock_held_by_another_process_is_stood_aside_from(self, lab_root: Path, tmp_path: Path) -> None:
        # The real case: cron fired again while the dispatcher before it was
        # still running. flock is per open file, so it holds across processes.
        release = tmp_path / "release"
        lock_file = dispatch.lock_path()
        env = {**os.environ, "PYTHONPATH": str(SCRIPTS_DIR)}
        child = subprocess.Popen(
            [sys.executable, "-c", OTHER_DISPATCHER, str(lock_file), str(release)],
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            assert child.stdout is not None
            assert child.stdout.readline().strip() == "held"
            with dispatch.DispatcherLock(lock_file) as second:
                assert second.acquired is False
                assert second.holder.split()[0] == str(child.pid)
        finally:
            release.touch()
            assert child.wait(timeout=30) == 0

        # The child has exited: the lock died with it, file or no file.
        with dispatch.DispatcherLock(lock_file) as third:
            assert third.acquired is True


class TestDailyCallCap:
    def test_every_call_counts_failed_ones_included_but_not_dry_runs_or_other_days(self, tmp_path: Path) -> None:
        ledger = tmp_path / "cost-ledger.csv"
        write_ledger(
            [
                (f"{YESTERDAY}", "ok"),
                (f"{NOW}", "ok"),
                (f"{TODAY}T10:00:00", "api-error"),
                (f"{TODAY}T11:00:00", "schema-error"),
                (f"{TODAY}T12:00:00", "dry-run"),
            ],
            ledger,
        )

        assert dispatch.calls_today(ledger) == 3

    def test_without_a_ledger_nothing_has_been_called(self, tmp_path: Path) -> None:
        assert dispatch.calls_today(tmp_path / "absent.csv") == 0
        assert dispatch.at_daily_cap(tmp_path / "absent.csv") is False

    def test_the_cap_is_reached_at_the_cap_not_before_it(self, tmp_path: Path) -> None:
        ledger = tmp_path / "cost-ledger.csv"
        limit = {"TEMPORAL_LAB_MAX_CALLS_PER_DAY": "3"}
        write_ledger([(NOW, "ok"), (NOW, "api-error")], ledger)
        assert dispatch.at_daily_cap(ledger, limit) is False

        write_ledger([(NOW, "ok"), (NOW, "api-error"), (NOW, "ok")], ledger)
        assert dispatch.at_daily_cap(ledger, limit) is True

    def test_a_failed_day_is_where_the_cap_does_its_work(self, tmp_path: Path) -> None:
        # The shape of the week that ran to 3,000 failed calls a day.
        ledger = tmp_path / "cost-ledger.csv"
        write_ledger([(f"{TODAY}T09:{minute:02d}:00", "api-error") for minute in range(60)] * 5, ledger)

        assert dispatch.calls_today(ledger) == 300
        assert dispatch.at_daily_cap(ledger) is True

    def test_the_default_cap_leaves_a_full_healthy_day_far_below_it(self, tmp_path: Path) -> None:
        ledger = tmp_path / "cost-ledger.csv"
        write_ledger([(f"{TODAY}T09:00:{second:02d}", "ok") for second in range(100)], ledger)

        assert dispatch.max_calls_per_day() == dispatch.MAX_CALLS_PER_DAY == 300
        assert dispatch.at_daily_cap(ledger) is False

    def test_zero_is_an_off_switch(self, tmp_path: Path) -> None:
        assert dispatch.at_daily_cap(tmp_path / "absent.csv", {"TEMPORAL_LAB_MAX_CALLS_PER_DAY": "0"}) is True

    @pytest.mark.parametrize("raw", ["many", "3.5", "-1", "1e3"])
    def test_a_ceiling_that_is_not_a_whole_number_of_calls_is_an_error(self, raw: str) -> None:
        # Not a typo that quietly becomes the default.
        with pytest.raises(ValueError, match="TEMPORAL_LAB_MAX_CALLS_PER_DAY"):
            dispatch.max_calls_per_day({"TEMPORAL_LAB_MAX_CALLS_PER_DAY": raw})

    def test_a_blank_value_means_the_default(self, tmp_path: Path) -> None:
        assert dispatch.max_calls_per_day({"TEMPORAL_LAB_MAX_CALLS_PER_DAY": "  "}) == dispatch.MAX_CALLS_PER_DAY


class FakeLab:
    """Stands in for TemporalLab: records what ran, answers as told."""

    characters_path = Path(".")  # only read by the real due_characters, which is replaced

    def __init__(self) -> None:
        self.ran: list[str] = []
        self.outcomes: list[bool] = []
        self.on_cycle: list[Callable[[str], None]] = []

    def run_cycle(self, substance: str) -> bool:
        self.ran.append(substance)
        for hook in self.on_cycle:
            hook(substance)
        return self.outcomes.pop(0) if self.outcomes else True


DUE = ["lsd", "dmt", "salvia", "ketamine"]


class TestTheDispatcher:
    """``run-all-cycles.py``: the cron target."""

    @pytest.fixture
    def wired(self, lab_root: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, FakeLab]:
        """The cron target wired to a fake lab, in an isolated runtime."""
        module = load_dispatcher()
        lab = FakeLab()
        monkeypatch.setattr(module, "TemporalLab", lambda: lab)
        monkeypatch.setattr(module, "due_characters", lambda _path, _now: [{"substance": name} for name in DUE])
        monkeypatch.delenv("TEMPORAL_LAB_MAX_CALLS_PER_DAY", raising=False)
        return module, lab

    def test_nothing_due_makes_no_call_and_takes_no_lock(
        self, wired: tuple[ModuleType, FakeLab], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        module, lab = wired
        monkeypatch.setattr(module, "due_characters", lambda _path, _now: [])

        assert module.main() == 0

        assert lab.ran == []
        assert dispatch.lock_path().exists() is False
        assert "Nothing due" in capsys.readouterr().out

    def test_every_due_character_runs_once_and_all_well_exits_zero(
        self, wired: tuple[ModuleType, FakeLab], capsys: pytest.CaptureFixture[str]
    ) -> None:
        module, lab = wired

        assert module.main() == 0

        assert lab.ran == DUE
        out = capsys.readouterr().out
        assert "Done. 4/4 cycles succeeded." in out
        assert "Calls made today, failed ones included: 0 of 300" in out

    def test_a_failure_that_is_not_repeated_lets_the_rest_run(
        self, wired: tuple[ModuleType, FakeLab], capsys: pytest.CaptureFixture[str]
    ) -> None:
        module, lab = wired
        lab.outcomes = [False, True, False, True]

        assert module.main() == module.EXIT_CYCLES_FAILED

        assert lab.ran == DUE
        assert "Done. 2/4 cycles succeeded." in capsys.readouterr().out

    def test_two_failures_in_a_row_stop_the_run_and_leave_the_rest_due(
        self, wired: tuple[ModuleType, FakeLab], capsys: pytest.CaptureFixture[str]
    ) -> None:
        # A key, a balance or an endpoint is wrong: the rest would fail the
        # same way, and each failure is three more calls.
        module, lab = wired
        lab.outcomes = [False, False, True, True]

        assert module.main() == module.EXIT_CUT_SHORT

        assert lab.ran == ["lsd", "dmt"]
        assert (
            "2 cycles failed in a row. The remaining 2 character(s) stay due for the next run."
            in capsys.readouterr().out
        )

    def test_two_failures_are_needed_not_two_anywhere(
        self, wired: tuple[ModuleType, FakeLab], capsys: pytest.CaptureFixture[str]
    ) -> None:
        # A bad draw, then a good cycle, then another bad draw: nothing is
        # wrong with the provider, and nothing is left for later.
        module, lab = wired
        lab.outcomes = [False, True, False, True]

        assert module.main() == module.EXIT_CYCLES_FAILED
        assert lab.ran == DUE
        assert "stays due" not in capsys.readouterr().out

    def test_the_daily_cap_stops_the_run_before_any_call(
        self, wired: tuple[ModuleType, FakeLab], capsys: pytest.CaptureFixture[str]
    ) -> None:
        module, lab = wired
        write_ledger([(f"{TODAY}T0{hour}:00:00", "api-error") for hour in range(9) for _ in range(34)], ledger_path())

        assert module.main() == module.EXIT_CUT_SHORT

        assert lab.ran == []
        out = capsys.readouterr().out
        assert "the day's call cap (300) is reached" in out
        assert "The remaining 4 character(s) stay due for the next run." in out

    def test_the_cap_counts_calls_as_this_run_makes_them(
        self, wired: tuple[ModuleType, FakeLab], lab_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Two calls already today, a ceiling of three: one more may go out.
        module, lab = wired
        monkeypatch.setenv("TEMPORAL_LAB_MAX_CALLS_PER_DAY", "3")
        write_ledger([(NOW, "ok"), (NOW, "ok")], ledger_path())
        lab.on_cycle = [lambda substance: log_call(CallRecord(substance, "deepseek-v4.1-flash", 1, 1, 0.0, "ok"))]

        assert module.main() == module.EXIT_CUT_SHORT

        assert lab.ran == ["lsd"]
        assert dispatch.calls_today(ledger_path()) == 3

    def test_a_dispatcher_still_running_makes_the_next_one_stand_aside(
        self, wired: tuple[ModuleType, FakeLab], capsys: pytest.CaptureFixture[str]
    ) -> None:
        module, lab = wired
        with dispatch.DispatcherLock(dispatch.lock_path()):
            assert module.main() == module.EXIT_OK

        assert lab.ran == []
        assert "another dispatcher" in capsys.readouterr().out.lower()

"""Unit tests for the temporal-lab domain logic: cadence, characters, insights."""

from __future__ import annotations

import json
import os
import stat
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, cast

import cadence
import characters
import llm_invoke
import pytest
import temporal_init

from altered_states import llm_provider
from tests.conftest import SCRIPTS_DIR, write_journal


def load_script(filename: str) -> ModuleType:
    """Load a temporal-lab script by file path.

    Scripts such as ``extract-insights.py`` are hyphenated, so they cannot be
    imported by module name; load them from disk instead.
    """
    import importlib.util
    import sys

    path = SCRIPTS_DIR / f"{filename}.py"
    module_name = filename.replace("-", "_")
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def entry(
    cycle: int,
    emotional_state: str,
    description: str = "d",
    intensity: float = 0.5,
    novelty: float = 0.5,
) -> dict[str, Any]:
    """One journal entry, so a fixture reads as data rather than as nesting."""
    return {
        "cycle": cycle,
        "emotional_state": emotional_state,
        "experience": {"description": description, "intensity": intensity, "novelty": novelty},
    }


class TestCharacters:
    def test_every_substance_has_a_complete_profile(self) -> None:
        for name in characters.available_substances():
            profile = characters.substance_characteristics(name)
            assert profile["name"]
            assert profile["emotional_range"]
            assert profile["expression_style"]
            assert profile["learning_focus"]

    def test_available_substances_is_in_canonical_order(self) -> None:
        assert characters.available_substances()[0] == "psilocybin"
        assert characters.available_substances()[-1] == "ibogaine"

    def test_there_are_ten_substances(self) -> None:
        assert len(characters.available_substances()) == 10

    def test_unknown_substance_raises_key_error(self) -> None:
        with pytest.raises(KeyError):
            characters.substance_characteristics("unobtainium")

    def test_env_override_wins_over_the_default_base_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ALTERED_STATES_TEMPORAL_PATH", str(tmp_path))
        assert characters.resolve_base_path() == tmp_path.resolve()

    def test_explicit_argument_wins_over_the_environment(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ALTERED_STATES_TEMPORAL_PATH", str(tmp_path / "env"))
        assert characters.resolve_base_path(str(tmp_path / "explicit")) == (tmp_path / "explicit").resolve()

    def test_default_base_path_lives_under_the_lab(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("ALTERED_STATES_TEMPORAL_PATH", raising=False)
        assert characters.resolve_base_path().name == "runtime"


class TestCadence:
    def test_never_run_character_is_due(self) -> None:
        assert cadence.is_due({"substance": "lsd"}) is True

    def test_character_is_not_due_before_its_interval(self) -> None:
        now = datetime(2026, 5, 1, 12, 0, 0)
        last = (now - timedelta(minutes=10)).isoformat()
        assert cadence.is_due({"substance": "ibogaine", "last_cycle": last}, now) is False

    def test_character_is_due_after_its_interval(self) -> None:
        now = datetime(2026, 5, 1, 12, 0, 0)
        last = (now - timedelta(minutes=61)).isoformat()
        assert cadence.is_due({"substance": "salvia", "last_cycle": last}, now) is True

    def test_character_is_due_exactly_at_the_boundary(self) -> None:
        now = datetime(2026, 5, 1, 12, 0, 0)
        last = (now - timedelta(minutes=60)).isoformat()
        assert cadence.is_due({"substance": "dmt", "last_cycle": last}, now) is True

    def test_a_cycle_that_finished_after_its_tick_is_due_on_the_tick_one_interval_later(self) -> None:
        """The dispatcher's tick lands at :00 and a cycle finishes some seconds
        after the tick that started it. Judged to the second, the interval was
        never quite up at the next one: every character slipped a slot on every
        cycle, and the hourly ones ran every 75 minutes."""
        finished = datetime(2026, 12, 4, 21, 0, 7)
        tick = datetime(2026, 12, 4, 22, 0, 0)
        character = {"substance": "dmt", "last_cycle": finished.isoformat()}
        assert cadence.is_due(character, tick) is True
        assert cadence.is_due(character, tick - timedelta(minutes=15)) is False

    @pytest.mark.parametrize("substance", ["dmt", "ketamine", "psilocybin", "lsd", "ibogaine"])
    def test_a_character_runs_on_the_tick_its_interval_lands_on(self, substance: str) -> None:
        """Every interval in the table is a whole number of dispatcher slots:
        one interval after the slot it ran in is a tick, and the one before
        it is not."""
        ran = datetime(2026, 12, 3, 21, 0, 21)
        due_on = ran.replace(second=0) + timedelta(minutes=cadence.cycle_minutes(substance))
        character = {"substance": substance, "last_cycle": ran.isoformat()}
        assert cadence.is_due(character, due_on) is True
        assert cadence.is_due(character, due_on - timedelta(minutes=15)) is False

    def test_a_slow_cycle_counts_for_the_slot_it_finished_in(self) -> None:
        """One that ran past the next tick belongs to that later slot: it comes
        back neither early nor twice."""
        tick = datetime(2026, 12, 4, 22, 0, 0)
        inside = {"substance": "dmt", "last_cycle": datetime(2026, 12, 4, 21, 14, 30).isoformat()}
        past = {"substance": "dmt", "last_cycle": datetime(2026, 12, 4, 21, 15, 2).isoformat()}
        assert cadence.is_due(inside, tick) is True
        assert cadence.is_due(past, tick) is False
        assert cadence.is_due(past, tick + timedelta(minutes=15)) is True

    def test_unknown_substance_uses_the_default_interval(self) -> None:
        assert cadence.cycle_minutes("unknown") == cadence.DEFAULT_CYCLE_MINUTES

    def test_fast_substances_fire_more_often_than_slow_ones(self) -> None:
        assert cadence.cycle_minutes("salvia") < cadence.cycle_minutes("ibogaine")

    def test_next_cycle_is_offset_from_the_supplied_time(self) -> None:
        base = datetime(2026, 5, 1, 12, 0, 0)
        expected = (base + timedelta(minutes=cadence.cycle_minutes("lsd"))).isoformat()
        assert cadence.next_cycle_at("lsd", base) == expected

    def test_due_characters_reads_character_files(self, tmp_path: Path) -> None:
        (tmp_path / "lsd.json").write_text(json.dumps({"substance": "lsd", "name": "The Technician"}))
        due = cadence.due_characters(tmp_path, datetime(2026, 5, 1, 12, 0, 0))
        assert [char["substance"] for char in due] == ["lsd"]

    def test_due_characters_skips_recently_run_ones(self, tmp_path: Path) -> None:
        now = datetime(2026, 5, 1, 12, 0, 0)
        (tmp_path / "ibogaine.json").write_text(
            json.dumps(
                {
                    "substance": "ibogaine",
                    "name": "The Ancestor",
                    "last_cycle": (now - timedelta(minutes=5)).isoformat(),
                }
            )
        )
        assert cadence.due_characters(tmp_path, now) == []


class TestExtractInsights:
    def test_collect_insights_reads_journal_files(self, tmp_path: Path, journal_entry: dict[str, Any]) -> None:
        module = load_script("extract-insights")
        journals = tmp_path / "journals"
        write_journal(journals, "lsd", [{"cycle": 0, "emotional_state": "calm"}, journal_entry])

        insights = module.collect_insights(journals)

        assert len(insights) == 1
        assert insights[0]["substance"] == "lsd"
        assert insights[0]["cycles"] == 1

    def test_single_entry_journals_are_ignored(self, tmp_path: Path) -> None:
        module = load_script("extract-insights")
        journals = tmp_path / "journals"
        write_journal(journals, "lsd", [{"cycle": 0, "emotional_state": "calm"}])
        assert module.collect_insights(journals) == []

    def test_most_intense_entry_is_selected(self, tmp_path: Path) -> None:
        module = load_script("extract-insights")
        journals = tmp_path / "journals"
        write_journal(
            journals,
            "lsd",
            [
                {"cycle": 0, "emotional_state": "calm"},
                entry(1, "a", "low", intensity=0.1, novelty=0.1),
                entry(2, "b", "high", intensity=0.9, novelty=0.5),
            ],
        )
        insight = module.collect_insights(journals)[0]
        assert insight["most_intense"] == "high"
        assert insight["intensity_score"] == 0.9

    def test_stability_counts_distinct_emotions(self, tmp_path: Path) -> None:
        module = load_script("extract-insights")
        journals = tmp_path / "journals"
        write_journal(
            journals,
            "lsd",
            [
                {"cycle": 0, "emotional_state": "calm"},
                entry(1, "awed"),
                entry(2, "awed", intensity=0.6, novelty=0.6),
            ],
        )
        assert module.collect_insights(journals)[0]["emotional_stability"] == 1

    @pytest.mark.parametrize(
        ("stability", "expected"),
        [
            (1, "Highly focused evolution"),
            (2, "Exploring different emotional states"),
            (4, "Broad emotional exploration"),
        ],
    )
    def test_trend_for_buckets_stability(self, stability: int, expected: str) -> None:
        module = load_script("extract-insights")
        assert module.trend_for(stability) == expected

    def test_cross_character_section_reports_common_emotions(self, tmp_path: Path) -> None:
        module = load_script("extract-insights")
        journals = tmp_path / "journals"
        for substance in ("lsd", "mdma"):
            write_journal(
                journals,
                substance,
                [
                    {"cycle": 0, "emotional_state": "calm"},
                    entry(1, "calm"),
                    entry(2, "warm"),
                    entry(3, "awed"),
                ],
            )
        lines = module.cross_character_lines(module.collect_insights(journals))
        assert any("Most Common Emotional States:" in line for line in lines)

    def test_analyze_patterns_writes_a_report(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        module = load_script("extract-insights")
        journals = tmp_path / "journals"
        write_journal(
            journals,
            "lsd",
            [
                {"cycle": 0, "emotional_state": "calm"},
                entry(1, "awed"),
            ],
        )
        monkeypatch.setattr(module, "resolve_base_path", lambda: tmp_path)

        module.analyze_patterns()

        report = tmp_path / "insights_report.txt"
        assert report.exists()
        assert "Temporal Insights & Patterns" in report.read_text()

    def test_analyze_patterns_handles_an_empty_lab(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        module = load_script("extract-insights")
        (tmp_path / "journals").mkdir()
        monkeypatch.setattr(module, "resolve_base_path", lambda: tmp_path)
        module.analyze_patterns()
        assert (tmp_path / "insights_report.txt").exists()

    def test_a_silence_is_not_a_cycle_and_a_cycle_without_numbers_cannot_be_ranked(self, tmp_path: Path) -> None:
        """The shape the real journals are in: the outage left eleven thousand
        silences in some of them, each with an experience of its own, and a few
        real cycles came back with a description and no numbers. The report
        counted the silences as cycles and crashed on the numberless ones."""
        module = load_script("extract-insights")
        silence = {
            "cycle": 2,
            "emotional_state": "calm",
            "experience": {"description": "[silence]", "intensity": 0.0, "novelty": 0.0},
            "error": OUTAGE,
        }
        write_journal(
            tmp_path / "journals",
            "lsd",
            [
                {"cycle": 0, "emotional_state": "calm"},
                entry(1, "awed", "quiet", intensity=0.3, novelty=0.2),
                {**entry(2, "awed", "only words"), "experience": {"description": "only words"}},
                silence,
                silence,
                entry(3, "calm", "loud", intensity=0.9, novelty=0.7),
            ],
        )

        (insight,) = module.collect_insights(tmp_path / "journals")

        assert insight["cycles"] == 3  # the two silences are not cycles
        assert insight["emotional_range"] == ["awed", "calm"]  # and add no state of their own
        assert (insight["most_intense"], insight["intensity_score"]) == ("loud", 0.9)
        assert (insight["most_novel"], insight["novelty_score"]) == ("loud", 0.7)
        assert insight["recent_state"] == "calm"

    @staticmethod
    def _write_two_characters(tmp_path: Path) -> None:
        """lsd knows 'awed' and 'calm'; dmt knows 'awed' and 'terror'."""
        for substance, states in (("lsd", ["awed", "calm"]), ("dmt", ["awed", "terror"])):
            entries = [entry(index, state, "d") for index, state in enumerate(states)]
            write_journal(tmp_path / "journals", substance, entries)

    def test_shared_states_are_counted_by_character_not_by_cycle(self, tmp_path: Path) -> None:
        """A character's range holds each of its states once. Counting those
        and saying "occurrences" reported two for a state 1,300 cycles old."""
        module = load_script("extract-insights")
        self._write_two_characters(tmp_path)

        cross = module.cross_character_lines(module.collect_insights(tmp_path / "journals"))

        heading = cross.index("Most Common Emotional States:")
        assert cross[heading + 1 : heading + 4] == [
            "   awed: 2 characters",
            "   calm: 1 characters",
            "   terror: 1 characters",
        ]

    def test_the_report_does_not_follow_the_order_the_directory_lists(self, tmp_path: Path) -> None:
        """A directory lists its files in a different order on every machine.
        The sections came out in that order, and so did the states that tie."""
        module = load_script("extract-insights")
        self._write_two_characters(tmp_path)
        journals = tmp_path / "journals"
        listed_backwards = cast(
            Path, SimpleNamespace(glob=lambda pattern: sorted(journals.glob(pattern), reverse=True))
        )

        insights = module.collect_insights(listed_backwards)

        assert [insight["substance"] for insight in insights] == ["dmt", "lsd"]
        heading = module.cross_character_lines(insights).index("Most Common Emotional States:")
        ranked_as_listed = module.cross_character_lines(insights)[heading + 1 : heading + 4]
        ranked_reversed = module.cross_character_lines(insights[::-1])[heading + 1 : heading + 4]
        assert (
            ranked_as_listed
            == ranked_reversed
            == [
                "   awed: 2 characters",
                "   calm: 1 characters",
                "   terror: 1 characters",
            ]
        )

    def test_a_journal_of_nothing_but_silences_yields_no_insight(self, tmp_path: Path) -> None:
        module = load_script("extract-insights")
        write_journal(
            tmp_path / "journals",
            "lsd",
            [
                {"cycle": 0, "emotional_state": "calm"},
                {"cycle": 1, "emotional_state": "calm", "experience": {"description": "[silence]"}, "error": OUTAGE},
            ],
        )

        assert module.collect_insights(tmp_path / "journals") == []


WHOLE_CYCLE = {
    "emotional_state": "calm",
    "clarity": "high",
    "integration": "moderate",
    "experience": {"description": "The room breathed.", "intensity": 0.6, "novelty": 0.4},
    "reflections": ["one"],
    "questions": ["why?"],
}


class TestACycleIsAcceptedOnlyWhole:
    """About one cycle in fifty came back from the lab's model with an
    experience that was only a description. The lab kept it, so the journal
    carried a cycle with no numbers to chart or rank it by."""

    @pytest.mark.parametrize(
        ("experience", "lacking"),
        [
            ({"description": "only words"}, ["experience.intensity", "experience.novelty"]),
            ({"description": "one number", "intensity": 0.5}, ["experience.novelty"]),
            ({"description": "a word for a number", "intensity": "high", "novelty": 0.5}, ["experience.intensity"]),
            ({"description": "a bool for a number", "intensity": True, "novelty": 0.5}, ["experience.intensity"]),
            ({"intensity": 0.5, "novelty": 0.5}, ["experience.description"]),
            ("just a sentence", ["experience"]),
        ],
    )
    def test_a_cycle_lacking_what_a_journal_entry_needs_is_refused(self, experience: Any, lacking: list[str]) -> None:
        cycle, problem = llm_invoke._parse_and_validate(json.dumps({**WHOLE_CYCLE, "experience": experience}))

        assert cycle is None
        assert problem == f"missing keys: {sorted(lacking)}"

    def test_a_whole_cycle_is_accepted(self) -> None:
        cycle, problem = llm_invoke._parse_and_validate("```json\n" + json.dumps(WHOLE_CYCLE) + "\n```")

        assert (cycle, problem) == (WHOLE_CYCLE, "")

    def test_a_response_that_is_not_an_object_is_a_parse_failure(self) -> None:
        cycle, problem = llm_invoke._parse_and_validate("[1, 2]")

        assert cycle is None
        assert problem == "JSON parse failure: the response is a list, not an object"

    def test_the_model_is_asked_again_rather_than_a_half_made_cycle_kept(
        self, lab_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        answers = iter([dict(WHOLE_CYCLE, experience={"description": "only words"}), WHOLE_CYCLE])
        usage = SimpleNamespace(prompt_tokens=100, completion_tokens=20, total_tokens=120)

        def create(**_kwargs: Any) -> SimpleNamespace:
            message = SimpleNamespace(content=json.dumps(next(answers)))
            return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=usage)

        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        monkeypatch.setattr(llm_invoke, "_make_client", lambda _base_url, _substance=None: client)
        # The retry waits 2 s between attempts; not in a test.
        monkeypatch.setattr(llm_invoke, "time", SimpleNamespace(sleep=lambda _seconds: None, time=time.time))
        monkeypatch.delenv("TEMPORAL_LAB_DRY_RUN", raising=False)
        monkeypatch.setenv("TEMPORAL_LAB_MODEL", "deepseek-flash")

        cycle = llm_invoke.generate_cycle(
            "lsd", characters.substance_characteristics("lsd"), {"cycle_count": 0, "current_state": {}}, []
        )

        assert cycle == WHOLE_CYCLE
        ledger = (lab_root / "logs" / "cost-ledger.csv").read_text().splitlines()
        assert [line.split(",")[6] for line in ledger[1:]] == ["schema-error", "ok"]


class TestDashboard:
    """The dashboard reads the last entry of every journal. The entry a
    character starts with has no experience, and it crashed on one."""

    def test_a_character_that_has_not_cycled_yet_is_listed(
        self, lab_root: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        lab = temporal_init.TemporalLab()
        assert lab.initialize_character("lsd") is True

        load_script("temporal-dashboard").main()

        out = capsys.readouterr().out
        assert "The Technician (lsd)" in out
        assert "🎪 Latest" not in out
        assert "📈 Evolution Timeline" in out

    def test_a_cycle_without_its_numbers_is_shown_without_them(
        self, lab_root: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        lab = temporal_init.TemporalLab()
        assert lab.initialize_character("lsd") is True
        write_journal(
            lab.journals_path,
            "lsd",
            [
                {"cycle": 0, "emotional_state": "calm"},
                {"cycle": 1, "emotional_state": "awed", "experience": {"description": "only words"}},
            ],
        )

        load_script("temporal-dashboard").main()

        out = capsys.readouterr().out
        assert "🎪 Latest: only words" in out
        assert "Intensity" not in out and "Novelty" not in out


OUTAGE = "Error code: 401 - {'error': {'message': 'User not found.', 'code': 401}}"


class TestASilenceIsRecordedOnce:
    """A failed cycle leaves the character due, so a dead key or an empty
    balance fails it again on the next run, and the one after that. Every one
    of those used to append a full "silence" entry: about 115,000 of them
    piled up across ten journals in one summer."""

    def _lab(self, lab_root: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[temporal_init.TemporalLab, dict[str, Any]]:
        lab = temporal_init.TemporalLab()
        assert lab.initialize_character("lsd") is True
        state: dict[str, Any] = {"script": ["fail"], "attempts": 0}

        def generate(
            substance: str,
            char_info: characters.CharacterProfile,
            character: dict[str, Any],
            journal: list[dict[str, Any]],
            model: str | None = None,
        ) -> dict[str, Any]:
            state["attempts"] += 1
            if state["script"].pop(0) == "fail":
                raise RuntimeError(OUTAGE)
            return dict(llm_invoke._stub_response(substance, char_info))  # a valid cycle, offline

        monkeypatch.setattr(temporal_init, "generate_cycle", generate)
        return lab, state

    def _journal(self, lab: temporal_init.TemporalLab) -> list[dict[str, Any]]:
        journal: list[dict[str, Any]] = json.loads((lab.journals_path / "lsd_journal.json").read_text())
        return journal

    def _run(self, lab: temporal_init.TemporalLab, state: dict[str, Any], script: list[str]) -> list[bool]:
        state["script"] = list(script)
        return [lab.run_cycle("lsd") for _ in script]

    def test_the_first_failure_is_recorded(self, lab_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        lab, state = self._lab(lab_root, monkeypatch)

        assert self._run(lab, state, ["fail"]) == [False]

        journal = self._journal(lab)
        assert [bool(entry.get("error")) for entry in journal] == [False, True]
        assert journal[-1]["error"] == OUTAGE
        assert journal[-1]["cycle"] == 1  # the cycle that did not happen
        assert journal[-1]["experience"]["description"] == "[silence — model invocation failed: RuntimeError]"

    def test_a_character_already_dark_is_not_darkened_again(
        self, lab_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        lab, state = self._lab(lab_root, monkeypatch)

        assert self._run(lab, state, ["fail"] * 5) == [False] * 5

        assert state["attempts"] == 5  # every run is still attempted
        assert len(self._journal(lab)) == 2  # and the journal gains nothing after the first
        assert (lab.journals_path / "lsd_journal.txt").read_text().count("LSD — Cycle 1") == 1

    def test_a_success_ends_the_silence_so_the_next_one_is_recorded(
        self, lab_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        lab, state = self._lab(lab_root, monkeypatch)

        assert self._run(lab, state, ["fail", "ok", "fail", "fail"]) == [False, True, False, False]

        assert [bool(entry.get("error")) for entry in self._journal(lab)] == [False, True, False, True]

    def test_journals_as_the_outage_left_them_are_not_touched(
        self, lab_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Real cycles, then failure upon failure: the shape the committed
        runtime was left in. Another failure must change nothing at all."""
        lab, state = self._lab(lab_root, monkeypatch)
        write_journal(
            lab.journals_path,
            "lsd",
            [
                {"cycle": 1, "emotional_state": "calm", "experience": "a real cycle"},
                {"cycle": 2, "error": OUTAGE},
                {"cycle": 2, "error": OUTAGE},
                {"cycle": 2, "error": OUTAGE},
            ],
        )
        journal_file = lab.journals_path / "lsd_journal.json"
        before = journal_file.read_bytes()

        assert self._run(lab, state, ["fail"]) == [False]

        assert journal_file.read_bytes() == before

    def test_an_empty_journal_still_records_the_silence(self, lab_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        lab, state = self._lab(lab_root, monkeypatch)
        (lab.journals_path / "lsd_journal.json").unlink()

        assert self._run(lab, state, ["fail"]) == [False]

        assert [bool(entry.get("error")) for entry in self._journal(lab)] == [True]

    def test_a_key_quoted_in_the_error_is_masked_in_the_log_line_and_the_journal(
        self, lab_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A provider's error can quote the key it rejected. The failure line
        goes straight to the cron log, and the silence entry outlives the
        outage; neither may carry the key."""
        lab, state = self._lab(lab_root, monkeypatch)

        def refuse(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
            raise RuntimeError("Error code: 401 - Incorrect API key provided: sk-fake-quoted-by-provider")

        monkeypatch.setattr(temporal_init, "generate_cycle", refuse)

        assert self._run(lab, state, ["fail"]) == [False]

        masked = "Error code: 401 - Incorrect API key provided: ***REDACTED***"
        printed = capsys.readouterr().out
        assert f"❌ Cycle failed for lsd: {masked}" in printed
        assert "sk-fake-quoted-by-provider" not in printed
        assert self._journal(lab)[-1]["error"] == masked


class TestJournalWritesAreAtomic:
    """A journal is the only copy of a character's history. Appending used to
    rewrite the whole file in place, so a crash mid-write, or two runs
    overlapping, could leave it truncated."""

    def _lab(self, lab_root: Path) -> temporal_init.TemporalLab:
        lab = temporal_init.TemporalLab()
        assert lab.initialize_character("lsd") is True
        return lab

    def test_a_crash_while_writing_leaves_the_previous_journal_whole(
        self, lab_root: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        lab = self._lab(lab_root)
        journal_file = lab.journals_path / "lsd_journal.json"
        before = journal_file.read_bytes()

        def dump_then_die(_payload: Any, handle: Any, **_kwargs: Any) -> None:
            handle.write("[{")  # a partial write, as a full disk or a kill would leave
            raise OSError("No space left on device")

        # Only the lab sees the failing dump; the test runner's own JSON is untouched.
        monkeypatch.setattr(temporal_init, "json", SimpleNamespace(dump=dump_then_die, load=json.load))
        with pytest.raises(OSError, match="No space left"):
            lab._append_journal("lsd", {"cycle": 1})

        assert journal_file.read_bytes() == before
        assert list(lab.journals_path.glob("*.tmp")) == []  # and no half-written file is left behind

    def test_every_append_leaves_a_complete_file(self, lab_root: Path) -> None:
        lab = self._lab(lab_root)
        for cycle in (1, 2, 3):
            lab._append_journal("lsd", {"cycle": cycle})

        assert [entry["cycle"] for entry in json.loads((lab.journals_path / "lsd_journal.json").read_text())] == [
            0,
            1,
            2,
            3,
        ]
        assert list(lab.journals_path.glob("*.tmp")) == []

    def test_an_append_keeps_the_journals_existing_permissions(self, lab_root: Path) -> None:
        lab = self._lab(lab_root)
        journal_file = lab.journals_path / "lsd_journal.json"
        # The replacement is created 0600 and then given the old file's mode, so
        # the proof needs a mode that differs from 0600 — an owner-only one,
        # since a mode that grants group access is not one to write on purpose.
        os.chmod(journal_file, 0o400)

        lab._append_journal("lsd", {"cycle": 1})

        assert stat.S_IMODE(journal_file.stat().st_mode) == 0o400


class TestCostEstimate:
    def test_the_flash_model_is_priced_from_its_own_row(self) -> None:
        """Without a row of its own it fell back on a generic rate about eight
        times the real cost, and the daily summary reported dollars where the
        lab was spending cents."""
        assert llm_invoke._estimate_cost("deepseek-flash", 1_000_000, 1_000_000) == pytest.approx(1.5)

    def test_an_unlisted_model_uses_the_generic_rate(self) -> None:
        assert llm_invoke._estimate_cost("some-unlisted-model", 1_000_000, 0) == pytest.approx(3.0)

    def test_moving_to_go_does_not_move_the_daily_figure(self) -> None:
        """The same model under Go's id, at its peak rate: what the lab paid
        DeepSeek for it, so the day's figure carries on across the switch."""
        go_url = llm_provider.OPENCODE_GO_BASE_URL
        assert llm_invoke._estimate_cost("deepseek-v4.1-flash", 1_000_000, 1_000_000, go_url) == pytest.approx(1.5)

    def test_a_zero_priced_go_model_costs_nothing(self) -> None:
        go_url = llm_provider.OPENCODE_GO_BASE_URL
        assert llm_invoke._estimate_cost("beam-contributor", 10_000_000, 10_000_000, go_url) == 0.0

    def test_a_go_model_the_table_does_not_know_is_priced_at_the_generic_rate(self) -> None:
        go_url = llm_provider.OPENCODE_GO_BASE_URL
        assert llm_invoke._estimate_cost("some-model-go-added-later", 1_000_000, 0, go_url) == pytest.approx(3.0)

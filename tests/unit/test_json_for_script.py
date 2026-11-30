"""Model-generated text is embedded in ``<script>`` elements as JSON.

Journals, same-prompt responses and lyrics all come from a model, and the HTML
tokenizer ends a script element at the first literal ``</script>`` — JSON has
no way to escape ``/``. One such string in one entry would close the data
block early and take every interactive feature on the page down with it, so
every embedding goes through ``build.json_for_script`` and these tests pin
what that guarantees: the text round-trips exactly, and none of it can be read
as markup.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

import build

# Sequences an HTML tokenizer or a JavaScript parser treats specially inside a
# script element. None may survive into the embedded payload as a literal.
HOSTILE = "</script><script>alert(1)</script><!---->-->&\u2028\u2029<script src=x>"
# A script element the way the HTML tokenizer sees one: a case-insensitive
# opener that may carry attributes, and an end tag that may carry whitespace.
SCRIPT_BLOCK = re.compile(r"(<script\b[^>]*>)(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)
DATA_LITERALS = ("PERSONAS", "JOURNALS", "EXPERIMENTS", "MUSIC")


def _page(template: Path, monkeypatch: pytest.MonkeyPatch, **payloads: Any) -> str:
    monkeypatch.setattr(build, "TEMPLATE", str(template))
    args: dict[str, Any] = {
        "persona_data": [{"id": "lsd", "chatPrompt": HOSTILE}],
        "journal_data": {"lsd": [{"cycle": 1, "experience": HOSTILE, "reflections": [HOSTILE]}]},
        "experiments": [{"title": HOSTILE, "substances": [{"response": HOSTILE}]}],
        "music": [{"title": HOSTILE, "tracks": [{"lyrics": HOSTILE, "audio_url": None}]}],
    }
    args.update(payloads)
    return build.render_page(args["persona_data"], args["journal_data"], args["experiments"], args["music"], 1)


class TestJsonForScript:
    def test_round_trips_hostile_text_exactly(self) -> None:
        payload = {"text": HOSTILE, "nested": [HOSTILE, {"k": HOSTILE}], "n": 1, "ok": True, "none": None}
        assert json.loads(build.json_for_script(payload)) == payload

    def test_emits_no_literal_markup_or_line_separator(self) -> None:
        embedded = build.json_for_script({"text": HOSTILE})
        for sequence in ("<", ">", "&", "\u2028", "\u2029"):
            assert sequence not in embedded, sequence

    def test_keeps_non_ascii_readable_and_structural_syntax_intact(self) -> None:
        embedded = build.json_for_script({"emoji": "🍄", "list": [1, 2], "flag": True})
        assert "🍄" in embedded  # ensure_ascii=False: the page stays human-auditable
        assert embedded == '{"emoji": "🍄", "list": [1, 2], "flag": true}'

    def test_sort_keys_is_opt_in_so_payload_order_stays_stable(self) -> None:
        assert build.json_for_script({"b": 1, "a": 2}) == '{"b": 1, "a": 2}'
        assert build.json_for_script({"b": 1, "a": 2}, sort_keys=True) == '{"a": 2, "b": 1}'


class TestRealTemplateSurvivesHostileData:
    @pytest.fixture
    def template(self) -> Path:
        return Path(build.TEMPLATE)

    def test_page_markup_is_unchanged_by_hostile_data(self, template: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The template ships its own HTML comments and script tags; hostile
        data must add none of them, only escapes."""
        hostile = _page(template, monkeypatch)
        benign = _page(
            template,
            monkeypatch,
            persona_data=[{"id": "lsd", "chatPrompt": "p"}],
            journal_data={"lsd": []},
            experiments=[],
            music=[],
        )
        for sequence in ("</script>", "<script", "<!--", "-->"):
            assert hostile.count(sequence) == benign.count(sequence), sequence
        assert len(SCRIPT_BLOCK.findall(hostile)) == len(SCRIPT_BLOCK.findall(benign))
        assert "</script><script>" not in hostile
        # Every copy of the payload reaches the page escaped: chatPrompt,
        # experience, reflection, experiment title, response, track title, lyrics.
        assert hostile.count("\\u003c/script\\u003e\\u003cscript\\u003ealert(1)\\u003c/script\\u003e") == 7

    def test_every_data_literal_still_parses_back_to_the_original_text(
        self, template: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        page = _page(template, monkeypatch)
        for name in DATA_LITERALS:
            match = re.search(rf"^const {name} = (.*?);$", page, flags=re.MULTILINE)
            assert match is not None, f"const {name} literal not found: the data block was broken"
            assert json.loads(match.group(1)) is not None

        def journal_literal(page: str) -> dict[str, Any]:
            match = re.search(r"^const JOURNALS = (.*?);$", page, flags=re.MULTILINE)
            assert match is not None
            parsed: dict[str, Any] = json.loads(match.group(1))
            return parsed

        assert journal_literal(page)["lsd"][0]["experience"] == HOSTILE


class TestSectionPayloadsSurviveHostileData:
    """The per-section data blocks are read with ``JSON.parse``, and the
    per-substance pages embed the same way; each must round-trip."""

    def test_arc_view_block_round_trips(self) -> None:
        view = build.render_arc_view([{"id": "lsd", "arc": {"summary": HOSTILE}}], True)
        block = SCRIPT_BLOCK.findall(view)[0][1]
        assert "</script>" not in block
        assert json.loads(block) == {"substances": [{"id": "lsd", "arc": {"summary": HOSTILE}}]}

    def test_diff_view_block_round_trips(self) -> None:
        view = build.render_diff_view([{"id": "lsd", "language": HOSTILE}], True)
        block = SCRIPT_BLOCK.findall(view)[0][1]
        assert json.loads(block) == {"substances": [{"id": "lsd", "language": HOSTILE}]}

    def test_quiz_view_block_round_trips(self) -> None:
        payload = {"items": [{"quote": HOSTILE, "answer": "lsd"}]}
        block = SCRIPT_BLOCK.findall(build.render_quiz_view(payload, True))[0][1]
        assert json.loads(block) == payload

    def test_journal_view_block_round_trips(self) -> None:
        payload = {"axes": ["a"], "characters": [{"id": "lsd", "note": HOSTILE}]}
        block = SCRIPT_BLOCK.findall(build.render_journal_view(payload, True))[0][1]
        assert json.loads(block) == payload

    def test_cross_model_view_block_round_trips(self) -> None:
        payload = {"pairs": [{"response": HOSTILE}]}
        block = SCRIPT_BLOCK.findall(build.render_cross_model_view(payload, True))[0][1]
        assert json.loads(block) == payload

    def test_eval_grid_view_block_round_trips(self) -> None:
        payload = {"grids": [{"cells": [HOSTILE]}], "runs": []}
        block = SCRIPT_BLOCK.findall(build.render_eval_grid_view(payload, True))[0][1]
        assert json.loads(block) == payload


class TestBuiltPageIsWellFormed:
    def test_every_script_block_in_a_real_build_parses(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A full offline build over the real committed data: every JSON data
        block loads and every ``const X = {...}`` literal is valid JSON. If a
        real journal entry or model response ever carried ``</script>``, the
        block would be cut short and this is where it would show."""
        monkeypatch.setattr(build, "OUTPUT", str(tmp_path / "index.html"))
        monkeypatch.setattr(build, "SITE_DIR", str(tmp_path / "site"))
        monkeypatch.setattr(build, "OG_DIR", str(tmp_path / "site" / "og"))
        monkeypatch.setattr(build, "sync_music_audio", lambda music, required=False: None)
        build.build()

        page = (tmp_path / "index.html").read_text()
        blocks = SCRIPT_BLOCK.findall(page)
        assert len(blocks) >= 6
        json_blocks = 0
        for opener, body in blocks:
            if 'type="application/json"' in opener:
                json.loads(body)
                json_blocks += 1
        assert json_blocks >= 6
        for name in (*DATA_LITERALS, "FLAGS"):
            match = re.search(rf"^const {name} = (.*?);$", page, flags=re.MULTILINE)
            assert match is not None, name
            json.loads(match.group(1))

        for page_path in (tmp_path / "site").rglob("index.html"):
            if page_path == tmp_path / "index.html":
                continue
            for opener, body in SCRIPT_BLOCK.findall(page_path.read_text()):
                if 'type="application/json"' in opener:
                    json.loads(body)

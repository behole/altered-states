"""The same-prompt experiment on the shared provider rules.

Every key value here is a FAKE sentinel. Nothing touches a network: the SDK
is replaced where a client would be built.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from altered_states import llm_provider
from tests.conftest import SCRIPTS_DIR

GO_URL = llm_provider.OPENCODE_GO_BASE_URL
DEEPSEEK_URL = llm_provider.DEEPSEEK_BASE_URL

GO_KEY = "fake-opencode-same-prompt-sentinel"
DEEPSEEK_KEY = "sk-fake-deepseek-same-prompt-sentinel"

KEYS = ("OPENCODE_API_KEY", "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY", "LLM_API_KEY")


def load_runner() -> ModuleType:
    """``run-ten-ways.py`` has hyphens in its name; load it by path, once."""
    name = "run_ten_ways"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, SCRIPTS_DIR.parents[1] / "same-prompt" / "run-ten-ways.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The experiment with no provider key and no model configured."""
    for name in (*KEYS, "LLM_BASE_URL", "LLM_MODEL", "TEMPORAL_LAB_MODEL"):
        monkeypatch.delenv(name, raising=False)
    return load_runner()


class TestResolveConfig:
    def test_with_no_key_configured_the_default_is_the_lab_default(self, runner: ModuleType) -> None:
        assert runner.resolve_config(None) == ("deepseek-v4.1-flash", GO_URL)

    def test_a_deepseek_key_keeps_the_endpoint_and_model_it_always_had(
        self, runner: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_KEY)
        assert runner.resolve_config(None) == ("deepseek-v4-pro", DEEPSEEK_URL)

    def test_an_opencode_key_moves_the_experiment_to_go(
        self, runner: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)
        assert runner.resolve_config(None) == ("deepseek-v4.1-flash", GO_URL)

    def test_the_labs_legacy_id_becomes_the_id_go_serves(
        self, runner: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)
        monkeypatch.setenv("TEMPORAL_LAB_MODEL", "deepseek-flash")
        assert runner.resolve_config(None) == ("deepseek-v4.1-flash", GO_URL)

    def test_a_model_set_in_the_environment_is_read_at_run_time_not_at_import(
        self, runner: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The default used to be frozen at import, before the .env files were
        # read — so a model set only there was silently ignored.
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_KEY)
        monkeypatch.setenv("TEMPORAL_LAB_MODEL", "deepseek-flash")

        assert runner.parse_args(["a prompt"]).model is None
        assert runner.resolve_config(None) == ("deepseek-flash", DEEPSEEK_URL)

    def test_an_explicit_endpoint_outranks_every_key(self, runner: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_KEY)
        monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)
        monkeypatch.setenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")

        assert runner.resolve_config(None) == ("deepseek-v4-pro", "https://api.groq.com/openai/v1")


def fake_sdk(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Replace the SDK's OpenAI with one that records its constructor kwargs and answers."""
    captured: dict[str, Any] = {}

    class Completions:
        @staticmethod
        def create(**kwargs: Any) -> SimpleNamespace:
            captured["create"] = kwargs
            usage = SimpleNamespace(prompt_tokens=321, completion_tokens=65, total_tokens=386)
            message = SimpleNamespace(content="A answer from inside the experience.")
            return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=usage)

    class Spy:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)
            self.chat = SimpleNamespace(completions=Completions())

    import openai

    monkeypatch.setattr(openai, "OpenAI", Spy)
    return captured


class TestInvokeModel:
    def test_the_endpoint_decides_the_key_and_is_told_who_is_calling(
        self, runner: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured = fake_sdk(monkeypatch)
        monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_KEY)

        text, tokens_in, tokens_out = runner.invoke_model(
            [{"role": "user", "content": "What is grief?"}],
            model="deepseek-v4.1-flash",
            base_url=GO_URL,
            substance="lsd",
        )

        assert (text, tokens_in, tokens_out) == ("A answer from inside the experience.", 321, 65)
        assert (captured["base_url"], captured["api_key"]) == (GO_URL, GO_KEY)
        assert captured["default_headers"] == {
            "User-Agent": "altered-states-same-prompt/1.0 (+https://github.com/behole/altered-states)",
            "x-opencode-session": "same-prompt/lsd",
        }
        assert captured["timeout"] == 180.0

    def test_a_deepseek_endpoint_gets_the_deepseek_key_and_none_of_opencodes_headers(
        self, runner: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured = fake_sdk(monkeypatch)
        monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_KEY)

        runner.invoke_model(
            [{"role": "user", "content": "x"}], model="deepseek-v4-pro", base_url=DEEPSEEK_URL, substance="lsd"
        )

        assert (captured["base_url"], captured["api_key"]) == (DEEPSEEK_URL, DEEPSEEK_KEY)
        assert captured["default_headers"] == {}

    def test_without_the_endpoints_key_it_stops_before_building_a_client(
        self, runner: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured = fake_sdk(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_KEY)

        with pytest.raises(RuntimeError, match="OPENCODE_API_KEY"):
            runner.invoke_model([{"role": "user", "content": "x"}], model="beam-contributor", base_url=GO_URL)

        assert captured == {}

    def test_the_base_url_is_resolved_when_not_given(self, runner: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
        captured = fake_sdk(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_KEY)

        runner.invoke_model([{"role": "user", "content": "x"}], model="deepseek-v4-pro", substance="lsd")

        assert captured["base_url"] == DEEPSEEK_URL


class TestTheCompiledFileNamesTheModelThatAnswered:
    def test_the_run_header_carries_the_model_actually_used(self, runner: ModuleType, tmp_path: Path) -> None:
        # The site reads this line to tell captures apart; it used to carry the
        # default whatever answered.
        out = tmp_path / "run.md"
        runner.compile_markdown(
            "What is grief?", [{"substance": "lsd", "intensity": "MEDIUM", "response": "Words."}], out, "hy4-flash"
        )

        header = out.read_text().splitlines()[2]
        assert header.startswith("> Run: ") and header.endswith("| Model: hy4-flash")

    def test_a_dry_run_needs_no_key_and_names_its_endpoint_and_model(
        self, runner: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        argv = [sys.argv[0], "What is grief?", "--dry-run", "--substance", "lsd", "--output", str(tmp_path)]
        monkeypatch.setattr(sys, "argv", argv)

        assert runner.main() == 0

        out = capsys.readouterr().out
        assert "Endpoint: opencode-go (opencode.ai)" in out
        assert "Model: deepseek-v4.1-flash" in out
        compiled = next(tmp_path.glob("*.md")).read_text()
        assert "[DRY-RUN STUB]" in compiled
        assert "| Model: deepseek-v4.1-flash" in compiled.splitlines()[2]

    def test_a_deepseek_setup_names_its_model_in_the_run(
        self, runner: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_KEY)
        argv = [sys.argv[0], "What is grief?", "--dry-run", "--substance", "lsd", "--output", str(tmp_path)]
        monkeypatch.setattr(sys, "argv", argv)

        assert runner.main() == 0

        assert "| Model: deepseek-v4-pro" in next(tmp_path.glob("*.md")).read_text().splitlines()[2]

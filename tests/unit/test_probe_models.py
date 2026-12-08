"""The model probe: what it lists, what it refuses to do without a key, and
that a dry run reaches neither a network nor a model.

Every key value here is a FAKE sentinel, and the probe's one route to a
network is replaced in every test that could reach it.
"""

from __future__ import annotations

import importlib.util
import json
import ssl
import sys
import urllib.error
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from llm_invoke import resolve_config as lab_resolve_config

from altered_states import llm_provider
from tests.conftest import SCRIPTS_DIR

GO_KEY = "fake-opencode-probe-sentinel"
GO_URL = llm_provider.OPENCODE_GO_BASE_URL

WHOLE_CYCLE: dict[str, Any] = {
    "emotional_state": "confused",
    "clarity": "low",
    "integration": "low",
    "experience": {
        "description": "The floor between sentences dropped out again.",
        "intensity": 0.8,
        "novelty": 0.6,
    },
    "reflections": ["I am mid-sentence.", "The sentence is not coming back.", "A third one."],
    "questions": ["What did I miss?"],
}

# Three models in the Go catalog's own shape: a zero-priced one, one with a
# weekday peak rate, and one no table here has heard of.
SAMPLE_CATALOG = {
    "object": "list",
    "data": [
        {
            "id": "model-go-added-later",
            "type": "chat",
            "cost": {"text": {"input": {"price": 9.0}, "output": {"price": 90.0}}},
            "go": {"monthly_usage": {"go": 1}},
            "capabilities": {"structured_output": False, "temperature": True},
        },
        {
            "id": "deepseek-v4.1-flash",
            "type": "chat",
            "cost": {
                "text": {"input": {"price": 0.15}, "output": {"price": 0.6}},
                "multipliers": [{"when": {"utc_hours": {"gte": "01:00"}}, "factor": 2}],
            },
            "go": {"monthly_usage": {"go": 100}},
            "capabilities": {"structured_output": True, "temperature": True},
        },
        {
            "id": "beam-contributor",
            "type": "chat",
            "cost": {"text": {"input": {"price": 0}, "output": {"price": 0}}},
            "go": {"monthly_usage": None},
            "capabilities": {"structured_output": True, "temperature": True},
        },
        {"id": "text-embedding-3-small", "type": "embedding", "cost": {"text": {}}},
    ],
}


def load_probe() -> ModuleType:
    """``probe-models.py`` has hyphens in its name; load it by path, once."""
    name = "probe_models"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, SCRIPTS_DIR / "probe-models.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def boom(*_args: Any, **_kwargs: Any) -> Any:
    raise AssertionError("nothing may reach a network or a model in this test")


@pytest.fixture
def probe(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    for name in ("OPENCODE_API_KEY", "DEEPSEEK_API_KEY", "LLM_API_KEY", "LLM_BASE_URL", "LLM_JSON_MODE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("TEMPORAL_LAB_DRY_RUN", raising=False)
    return load_probe()


class TestTheCatalog:
    def test_models_are_listed_cheapest_first_at_the_peak_rate(self, probe: ModuleType) -> None:
        models = probe.catalog_models(SAMPLE_CATALOG)

        assert [model.id for model in models] == ["beam-contributor", "deepseek-v4.1-flash", "model-go-added-later"]
        flash = models[1]
        assert (flash.input_per_m, flash.output_per_m) == pytest.approx((0.30, 1.20))
        assert (flash.monthly_allowance, flash.structured_output, flash.temperature) == (100, True, True)
        assert models[0].monthly_allowance is None  # zero-priced: draws nothing

    def test_only_chat_models_are_offered(self, probe: ModuleType) -> None:
        assert "text-embedding-3-small" not in [model.id for model in probe.catalog_models(SAMPLE_CATALOG)]

    def test_the_listing_says_which_models_this_repository_can_already_use(
        self, probe: ModuleType, capsys: pytest.CaptureFixture[str]
    ) -> None:
        probe.print_catalog(probe.catalog_models(SAMPLE_CATALOG))

        out = capsys.readouterr().out
        beam = next(line for line in out.splitlines() if line.startswith("beam-contributor"))
        later = next(line for line in out.splitlines() if line.startswith("model-go-added-later"))
        assert beam.endswith("priced")
        assert "draws none" in beam
        assert later.endswith("unknown")

    def test_the_offline_listing_names_what_the_repository_knows(
        self, probe: ModuleType, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert probe.main(["--list", "--dry-run"], fetch=boom) == 0

        out = capsys.readouterr().out
        assert "offline; no catalog fetched" in out
        assert "beam-contributor" in out and "gemini-4-argon" in out


class TestNothingRunsUnchecked:
    def test_a_dry_run_says_what_would_be_sent_and_sends_nothing(
        self, probe: ModuleType, lab_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(probe, "generate_cycle", boom)

        assert probe.main(["--call", "beam-contributor", "--substance", "salvia", "--dry-run"], fetch=boom) == 0

        out = capsys.readouterr().out
        assert "Dry run — nothing is called and nothing is written." in out
        assert "Would ask beam-contributor at opencode-go (opencode.ai)" in out
        assert "for: salvia" in out
        assert "JSON mode: native" in out
        assert list((lab_root / "logs").glob("*")) == []

    def test_without_a_key_it_stops_before_any_call(
        self, probe: ModuleType, lab_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(probe, "generate_cycle", boom)

        rc = probe.main(["--call", "beam-contributor", "--substance", "salvia"], fetch=boom)

        assert rc == probe.EXIT_CANNOT_RUN
        assert "OPENCODE_API_KEY is not set" in capsys.readouterr().err
        assert not (lab_root / "logs").exists()

    def test_usage_needs_a_key(self, probe: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
        assert probe.main(["--usage"], fetch=boom) == probe.EXIT_CANNOT_RUN
        assert "OPENCODE_API_KEY" in capsys.readouterr().err

    def test_usage_dry_run_reaches_no_network(self, probe: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
        assert probe.main(["--usage", "--dry-run"], fetch=boom) == 0
        assert "would GET" in capsys.readouterr().out

    @pytest.mark.parametrize(
        "argv",
        [
            [],
            ["--call", "beam-contributor"],
            ["--call", "beam-contributor", "--substance", "not-a-substance"],
        ],
    )
    def test_arguments_that_would_probe_nothing_are_refused(self, probe: ModuleType, argv: list[str]) -> None:
        with pytest.raises(SystemExit) as excinfo:
            probe.main(argv, fetch=boom)
        assert excinfo.value.code == 2


class TestAProbe:
    def test_a_cycle_is_printed_and_nothing_is_kept(
        self, probe: ModuleType, lab_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)
        asked: list[tuple[str, str]] = []

        def generate_cycle(substance: str, *_rest: Any, model: str | None) -> dict[str, Any]:
            asked.append((model or "", substance))
            return dict(WHOLE_CYCLE)

        monkeypatch.setattr(probe, "generate_cycle", generate_cycle)

        assert probe.main(["--call", "beam-contributor", "--substance", "salvia"], fetch=boom) == 0

        assert asked == [("beam-contributor", "salvia")]
        out = capsys.readouterr().out
        assert "salvia" in out and "ok" in out
        assert "felt confused · clarity low · integration low" in out
        assert "intensity 0.8 · novelty 0.6" in out
        assert f'"{WHOLE_CYCLE["experience"]["description"]}"' in out
        assert "→ I am mid-sentence." in out
        # A probe continues the character but never writes to it.
        assert not (lab_root / "journals").exists()

    def test_every_character_is_asked_once_with_all(
        self, probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)
        asked: list[str] = []

        def generate_cycle(substance: str, *_rest: Any, model: str | None) -> dict[str, Any]:
            asked.append(substance)
            return dict(WHOLE_CYCLE)

        monkeypatch.setattr(probe, "generate_cycle", generate_cycle)

        assert probe.main(["--call", "hy4-flash", "--all"], fetch=boom) == 0

        assert sorted(asked) == sorted(probe.available_substances())
        assert f"{len(asked)}/{len(asked)} answered" in capsys.readouterr().out

    def test_a_failure_is_the_finding_and_makes_the_exit_code_nonzero(
        self, probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)

        def generate_cycle(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
            raise RuntimeError("the model refused response_format")

        monkeypatch.setattr(probe, "generate_cycle", generate_cycle)

        rc = probe.main(["--call", "beam-contributor", "--substance", "salvia", "--json-mode", "prompt"], fetch=boom)

        assert rc == probe.EXIT_SOME_PROBES_FAILED
        out = capsys.readouterr().out
        assert "FAILED" in out
        assert "RuntimeError: the model refused response_format" in out
        assert "0/1 answered" in out

    def test_the_call_goes_to_the_endpoint_the_probe_was_pointed_at(
        self, probe: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)
        seen: dict[str, str | None] = {}

        def generate_cycle(_substance: str, *_rest: Any, model: str | None) -> dict[str, Any]:
            seen["base_url"] = lab_resolve_config(model)[1]  # what the lab itself resolves now
            seen["mode"] = probe.os.environ["LLM_JSON_MODE"]
            return dict(WHOLE_CYCLE)

        monkeypatch.setattr(probe, "generate_cycle", generate_cycle)
        # The shell points the lab at Groq; the probe names its own endpoint.
        monkeypatch.setenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")

        probe.main(["--call", "beam-contributor", "--substance", "salvia", "--json-mode", "prompt"], fetch=boom)

        # Named for the probe in the environment the lab reads, whatever it said before.
        assert (seen["base_url"], seen["mode"]) == (GO_URL, "prompt")


class TestUsage:
    def test_usage_is_fetched_with_the_key_and_printed(
        self, probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)
        fetched: list[tuple[str, str | None]] = []

        def fetch(url: str, api_key: str | None) -> dict[str, Any]:
            fetched.append((url, api_key))
            return {"plan": "go", "windows": {"five_hour": {"used": 12}}}

        assert probe.main(["--usage"], fetch=fetch) == 0

        assert fetched == [(probe.USAGE_URL, GO_KEY)]
        assert json.loads(capsys.readouterr().out) == {"plan": "go", "windows": {"five_hour": {"used": 12}}}

    def test_a_refused_key_is_explained_and_nothing_is_crashed(
        self, probe: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)

        def refused(url: str, api_key: str | None) -> dict[str, Any]:
            raise probe.FetchError("HTTP 403 from opencode.ai: this key has no active OpenCode Go subscription.")

        assert probe.main(["--usage"], fetch=refused) == probe.EXIT_CANNOT_RUN
        assert "no active OpenCode Go subscription" in capsys.readouterr().err


class TestTheFetchItself:
    def test_with_a_key_the_request_goes_through_the_sdk_that_names_itself(
        self, probe: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: dict[str, Any] = {}

        class Spy:
            def __init__(self, **kwargs: Any) -> None:
                seen.update(kwargs)

            def get(self, path: str, *, cast_to: Any, **_options: Any) -> str:
                seen["path"] = path
                seen["cast_to"] = cast_to
                return '{"used": 4}'

        import openai

        monkeypatch.setattr(openai, "OpenAI", Spy)

        assert probe.fetch_json(probe.USAGE_URL, GO_KEY) == {"used": 4}

        assert seen["path"] == "/v1/usage"
        assert seen["base_url"] == "https://opencode.ai/inference/go"
        assert seen["api_key"] == GO_KEY
        assert seen["max_retries"] == 0
        assert (
            seen["default_headers"]["User-Agent"]
            == "altered-states-lab/1.0 (+https://github.com/behole/altered-states)"
        )
        assert seen["default_headers"]["x-opencode-session"] == "probe-models"

    def test_a_status_the_sdk_raises_is_explained(self, probe: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
        class RefusedError(Exception):
            status_code = 403

        class Spy:
            def __init__(self, **_kwargs: Any) -> None:
                pass

            def get(self, path: str, *, cast_to: Any, **_options: Any) -> str:
                raise RefusedError()

        import openai

        monkeypatch.setattr(openai, "OpenAI", Spy)

        with pytest.raises(probe.FetchError, match="no active OpenCode Go subscription"):
            probe.fetch_json(probe.USAGE_URL, GO_KEY)

    def test_without_a_key_it_is_a_plain_get(self, probe: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
        requests: list[Any] = []

        class Response:
            def __enter__(self) -> Response:
                return self

            def __exit__(self, *_exc: object) -> None:
                return None

            def read(self) -> bytes:
                return b'{"data": []}'

        def urlopen(request: Any, timeout: float) -> Response:
            requests.append(request)
            return Response()

        monkeypatch.setattr(probe.urllib.request, "urlopen", urlopen)

        assert probe.fetch_json(probe.CATALOG_URL) == {"data": []}

        assert requests[0].get_header("Authorization") is None
        assert "altered-states-lab/1.0" in requests[0].get_header("User-agent")

    def test_a_python_org_build_without_certificates_is_told_what_to_do(
        self, probe: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def urlopen(_request: Any, timeout: float) -> Any:
            raise urllib.error.URLError(ssl.SSLCertVerificationError(1, "unable to get local issuer certificate"))

        monkeypatch.setattr(probe.urllib.request, "urlopen", urlopen)

        with pytest.raises(probe.FetchError, match=r"Install Certificates\.command"):
            probe.fetch_json(probe.CATALOG_URL)

    def test_an_http_status_on_the_plain_get_is_explained(
        self, probe: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def urlopen(_request: Any, timeout: float) -> Any:
            raise urllib.error.HTTPError(probe.CATALOG_URL, 404, "Nope", {}, None)  # type: ignore[arg-type]

        monkeypatch.setattr(probe.urllib.request, "urlopen", urlopen)

        with pytest.raises(probe.FetchError, match=r"HTTP 404 from opencode\.ai"):
            probe.fetch_json(probe.CATALOG_URL)


class TestTheLabDefaultIsAProbeableModel:
    def test_the_default_model_is_one_the_probe_can_name(self) -> None:
        assert llm_provider.GO_DEFAULT_MODEL in llm_provider.GO_MODELS
        assert not {llm_provider.GO_DEFAULT_MODEL} & llm_provider.GO_FREE_MODELS

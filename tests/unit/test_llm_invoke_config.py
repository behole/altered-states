"""Key/endpoint resolution priorities for the temporal-lab call surface.

These are sentinel tests: every key value below is FAKE and non-secret; no
test reads the real repo-root `.env`. They pin the contract that an ambient
OPENROUTER_API_KEY must never silently reroute the lab away from the provider
it is configured for (VAL-EVAL-008), that an explicit LLM_BASE_URL still wins,
that OpenCode Go becomes the endpoint when — and only when — its key is
configured, and that keys load from the root `.env` convention with secrets
redacted in logs (VAL-EVAL-009).
"""

from __future__ import annotations

import builtins
import json
import os
import sys
import time
import types
from typing import Any, ClassVar

import pytest

# FAKE, non-secret sentinel values. Shaped like real keys so the redaction
# rules are exercised, never an actual credential. The OpenCode one has no
# known prefix: OpenCode documents none, so it is shaped like nothing.
DEEPSEEK_SENTINEL = "sk-fake-deepseek-test-value"
OPENROUTER_SENTINEL = "sk-or-fake-openrouter-test-value"
OPENCODE_SENTINEL = "fake-opencode-go-test-value"

DEEPSEEK_URL = "https://api.deepseek.com/v1"
OPENROUTER_URL = "https://openrouter.ai/api/v1"
GO_URL = "https://opencode.ai/inference/go/openai/v1"

# What OpenCode Go is told on a call: this client's own name, and the character.
GO_HEADERS = {
    "User-Agent": "altered-states-lab/1.0 (+https://github.com/behole/altered-states)",
    "x-opencode-session": "temporal-lab/salvia",
}

# A whole cycle, as the lab's model is asked to return it.
WHOLE_CYCLE = {
    "emotional_state": "curious",
    "clarity": "moderate",
    "integration": "low",
    "experience": {"description": "A complete description of one cycle.", "intensity": 0.5, "novelty": 0.5},
    "reflections": ["one", "two"],
    "questions": ["why?"],
}

import llm_invoke  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_real_env_paths(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point both real .env paths at nonexistent tmp files for every test.

    Importing llm_invoke runs its import-time _load_dotenv(), which loads the
    real repo-root `.env` into the process env; this fixture neutralizes that
    for anything that re-loads during a test, and no assertions ever read the
    real key value.
    """
    monkeypatch.setattr(llm_invoke, "ROOT_ENV_PATH", tmp_path / "does-not-exist.env")
    monkeypatch.setattr(llm_invoke, "LOCAL_ENV_PATH", tmp_path / "does-not-exist-local.env")


@pytest.fixture
def fake_openai(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Replace the openai SDK with a stub that records constructor kwargs."""

    class RecordingOpenAI:
        kwargs: ClassVar[dict[str, Any]] = {}

        def __init__(self, **kwargs: Any) -> None:
            RecordingOpenAI.kwargs = kwargs
            self.api_key = kwargs.get("api_key")
            self.base_url = kwargs.get("base_url")

    stub = types.ModuleType("openai")
    stub.OpenAI = RecordingOpenAI  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "openai", stub)
    return RecordingOpenAI


def _clear_llm_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "DEEPSEEK_API_KEY",
        "OPENROUTER_API_KEY",
        "OPENCODE_API_KEY",
        "ANTHROPIC_API_KEY",
        "LLM_API_KEY",
        "LLM_BASE_URL",
        "LLM_MODEL",
        "LLM_JSON_MODE",
        "TEMPORAL_LAB_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)


class TestDeepSeekBeatsAmbientOpenRouter:
    """The ambient-OpenRouter trap: a stray OPENROUTER_API_KEY must lose."""

    def test_default_base_url_is_deepseek_with_polluted_ambient_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)
        monkeypatch.setenv("OPENROUTER_API_KEY", OPENROUTER_SENTINEL)
        monkeypatch.delenv("LLM_BASE_URL", raising=False)
        monkeypatch.delenv("LLM_API_KEY", raising=False)
        monkeypatch.delenv("LLM_MODEL", raising=False)

        assert llm_invoke._default_base_url("deepseek-v4-pro") == DEEPSEEK_URL
        assert llm_invoke._default_base_url("deepseek-chat") == DEEPSEEK_URL

    def test_resolve_config_yields_deepseek_base_url_with_polluted_ambient_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)
        monkeypatch.setenv("OPENROUTER_API_KEY", OPENROUTER_SENTINEL)
        monkeypatch.delenv("LLM_MODEL", raising=False)

        _, base_url, _ = llm_invoke.resolve_config(None)
        assert base_url == DEEPSEEK_URL
        assert base_url != OPENROUTER_URL

    def test_client_api_key_resolves_to_the_deepseek_env_var(
        self, monkeypatch: pytest.MonkeyPatch, fake_openai: Any
    ) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)
        monkeypatch.setenv("OPENROUTER_API_KEY", OPENROUTER_SENTINEL)

        client = llm_invoke._make_client(DEEPSEEK_URL)
        # Asserted against the recorded constructor kwargs — the real key
        # value is never read or printed by this test.
        assert fake_openai.kwargs["api_key"] == DEEPSEEK_SENTINEL
        assert fake_openai.kwargs["base_url"] == DEEPSEEK_URL
        assert client.api_key == DEEPSEEK_SENTINEL

    def test_missing_keys_raise_an_actionable_error(self, monkeypatch: pytest.MonkeyPatch, fake_openai: type) -> None:
        _clear_llm_env(monkeypatch)
        with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
            llm_invoke._make_client(DEEPSEEK_URL)


class TestAnExplicitEndpointWins:
    """LLM_BASE_URL is a deliberate override and outranks every default. The
    key that goes with it is still the endpoint's own: LLM_API_KEY is for
    endpoints that are none of the known providers, and is never sent to one
    of them, whichever variable it was meant to be."""

    def test_explicit_base_url_beats_deepseek_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)
        monkeypatch.setenv("OPENROUTER_API_KEY", OPENROUTER_SENTINEL)
        monkeypatch.setenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")

        _, base_url, _ = llm_invoke.resolve_config(None)
        assert base_url == "https://api.groq.com/openai/v1"

    def test_an_explicit_key_is_never_sent_to_a_known_provider(
        self, monkeypatch: pytest.MonkeyPatch, fake_openai: Any
    ) -> None:
        # It used to win outright, so a key left over from a custom-endpoint
        # run rode to DeepSeek with it: a credential given away. A known
        # provider is sent its own key and nothing else.
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)
        monkeypatch.setenv("LLM_API_KEY", "gsk-fake-left-over-from-groq")

        llm_invoke._make_client(DEEPSEEK_URL)
        assert fake_openai.kwargs["api_key"] == DEEPSEEK_SENTINEL

    def test_an_explicit_key_is_sent_to_a_custom_endpoint_alone(
        self, monkeypatch: pytest.MonkeyPatch, fake_openai: Any
    ) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)
        monkeypatch.setenv("LLM_API_KEY", "gsk-fake-explicit-override")

        llm_invoke._make_client("https://api.groq.com/openai/v1")
        assert fake_openai.kwargs["api_key"] == "gsk-fake-explicit-override"


class TestAKeyGoesOnlyToItsOwnProvider:
    """The endpoint decides which key is read. Ranking the variables by name
    sent the DeepSeek key to OpenRouter whenever both keys were set and
    LLM_BASE_URL named OpenRouter: a credential given away."""

    def test_an_openrouter_endpoint_never_receives_the_deepseek_key(
        self, monkeypatch: pytest.MonkeyPatch, fake_openai: Any
    ) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)
        monkeypatch.setenv("OPENROUTER_API_KEY", OPENROUTER_SENTINEL)

        llm_invoke._make_client(OPENROUTER_URL)

        assert fake_openai.kwargs["api_key"] == OPENROUTER_SENTINEL

    def test_a_deepseek_endpoint_without_a_deepseek_key_refuses_rather_than_borrows(
        self, monkeypatch: pytest.MonkeyPatch, fake_openai: type
    ) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("OPENROUTER_API_KEY", OPENROUTER_SENTINEL)

        with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
            llm_invoke._make_client(DEEPSEEK_URL)

    def test_another_endpoint_takes_only_an_explicit_key(
        self, monkeypatch: pytest.MonkeyPatch, fake_openai: Any
    ) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)
        groq = "https://api.groq.com/openai/v1"

        with pytest.raises(RuntimeError, match="LLM_API_KEY"):
            llm_invoke._make_client(groq)

        monkeypatch.setenv("LLM_API_KEY", "gsk-fake-explicit-override")
        llm_invoke._make_client(groq)
        assert fake_openai.kwargs["api_key"] == "gsk-fake-explicit-override"

    def test_a_host_that_merely_contains_the_providers_name_is_not_that_provider(
        self, monkeypatch: pytest.MonkeyPatch, fake_openai: type
    ) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)

        with pytest.raises(RuntimeError, match="LLM_API_KEY"):
            llm_invoke._make_client("https://api.deepseek.com.example.org/v1")


class TestDocumentedFallback:
    """Without a DeepSeek key the documented OpenRouter fallback still works."""

    def test_openrouter_key_alone_resolves_openrouter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("OPENROUTER_API_KEY", OPENROUTER_SENTINEL)
        _, base_url, _ = llm_invoke.resolve_config(None)
        assert base_url == OPENROUTER_URL


class TestRootEnvIsTheSharedKeySource:
    """VAL-EVAL-009: root `.env` wins; secrets stay redacted in log output."""

    def test_key_loads_from_root_env_when_local_is_absent(self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(llm_invoke, "ROOT_ENV_PATH", tmp_path / ".env")
        monkeypatch.setattr(llm_invoke, "LOCAL_ENV_PATH", tmp_path / "does-not-exist" / ".env")
        _clear_llm_env(monkeypatch)
        (tmp_path / ".env").write_text(f"DEEPSEEK_API_KEY={DEEPSEEK_SENTINEL}\n")

        llm_invoke._load_dotenv()
        assert os.environ["DEEPSEEK_API_KEY"] == DEEPSEEK_SENTINEL

    def test_root_env_beats_experiment_local_env(self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(llm_invoke, "ROOT_ENV_PATH", tmp_path / "root.env")
        monkeypatch.setattr(llm_invoke, "LOCAL_ENV_PATH", tmp_path / "local.env")
        _clear_llm_env(monkeypatch)
        (tmp_path / "root.env").write_text(f"DEEPSEEK_API_KEY={DEEPSEEK_SENTINEL}\n")
        (tmp_path / "local.env").write_text("DEEPSEEK_API_KEY=sk-fake-local-should-lose\n")

        llm_invoke._load_dotenv()
        assert os.environ["DEEPSEEK_API_KEY"] == DEEPSEEK_SENTINEL

    def test_local_env_fallback_used_when_root_env_absent(self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(llm_invoke, "ROOT_ENV_PATH", tmp_path / "does-not-exist.env")
        monkeypatch.setattr(llm_invoke, "LOCAL_ENV_PATH", tmp_path / ".env")
        _clear_llm_env(monkeypatch)
        (tmp_path / ".env").write_text(f"DEEPSEEK_API_KEY={DEEPSEEK_SENTINEL}\n")

        llm_invoke._load_dotenv()
        assert os.environ["DEEPSEEK_API_KEY"] == DEEPSEEK_SENTINEL

    def test_log_records_redact_the_key_sentinel(self, lab_root: Any) -> None:
        # A CallRecord whose message contains an sk- shaped secret must carry
        # it redacted into the JSON-lines log it writes.
        try:
            from logger import CallRecord, log_call

            log_call(CallRecord("psilocybin", "deepseek-chat", 10, 10, 0.0, "ok", f"trace {DEEPSEEK_SENTINEL}"))
            log_files = list((lab_root / "logs").glob("????-??-??.log"))
            assert log_files, "log file was not written"
            for line in log_files[0].read_text().splitlines():
                assert DEEPSEEK_SENTINEL not in line, line
        finally:
            # _load_dotenv bypasses monkeypatch's os.environ undo; keep fake
            # sentinels from leaking into the rest of the suite.
            for var in ("DEEPSEEK_API_KEY", "OPENROUTER_API_KEY", "OPENCODE_API_KEY", "LLM_API_KEY", "LLM_BASE_URL"):
                os.environ.pop(var, None)


class TestOpenCodeGoIsTheEndpointWhenItsKeyIsConfigured:
    """Adding an OpenCode Go key moves the lab there; nothing else does."""

    def test_the_go_key_alone_resolves_go_and_its_default_model(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)

        assert llm_invoke.resolve_config(None) == ("deepseek-v4.1-flash", GO_URL, "native")

    def test_the_go_key_outranks_the_legacy_keys(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)
        monkeypatch.setenv("OPENROUTER_API_KEY", OPENROUTER_SENTINEL)
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)

        assert llm_invoke.resolve_config(None)[1] == GO_URL

    def test_a_deepseek_only_setup_is_exactly_as_it_was(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The cron clone runs this way until its key is added: no move, no
        # renamed model, no surprise.
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)
        monkeypatch.setenv("TEMPORAL_LAB_MODEL", "deepseek-flash")

        assert llm_invoke.resolve_config(None) == ("deepseek-flash", DEEPSEEK_URL, "native")

    def test_the_legacy_flash_id_becomes_the_id_go_serves(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)
        monkeypatch.setenv("TEMPORAL_LAB_MODEL", "deepseek-flash")

        assert llm_invoke.resolve_config(None) == ("deepseek-v4.1-flash", GO_URL, "native")

    def test_a_model_named_for_go_is_asked_for_as_named(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)
        monkeypatch.setenv("TEMPORAL_LAB_MODEL", "beam-contributor")

        assert llm_invoke.resolve_config(None) == ("beam-contributor", GO_URL, "native")

    def test_an_explicit_endpoint_outranks_the_go_key_and_keeps_its_own_key(
        self, monkeypatch: pytest.MonkeyPatch, fake_openai: type
    ) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)
        monkeypatch.setenv("LLM_BASE_URL", DEEPSEEK_URL)

        assert llm_invoke.resolve_config(None)[1] == DEEPSEEK_URL
        # The Go key is not sent to DeepSeek in place of a DeepSeek one.
        with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
            llm_invoke._make_client(DEEPSEEK_URL)

    def test_the_go_key_is_never_borrowed_by_another_provider(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)

        with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
            llm_invoke._make_client(OPENROUTER_URL)

    def test_with_no_key_at_all_the_default_is_go_so_the_error_names_its_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _clear_llm_env(monkeypatch)

        assert llm_invoke.resolve_config(None)[1] == GO_URL
        with pytest.raises(RuntimeError, match="OPENCODE_API_KEY"):
            llm_invoke._make_client(GO_URL)

    def test_the_go_key_goes_to_go(self, monkeypatch: pytest.MonkeyPatch, fake_openai: Any) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)

        llm_invoke._make_client(GO_URL, "salvia")
        assert fake_openai.kwargs["api_key"] == OPENCODE_SENTINEL
        assert fake_openai.kwargs["base_url"] == GO_URL


class TestOpenCodeGoClientHeaders:
    """Go serves a client that is not OpenCode itself only when it names
    itself (User-Agent) and says which conversation it is speaking for
    (x-opencode-session). One conversation per character."""

    def test_go_is_told_who_is_calling_and_for_which_character(
        self, monkeypatch: pytest.MonkeyPatch, fake_openai: Any
    ) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)

        llm_invoke._make_client(GO_URL, "salvia")

        assert fake_openai.kwargs["default_headers"] == GO_HEADERS

    def test_each_character_is_a_conversation_of_its_own(
        self, monkeypatch: pytest.MonkeyPatch, fake_openai: Any
    ) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)

        llm_invoke._make_client(GO_URL, "lsd")

        assert fake_openai.kwargs["default_headers"]["x-opencode-session"] == "temporal-lab/lsd"

    def test_no_other_provider_is_sent_opencodes_headers(
        self, monkeypatch: pytest.MonkeyPatch, fake_openai: Any
    ) -> None:
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)

        llm_invoke._make_client(DEEPSEEK_URL, "salvia")
        assert fake_openai.kwargs["default_headers"] == {}

    def test_no_request_may_hang_longer_than_the_timeout(
        self, monkeypatch: pytest.MonkeyPatch, fake_openai: Any
    ) -> None:
        # One call held a cron dispatch for 45 minutes under the SDK's 600 s
        # default; the lab's own p95 is nine seconds.
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)

        llm_invoke._make_client(GO_URL, "salvia")
        go_timeout = fake_openai.kwargs["timeout"]
        llm_invoke._make_client(DEEPSEEK_URL, "salvia")

        assert go_timeout == fake_openai.kwargs["timeout"] == 180.0

    def test_a_cycle_speaks_for_the_character_it_generates(
        self, lab_root: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import characters

        spoken_for: list[str | None] = []

        def client_for(_base_url: str, substance: str | None = None) -> Any:
            spoken_for.append(substance)
            usage = types.SimpleNamespace(prompt_tokens=1, completion_tokens=1, total_tokens=2)
            message = types.SimpleNamespace(content=json.dumps(WHOLE_CYCLE))
            answer = types.SimpleNamespace(
                choices=[types.SimpleNamespace(message=message, finish_reason="stop")], usage=usage
            )
            return types.SimpleNamespace(
                chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=lambda **_: answer))
            )

        _clear_llm_env(monkeypatch)
        monkeypatch.setattr(llm_invoke, "_make_client", client_for)
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)
        monkeypatch.setenv("TEMPORAL_LAB_MODEL", "deepseek-flash")

        llm_invoke.generate_cycle("salvia", characters.substance_characteristics("salvia"), {"cycle_count": 0}, [])

        assert spoken_for == ["salvia"]
        # The ledger records the id that was actually asked for.
        ledger = (lab_root / "logs" / "cost-ledger.csv").read_text().splitlines()
        assert ledger[1].split(",")[2] == "deepseek-v4.1-flash"

    def test_the_real_sdk_sends_this_clients_user_agent_not_its_own(self, monkeypatch: pytest.MonkeyPatch) -> None:
        pytest.importorskip("openai")
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)

        client = llm_invoke._make_client(GO_URL, "salvia")

        # What the SDK will put on the wire: its own "OpenAI/Python" agent is
        # replaced, the session rides along, and no request outlives 180 s.
        assert client.default_headers["User-Agent"] == GO_HEADERS["User-Agent"]
        assert client.default_headers["x-opencode-session"] == "temporal-lab/salvia"
        assert client.timeout == 180.0


class TestARefusedRequestIsNotRetried:
    """A wrong key, or a plan the model is not on, is refused the same way
    every time. It used to be asked three times per character, on every
    character, on every cron tick."""

    @staticmethod
    def _refusing(status_code: int) -> Any:
        class RefusedError(Exception):
            def __init__(self) -> None:
                super().__init__(f"refused: {status_code}")
                self.status_code = status_code

        calls: list[int] = []
        usage = types.SimpleNamespace(prompt_tokens=1, completion_tokens=1, total_tokens=2)

        def create(**_kwargs: Any) -> Any:
            calls.append(status_code)
            message = types.SimpleNamespace(content=json.dumps(WHOLE_CYCLE))
            return types.SimpleNamespace(
                choices=[types.SimpleNamespace(message=message, finish_reason="stop")], usage=usage
            )

        def fail(**_kwargs: Any) -> Any:
            calls.append(status_code)
            raise RefusedError()

        return types.SimpleNamespace(calls=calls, create=create, fail=fail)

    @pytest.mark.parametrize("status_code", [401, 403])
    def test_a_refused_key_is_asked_about_once(
        self, lab_root: Any, monkeypatch: pytest.MonkeyPatch, status_code: int
    ) -> None:
        import characters

        refusing = self._refusing(status_code)
        client = types.SimpleNamespace(
            chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=refusing.fail))
        )
        monkeypatch.setattr(llm_invoke, "_make_client", lambda _base_url, _substance=None: client)
        # No retry sleeps in a test, and none should be reached.
        _clear_llm_env(monkeypatch)
        monkeypatch.setattr(llm_invoke, "time", types.SimpleNamespace(sleep=lambda _s: None, time=time.time))
        monkeypatch.setenv("OPENCODE_API_KEY", OPENCODE_SENTINEL)
        monkeypatch.setenv("TEMPORAL_LAB_MODEL", "deepseek-flash")

        with pytest.raises(Exception, match=f"refused: {status_code}"):
            llm_invoke.generate_cycle("salvia", characters.substance_characteristics("salvia"), {"cycle_count": 0}, [])

        assert refusing.calls == [status_code]
        ledger = (lab_root / "logs" / "cost-ledger.csv").read_text().splitlines()
        assert [line.split(",")[2:7] for line in ledger[1:]] == [["deepseek-v4.1-flash", "0", "0", "0.0", "api-error"]]

    def test_any_other_refusal_is_still_retried(self, lab_root: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        # A 400 is how some endpoints answer a parameter they do not take:
        # the lab drops it and asks again, which a refused key never fixes.
        import characters

        refusing = self._refusing(400)
        client = types.SimpleNamespace(
            chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=refusing.fail))
        )
        monkeypatch.setattr(llm_invoke, "_make_client", lambda _base_url, _substance=None: client)
        _clear_llm_env(monkeypatch)
        monkeypatch.setattr(llm_invoke, "time", types.SimpleNamespace(sleep=lambda _s: None, time=time.time))
        monkeypatch.setenv("DEEPSEEK_API_KEY", DEEPSEEK_SENTINEL)

        with pytest.raises(Exception, match="refused: 400"):
            llm_invoke.generate_cycle("salvia", characters.substance_characteristics("salvia"), {"cycle_count": 0}, [])

        assert refusing.calls == [400, 400, 400]


class TestStdlibLoaderWithoutPythonDotenv:
    """CI parity: the loader must work with python-dotenv absent (PR #8)."""

    @staticmethod
    def _forbid_dotenv_import(monkeypatch: pytest.MonkeyPatch) -> None:
        """Make any `import dotenv` / `from dotenv import ...` raise ImportError."""

        real_import = builtins.__import__

        def _no_dotenv(name: str, *args: Any, **kwargs: Any) -> Any:
            if name == "dotenv" or name.startswith("dotenv."):
                raise ImportError("No module named 'dotenv' (simulated CI environment)")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _no_dotenv)

    def test_no_dotenv_import_anywhere_in_llm_invoke(self) -> None:
        with open(llm_invoke.__file__) as f:
            source = f.read()
        assert "import dotenv" not in source
        assert "from dotenv" not in source

    def test_loader_sets_sentinel_without_python_dotenv(self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        self._forbid_dotenv_import(monkeypatch)
        monkeypatch.setattr(llm_invoke, "ROOT_ENV_PATH", tmp_path / ".env")
        monkeypatch.setattr(llm_invoke, "LOCAL_ENV_PATH", tmp_path / "does-not-exist.env")
        _clear_llm_env(monkeypatch)
        (tmp_path / ".env").write_text(f"DEEPSEEK_API_KEY={DEEPSEEK_SENTINEL}\n")

        llm_invoke._load_dotenv()
        assert os.environ["DEEPSEEK_API_KEY"] == DEEPSEEK_SENTINEL

    def test_file_value_beats_ambient_env(self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        self._forbid_dotenv_import(monkeypatch)
        monkeypatch.setattr(llm_invoke, "ROOT_ENV_PATH", tmp_path / ".env")
        monkeypatch.setattr(llm_invoke, "LOCAL_ENV_PATH", tmp_path / "does-not-exist.env")
        _clear_llm_env(monkeypatch)
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-fake-ambient-shell-value")
        (tmp_path / ".env").write_text(f"DEEPSEEK_API_KEY={DEEPSEEK_SENTINEL}\n")

        llm_invoke._load_dotenv()
        assert os.environ["DEEPSEEK_API_KEY"] == DEEPSEEK_SENTINEL

    def test_root_preferred_when_both_files_exist(self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        self._forbid_dotenv_import(monkeypatch)
        monkeypatch.setattr(llm_invoke, "ROOT_ENV_PATH", tmp_path / "root.env")
        monkeypatch.setattr(llm_invoke, "LOCAL_ENV_PATH", tmp_path / "local.env")
        _clear_llm_env(monkeypatch)
        (tmp_path / "root.env").write_text("DEEPSEEK_API_KEY=sk-fake-from-root\n")
        (tmp_path / "local.env").write_text("DEEPSEEK_API_KEY=sk-fake-from-local\nLLM_MODEL=root-only-model\n")

        llm_invoke._load_dotenv()
        assert os.environ["DEEPSEEK_API_KEY"] == "sk-fake-from-root"
        # The losing local file contributes nothing once the root file wins.
        assert "root-only-model" not in os.environ

    def test_comments_quoted_values_and_blank_lines(self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        self._forbid_dotenv_import(monkeypatch)
        monkeypatch.setattr(llm_invoke, "ROOT_ENV_PATH", tmp_path / ".env")
        monkeypatch.setattr(llm_invoke, "LOCAL_ENV_PATH", tmp_path / "does-not-exist.env")
        for var in ("FAKE_UNQUOTED", "FAKE_DOUBLE", "FAKE_SINGLE", "FAKE_STRIPPED"):
            monkeypatch.delenv(var, raising=False)
        (tmp_path / ".env").write_text(
            "# a full-line comment\n"
            "\n"
            "   # an indented comment\n"
            "FAKE_UNQUOTED=plain-value\n"
            'FAKE_DOUBLE="quoted double"\n'
            "FAKE_SINGLE='quoted single'\n"
            "FAKE_STRIPPED=  spaced  \n"
        )

        llm_invoke._load_dotenv()
        assert os.environ["FAKE_UNQUOTED"] == "plain-value"
        assert os.environ["FAKE_DOUBLE"] == "quoted double"
        assert os.environ["FAKE_SINGLE"] == "quoted single"
        assert os.environ["FAKE_STRIPPED"] == "spaced"


class TestNoAnthropicRuntimePath:
    """No Anthropic import is reachable from this surface."""

    def test_no_anthropic_reference_in_llm_invoke(self) -> None:
        with open(llm_invoke.__file__) as f:
            source = f.read()
        assert "anthropic" not in source.lower()

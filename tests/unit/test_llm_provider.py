"""The provider rules every model-calling surface shares.

Which endpoint a call goes to, which key belongs to it, and what OpenCode Go
requires of a client that is not OpenCode itself. Every key value here is a
FAKE sentinel; no test reads a real ``.env``.
"""

from __future__ import annotations

import builtins
import sys
from typing import Any

import pytest

from altered_states import llm_provider

GO_URL = llm_provider.OPENCODE_GO_BASE_URL
DEEPSEEK_URL = llm_provider.DEEPSEEK_BASE_URL
OPENROUTER_URL = llm_provider.OPENROUTER_BASE_URL
GROQ_URL = "https://api.groq.com/openai/v1"

# FAKE, non-secret sentinels, one per provider.
GO_KEY = "fake-opencode-go-sentinel"
DEEPSEEK_KEY = "fake-deepseek-sentinel"
OPENROUTER_KEY = "fake-openrouter-sentinel"
CUSTOM_KEY = "fake-custom-endpoint-sentinel"

ALL_KEYS = {
    "OPENCODE_API_KEY": GO_KEY,
    "DEEPSEEK_API_KEY": DEEPSEEK_KEY,
    "OPENROUTER_API_KEY": OPENROUTER_KEY,
    "LLM_API_KEY": CUSTOM_KEY,
}

APP = "altered-states-lab/1.0"


class TestProviderByHostname:
    def test_each_known_endpoint_is_its_provider(self) -> None:
        assert llm_provider.provider_for(GO_URL).name == "opencode-go"
        assert llm_provider.provider_for(DEEPSEEK_URL).name == "deepseek"
        assert llm_provider.provider_for(OPENROUTER_URL).name == "openrouter"

    def test_another_path_on_a_providers_host_is_still_that_provider(self) -> None:
        # OpenCode's metered endpoint carries the same key as its Go one.
        provider = llm_provider.provider_for("https://opencode.ai/inference/openai/v1")
        assert provider.name == "opencode-go"
        assert provider.key_var == "OPENCODE_API_KEY"

    @pytest.mark.parametrize("base_url", [GROQ_URL, "http://localhost:1234/v1", "https://api.groq.com/openai/v1"])
    def test_any_other_endpoint_is_custom_and_keeps_its_url(self, base_url: str) -> None:
        provider = llm_provider.provider_for(base_url)
        assert provider.name == "custom"
        assert provider.base_url == base_url
        assert provider.key_var == "LLM_API_KEY"

    def test_a_host_that_merely_contains_a_providers_name_is_not_that_provider(self) -> None:
        provider = llm_provider.provider_for("https://api.deepseek.com.example.org/v1")
        assert provider.name == "custom"
        assert provider.key_var == "LLM_API_KEY"


class TestAKeyGoesOnlyToItsOwnProvider:
    def test_with_every_key_set_each_endpoint_gets_its_own(self) -> None:
        assert llm_provider.api_key(GO_URL, ALL_KEYS) == GO_KEY
        assert llm_provider.api_key(DEEPSEEK_URL, ALL_KEYS) == DEEPSEEK_KEY
        assert llm_provider.api_key(OPENROUTER_URL, ALL_KEYS) == OPENROUTER_KEY
        assert llm_provider.api_key(GROQ_URL, ALL_KEYS) == CUSTOM_KEY

    def test_an_endpoint_without_its_key_borrows_none(self) -> None:
        env = {"OPENROUTER_API_KEY": OPENROUTER_KEY, "LLM_API_KEY": CUSTOM_KEY}
        assert llm_provider.api_key(DEEPSEEK_URL, env) is None
        assert llm_provider.api_key(GO_URL, env) is None

    def test_a_custom_endpoint_is_never_handed_a_providers_key(self) -> None:
        env = {"OPENCODE_API_KEY": GO_KEY, "DEEPSEEK_API_KEY": DEEPSEEK_KEY, "OPENROUTER_API_KEY": OPENROUTER_KEY}
        assert llm_provider.api_key(GROQ_URL, env) is None

    def test_a_look_alike_host_is_not_handed_the_key_it_impersonates(self) -> None:
        env = {"DEEPSEEK_API_KEY": DEEPSEEK_KEY}
        assert llm_provider.api_key("https://api.deepseek.com.example.org/v1", env) is None

    def test_an_empty_value_counts_as_unset(self) -> None:
        assert llm_provider.api_key(GO_URL, {"OPENCODE_API_KEY": ""}) is None

    def test_reads_the_process_environment_when_none_is_given(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for name in ALL_KEYS:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("OPENCODE_API_KEY", GO_KEY)
        assert llm_provider.api_key(GO_URL) == GO_KEY
        assert llm_provider.api_key(DEEPSEEK_URL) is None


class TestDefaultProvider:
    @pytest.mark.parametrize(
        ("configured", "expected"),
        [
            ([], "opencode-go"),
            (["OPENCODE_API_KEY"], "opencode-go"),
            (["DEEPSEEK_API_KEY"], "deepseek"),
            (["OPENROUTER_API_KEY"], "openrouter"),
            (["OPENCODE_API_KEY", "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY"], "opencode-go"),
            (["DEEPSEEK_API_KEY", "OPENROUTER_API_KEY"], "deepseek"),
        ],
    )
    def test_the_first_configured_provider_in_preference_order_wins(self, configured: list[str], expected: str) -> None:
        env = {name: ALL_KEYS[name] for name in configured}
        assert llm_provider.default_provider(env).name == expected

    def test_with_nothing_configured_the_default_is_the_documented_provider(self) -> None:
        # The provider the docs name first, so the missing-key error that
        # follows names OPENCODE_API_KEY rather than a legacy variable.
        assert llm_provider.default_provider({}).base_url == GO_URL
        assert llm_provider.default_provider({}).key_var == "OPENCODE_API_KEY"

    @pytest.mark.parametrize("slug", ["google/gemma-4-31b:free", "meta-llama/llama-3.3-70b:free", "x:free"])
    def test_an_openrouter_shaped_slug_with_no_key_resolves_there(self, slug: str) -> None:
        assert llm_provider.default_provider({}, slug).name == "openrouter"

    def test_a_slug_shape_never_outranks_a_configured_key(self) -> None:
        env = {"DEEPSEEK_API_KEY": DEEPSEEK_KEY}
        assert llm_provider.default_provider(env, "google/gemma-4-31b:free").name == "deepseek"
        env = {"OPENCODE_API_KEY": GO_KEY}
        assert llm_provider.default_provider(env, "google/gemma-4-31b:free").name == "opencode-go"


class TestModelIdPerProvider:
    def test_the_labs_legacy_id_becomes_the_id_go_serves(self) -> None:
        assert llm_provider.model_for(GO_URL, "deepseek-flash") == "deepseek-v4.1-flash"

    def test_other_ids_are_asked_for_as_named(self) -> None:
        assert llm_provider.model_for(GO_URL, "beam-contributor") == "beam-contributor"

    def test_another_provider_hears_the_id_it_was_given(self) -> None:
        assert llm_provider.model_for(DEEPSEEK_URL, "deepseek-flash") == "deepseek-flash"
        assert llm_provider.model_for(GROQ_URL, "deepseek-flash") == "deepseek-flash"


class TestOpenCodeGoHeaders:
    def test_go_gets_this_clients_own_user_agent_and_the_session(self) -> None:
        assert llm_provider.headers(GO_URL, APP, "temporal-lab/salvia") == {
            "User-Agent": "altered-states-lab/1.0 (+https://github.com/behole/altered-states)",
            "x-opencode-session": "temporal-lab/salvia",
        }

    def test_a_request_with_no_session_is_refused_before_it_is_sent(self) -> None:
        # Go refuses it anyway ("apps that don't send a session ID can't use
        # Go models"); refusing here costs no retry.
        with pytest.raises(ValueError, match="session"):
            llm_provider.headers(GO_URL, APP, None)
        with pytest.raises(ValueError, match="session"):
            llm_provider.headers(GO_URL, APP, "")

    @pytest.mark.parametrize("base_url", [DEEPSEEK_URL, OPENROUTER_URL, GROQ_URL])
    def test_no_other_provider_is_sent_opencodes_headers(self, base_url: str) -> None:
        assert llm_provider.headers(base_url, APP, "temporal-lab/salvia") == {}


class TestGoCatalog:
    def test_exactly_the_zero_priced_models_are_free(self) -> None:
        free = {
            name for name, model in llm_provider.GO_MODELS.items() if model.input_price == model.output_price == 0.0
        }
        assert free == llm_provider.GO_FREE_MODELS
        assert "beam-contributor" in free
        assert "deepseek-v4.1-flash" not in free

    def test_prices_carry_the_weekday_peak_rate(self) -> None:
        # deepseek-v4.1-flash lists 0.15/0.60 off-peak and doubles on weekday
        # peaks; the table holds the peak, so a figure is never understated.
        assert llm_provider.GO_MODELS["deepseek-v4.1-flash"].input_price == pytest.approx(0.30e-6)
        assert llm_provider.GO_MODELS["deepseek-v4.1-flash"].output_price == pytest.approx(1.20e-6)
        assert llm_provider.GO_MODELS["deepseek-v4-pro"].output_price == pytest.approx(2 * 1.98e-6)

    def test_the_default_and_every_alias_target_are_priced_models(self) -> None:
        assert llm_provider.GO_DEFAULT_MODEL in llm_provider.GO_MODELS
        for target in llm_provider.GO_MODEL_ALIASES.values():
            assert target in llm_provider.GO_MODELS

    def test_every_model_can_be_built_into_a_request(self) -> None:
        assert llm_provider.model_for(GO_URL, llm_provider.GO_DEFAULT_MODEL) == llm_provider.GO_DEFAULT_MODEL


class TestNeedsNothingInstalled:
    def test_every_rule_settles_with_no_sdk_present(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # A dry run must work on a machine without the openai package: the
        # module settles configuration and builds no client.
        real_import = builtins.__import__

        def _no_openai(name: str, *args: Any, **kwargs: Any) -> Any:
            if name == "openai" or name.startswith("openai."):
                raise ImportError("No module named 'openai' (simulated)")
            return real_import(name, *args, **kwargs)

        monkeypatch.setitem(sys.modules, "openai", None)
        monkeypatch.setattr(builtins, "__import__", _no_openai)

        provider = llm_provider.default_provider(ALL_KEYS, "deepseek-flash")
        base_url = provider.base_url
        assert llm_provider.api_key(base_url, ALL_KEYS) == GO_KEY
        assert llm_provider.model_for(base_url, "deepseek-flash") == "deepseek-v4.1-flash"
        assert llm_provider.headers(base_url, APP, "temporal-lab/lsd")["x-opencode-session"] == "temporal-lab/lsd"

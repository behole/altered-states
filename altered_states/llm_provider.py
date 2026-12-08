"""Which provider a model call goes to, and what that provider requires of us.

Three surfaces call a chat model — the temporal lab, the eval runner and the
same-prompt experiment — and each settles the same three questions here:
which endpoint, which key belongs to it, and which headers to send.

OpenCode Go is the default provider; DeepSeek and OpenRouter keep working for
anyone still holding their keys.

Two rules hold on every surface.

A key only ever goes to the provider that issued it. The endpoint decides
which variable is read (``api_key``), so no caller can hand one provider's
credential to another — not by ranking variables in the wrong order, and not
by leaving a stray key in the shell. An endpoint that is none of these
providers takes one key of its own, ``LLM_API_KEY``, and nothing else.

OpenCode Go serves a client that is not OpenCode itself only when it
identifies itself: with a ``User-Agent`` of its own and a stable session id in
``x-opencode-session`` for each conversation. A request without both is
refused (opencode.ai/docs/console/go).

The module is stdlib-only and never builds a client: it settles
configuration, so a dry run on any surface needs nothing installed.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from urllib.parse import urlparse

OPENCODE_GO_BASE_URL = "https://opencode.ai/inference/go/openai/v1"
DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

# The header OpenCode Go reads a conversation's stable id from.
SESSION_HEADER = "x-opencode-session"

# How long one request may take before it is given up on. The SDK's own
# default is 600 s per attempt, and one lab call held a cron dispatch for 45
# minutes under it; the lab's own p95 is nine seconds.
REQUEST_TIMEOUT_SECONDS = 180.0

PROJECT_URL = "https://github.com/behole/altered-states"


@dataclass(frozen=True)
class Provider:
    """A chat-completions provider, and what it takes from a client.

    ``base_url`` is the provider's canonical OpenAI-compatible endpoint.
    ``key_var`` is the only variable whose value may be sent there.
    ``session_required`` marks the providers that refuse a request which
    carries no session header.
    """

    name: str
    base_url: str
    key_var: str
    session_required: bool = False


OPENCODE_GO = Provider("opencode-go", OPENCODE_GO_BASE_URL, "OPENCODE_API_KEY", session_required=True)
DEEPSEEK = Provider("deepseek", DEEPSEEK_BASE_URL, "DEEPSEEK_API_KEY")
OPENROUTER = Provider("openrouter", OPENROUTER_BASE_URL, "OPENROUTER_API_KEY")

# Preference order when nothing names an endpoint. OpenCode Go is first: it is
# the project's plan, and its models cost no per-call dollars.
PROVIDERS: tuple[Provider, ...] = (OPENCODE_GO, DEEPSEEK, OPENROUTER)

# Any other OpenAI-compatible endpoint — Groq, Gemini, a local server. It has
# no key variable of its own, so it takes ``LLM_API_KEY`` and nothing else.
CUSTOM = Provider("custom", "", "LLM_API_KEY")

# The model OpenCode Go is asked for when nothing names one. It is the model
# the lab has always run, under the id Go serves it by (see GO_MODEL_ALIASES):
# included in the plan, and the known quantity. The zero-priced models
# (``GO_FREE_MODELS``) are not the default — they have not been shown to hold
# up on this workload, and the journals they would write are append-only.
GO_DEFAULT_MODEL = "deepseek-v4.1-flash"

# A model the project knew under another provider's id, and what OpenCode Go
# calls the same model.
GO_MODEL_ALIASES = {"deepseek-flash": "deepseek-v4.1-flash"}


@dataclass(frozen=True)
class GoModel:
    """What the project needs to know about one OpenCode Go model.

    Prices are USD per token at list, at the weekday peak rate where the model
    has one, so a figure is never understated. On Go they are not a bill:
    they are the unit the plan's monthly allowance is counted in. A model
    priced at zero draws nothing from it.
    """

    input_price: float
    output_price: float
    max_output_tokens: int


# Every chat model the OpenCode Go catalog listed on 2026-12-06
# (opencode.ai/inference/go/v1/models), so nothing it serves falls through to
# a generic rate. A model added there since is unknown here: the eval runner
# refuses it rather than estimate a price it does not have, and the lab
# prices it at its generic rate. Add the row from the catalog when wanted.
GO_MODELS: dict[str, GoModel] = {
    # Zero-priced: no bill, and nothing drawn from the plan's allowance.
    "beam-contributor": GoModel(0.0, 0.0, 131_072),
    "iceman-contributor-free": GoModel(0.0, 0.0, 131_072),
    "subq-savant-1.4-free": GoModel(0.0, 0.0, 4_194_304),
    # Included, drawing the plan's allowance; dearest first.
    "gemini-4-argon": GoModel(4.0e-6, 20.0e-6, 65_536),
    "kimi-k3": GoModel(3.0e-6, 15.0e-6, 1_048_576),
    "kimi-k3.1-pro": GoModel(2.0e-6, 10.0e-6, 1_048_576),
    "grok-4.7": GoModel(2.0e-6, 6.0e-6, 500_000),
    "qwen3.8-max": GoModel(2.0e-6, 6.0e-6, 131_072),
    "qwen4-max": GoModel(1.5e-6, 4.5e-6, 262_144),
    "glm-5.3": GoModel(1.40e-6, 4.40e-6, 131_072),
    "glm-5.4": GoModel(1.40e-6, 4.40e-6, 131_072),
    "deepseek-v4-pro": GoModel(1.32e-6, 3.96e-6, 384_000),
    "minimax-m4": GoModel(0.8e-6, 3.1e-6, 262_144),
    "step-5": GoModel(1.0e-6, 2.7e-6, 65_536),
    "hy4-preview": GoModel(0.834e-6, 2.501e-6, 65_536),
    "hy4": GoModel(0.834e-6, 2.501e-6, 65_536),
    "qwen3.7-plus": GoModel(0.40e-6, 1.60e-6, 65_536),
    "deepseek-v4.1-flash": GoModel(0.30e-6, 1.20e-6, 384_000),
    "gpt-5.6-luna": GoModel(0.20e-6, 1.20e-6, 128_000),
    "minimax-m3": GoModel(0.30e-6, 1.20e-6, 131_072),
    "longcat-2.5": GoModel(0.30e-6, 1.20e-6, 262_144),
    "mimo-v2.6-pro": GoModel(0.435e-6, 0.870e-6, 131_072),
    "minimax-m3.1-flash": GoModel(0.15e-6, 0.60e-6, 524_288),
    "hy3": GoModel(0.14e-6, 0.58e-6, 128_000),
    "glm-5.3-flash": GoModel(0.15e-6, 0.50e-6, 131_072),
    "gpt-6-luna": GoModel(0.10e-6, 0.50e-6, 128_000),
    "claude-haiku-5-5": GoModel(0.10e-6, 0.50e-6, 128_000),
    "qwen3.8-flash": GoModel(0.15e-6, 0.47e-6, 131_072),
    "hy4-flash": GoModel(0.07e-6, 0.281e-6, 65_536),
    "mimo-v2.6-flash": GoModel(0.14e-6, 0.28e-6, 131_072),
    "muse-spark-1.2-contributor": GoModel(0.10e-6, 0.20e-6, 131_072),
    "muse-spark-1.3-contributor": GoModel(0.10e-6, 0.20e-6, 131_072),
}

GO_FREE_MODELS: frozenset[str] = frozenset(name for name, model in GO_MODELS.items() if model.output_price == 0)


def provider_for(base_url: str) -> Provider:
    """The provider an endpoint belongs to, by hostname.

    A host that merely contains a provider's name in it
    (``api.deepseek.com.example.org``) is not that provider: the match is on
    the whole hostname, or on a subdomain of it.
    """
    host = (urlparse(base_url).hostname or "").lower()
    for provider in PROVIDERS:
        domain = urlparse(provider.base_url).hostname or ""
        if host == domain or host.endswith("." + domain):
            return provider
    return replace(CUSTOM, base_url=base_url)


def api_key(base_url: str, environ: Mapping[str, str] | None = None) -> str | None:
    """The key issued for an endpoint, or None when it is not configured."""
    source: Mapping[str, str] = os.environ if environ is None else environ
    return source.get(provider_for(base_url).key_var) or None


def default_provider(environ: Mapping[str, str] | None = None, model: str = "") -> Provider:
    """The provider to call when nothing names an endpoint.

    The first provider in ``PROVIDERS`` whose key is configured wins, so
    adding an OpenCode Go key moves a surface there and nothing moves on its
    own. Failing that, a model slug shaped like an OpenRouter one
    (``provider/model`` or ``:free``) is explicit configuration and resolves
    there. With nothing configured the default is OpenCode Go — the provider
    the docs name first — so a missing-key error names the right variable.
    """
    source: Mapping[str, str] = os.environ if environ is None else environ
    for provider in PROVIDERS:
        if source.get(provider.key_var):
            return provider
    if "/" in model or model.endswith(":free"):
        return OPENROUTER
    return OPENCODE_GO


def model_for(base_url: str, model: str) -> str:
    """The id to request from ``base_url`` for the model the caller named."""
    if provider_for(base_url).name == OPENCODE_GO.name:
        return GO_MODEL_ALIASES.get(model, model)
    return model


def headers(base_url: str, app: str, session: str | None = None) -> dict[str, str]:
    """Headers a client of ``app`` sends with every request to ``base_url``.

    Only OpenCode Go asks for anything. ``app`` is this client's own name and
    version — never an SDK's — and ``session`` the stable id of the
    conversation the request belongs to. A provider that requires a session
    and is not given one is refused here, before any request is sent: it
    would be refused by the provider anyway, after burning a retry.
    """
    provider = provider_for(base_url)
    if not provider.session_required:
        return {}
    if not session:
        raise ValueError(f"{provider.name} requires a session id for every conversation; none was given")
    return {"User-Agent": f"{app} (+{PROJECT_URL})", SESSION_HEADER: session}

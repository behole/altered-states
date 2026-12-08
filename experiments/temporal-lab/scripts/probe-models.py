#!/usr/bin/env python3
"""Try OpenCode Go models on the lab's own prompt; see what the plan has used.

Which model writes the lab's journals is a judgement about the writing, and
the only way to make it is to read some. This asks a model for one cycle of a
character — the very request the cron dispatcher would send — and prints what
comes back. Nothing it generates is kept: a probe writes no journal.

Every probe is a real call. It is written to the lab's ledger and counts
towards the day's cap, like any other.

  python probe-models.py --list                    # the Go catalog; no key needed
  python probe-models.py --usage                   # what the plan has used
  python probe-models.py --call beam-contributor --substance salvia
  python probe-models.py --call hy4-flash --all    # every character, once each
  python probe-models.py --call MODEL --json-mode prompt   # for a model that refuses json_object
  python probe-models.py --call MODEL --dry-run    # what would be sent; nothing is

The key is read the way the lab reads it (``OPENCODE_API_KEY`` from the
environment or a ``.env``). To move the lab to a model that reads well here,
set ``TEMPORAL_LAB_MODEL=<model>`` in ``experiments/temporal-lab/.env``.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

# These scripts are run directly (`python probe-models.py`), which puts only
# this directory on sys.path. Add the repository root, as logger does, so the
# shared `altered_states` package resolves.
_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from characters import available_substances, resolve_base_path, substance_characteristics  # noqa: E402
from dispatch import calls_today, max_calls_per_day  # noqa: E402
from llm_invoke import APP_ID, NATIVE_JSON_MODE, generate_cycle  # noqa: E402
from logger import ledger_path, redact_text  # noqa: E402

from altered_states import llm_provider  # noqa: E402
from altered_states.log_utils import redact  # noqa: E402

GO_ROOT = "https://opencode.ai/inference/go"
CATALOG_URL = GO_ROOT + "/v1/models"
USAGE_URL = GO_ROOT + "/v1/usage"
FETCH_TIMEOUT_SECONDS = 30.0

EXIT_OK = 0
EXIT_SOME_PROBES_FAILED = 1
EXIT_CANNOT_RUN = 2

HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403


class Fetch(Protocol):
    """(url, api key or None) -> the JSON the URL answers."""

    def __call__(self, url: str, api_key: str | None = None) -> Any:
        """The JSON the URL answers; ``api_key`` rides as a bearer token when given."""


class FetchError(RuntimeError):
    """A request the network refused, said in terms of what to do about it."""


def fetch_json(url: str, api_key: str | None = None) -> Any:
    """GET a URL and parse the JSON it answers.

    With a key the request goes through the same SDK client the lab calls
    with: the same TLS roots (a python.org build's standard library has none
    of its own), the same name for itself, the same session header. Without
    one it is a plain unauthenticated GET, which only the public catalog
    answers. Both URLs are constants of this file; neither is built from
    anything anybody types.
    """
    if api_key:
        return json.loads(_sdk_get(url, api_key))
    return _plain_get(url)


def _explain_status(status: int | None, host: str) -> str:
    if status == HTTP_UNAUTHORIZED:
        return f"HTTP {HTTP_UNAUTHORIZED} from {host}: the key was rejected. Check OPENCODE_API_KEY."
    if status == HTTP_FORBIDDEN:
        return f"HTTP {HTTP_FORBIDDEN} from {host}: this key has no active OpenCode Go subscription."
    return f"HTTP {status} from {host}"


def _sdk_get(url: str, api_key: str) -> str:
    """GET through the OpenAI SDK's transport. Returns the body as text."""
    # Imported lazily: --dry-run and the offline listing need no SDK installed.
    from openai import OpenAI  # noqa: PLC0415

    session_headers = llm_provider.headers(GO_ROOT, APP_ID, "probe-models")
    client = OpenAI(
        base_url=GO_ROOT,
        api_key=api_key,
        timeout=FETCH_TIMEOUT_SECONDS,
        default_headers=session_headers,
        max_retries=0,
    )
    try:
        return str(client.get(url.removeprefix(GO_ROOT), cast_to=str))
    except Exception as error:
        status = getattr(error, "status_code", None)
        if status is None:
            raise FetchError(f"could not reach {urlparse(url).hostname}: {error}") from error
        raise FetchError(_explain_status(status, urlparse(url).hostname or url)) from error


def _plain_get(url: str) -> Any:
    """GET with nobody's credentials, for an endpoint that asks for none."""
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": f"{APP_ID} (+{llm_provider.PROJECT_URL})"},
    )
    try:
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT_SECONDS) as response:  # nosec B310
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise FetchError(_explain_status(error.code, urlparse(url).hostname or url)) from error
    except urllib.error.URLError as error:
        if isinstance(error.reason, ssl.SSLCertVerificationError):
            raise FetchError(
                "this interpreter's standard library trusts no certificate: python.org builds ship that way until "
                "'Install Certificates.command' is run. With OPENCODE_API_KEY set, the catalog is fetched through "
                "the SDK instead, which carries its own roots — or pass --dry-run for what this repository "
                "already knows."
            ) from error
        raise FetchError(f"could not reach {urlparse(url).hostname or url}: {error.reason}") from error
    except (TimeoutError, json.JSONDecodeError) as error:
        raise FetchError(f"could not read {urlparse(url).hostname or url}: {error}") from error


@dataclass(frozen=True)
class CatalogModel:
    """One chat model in the Go catalog, as far as choosing one goes."""

    id: str
    input_per_m: float
    output_per_m: float
    monthly_allowance: float | None
    structured_output: bool
    temperature: bool


def catalog_models(catalog: Any) -> list[CatalogModel]:
    """The chat models in a Go catalog, cheapest output first.

    Prices are list price per 1M tokens at the weekday peak rate where there is
    one, so nothing is understated. ``monthly_allowance`` is what the Go plan
    allows the model a month, in those dollars; None where the model is
    zero-priced and draws nothing.
    """
    models: list[CatalogModel] = []
    for entry in catalog.get("data", []):
        if entry.get("type") != "chat":
            continue
        cost = entry.get("cost") or {}
        text = cost.get("text") or {}
        peak = max((item.get("factor", 1) for item in cost.get("multipliers") or []), default=1)
        input_price = ((text.get("input") or {}).get("price") or 0.0) * peak
        output_price = ((text.get("output") or {}).get("price") or 0.0) * peak
        plan = entry.get("go") or {}
        capabilities = entry.get("capabilities") or {}
        models.append(
            CatalogModel(
                id=entry["id"],
                input_per_m=input_price,
                output_per_m=output_price,
                monthly_allowance=(plan.get("monthly_usage") or {}).get("go"),
                structured_output=bool(capabilities.get("structured_output")),
                temperature=bool(capabilities.get("temperature")),
            )
        )
    return sorted(models, key=lambda model: (model.output_per_m, model.input_per_m, model.id))


def print_catalog(models: list[CatalogModel]) -> None:
    """The catalog, and which of it this repository can already use."""
    print("OpenCode Go chat models — list price per 1M tokens, at the weekday peak rate where there is one.")
    print('"priced" = in altered_states.llm_provider.GO_MODELS, so the lab and the eval runner may use it;')
    print('"unknown" = add a row there first (the lab prices it at a generic rate, the eval runner refuses it).')
    print()
    print(f"{'model':30} {'in $/M':>8} {'out $/M':>8}  {'allowance/mo':<12} {'json':<5} {'temp':<5} here")
    for model in models:
        allowance = "draws none" if model.monthly_allowance is None else f"${model.monthly_allowance:.0f}"
        known = "priced" if model.id in llm_provider.GO_MODELS else "unknown"
        print(
            f"{model.id:30} {model.input_per_m:8.3f} {model.output_per_m:8.3f}  {allowance:<12} "
            f"{'yes' if model.structured_output else 'no':<5} {'yes' if model.temperature else 'no':<5} {known}"
        )


def print_known_models() -> None:
    """Offline: the Go models this repository already knows how to price."""
    print(
        "OpenCode Go models this repository knows (altered_states.llm_provider.GO_MODELS) "
        "— offline; no catalog fetched."
    )
    print()
    print(f"{'model':30} {'in $/M':>8} {'out $/M':>8}  {'max output':>10}  cost")
    for name, model in sorted(llm_provider.GO_MODELS.items(), key=lambda item: (item[1].output_price, item[0])):
        free = "nothing" if model.output_price == 0 else "draws the plan's allowance"
        print(
            f"{name:30} {model.input_price * 1e6:8.3f} {model.output_price * 1e6:8.3f}  "
            f"{model.max_output_tokens:>10,}  {free}"
        )


def _context(substance: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The character's state and its journal as they stand — read, never written.

    A probe continues the real character, so what it shows is what the cron
    dispatcher's next call would read. A character this runtime does not have
    is probed as if on its first cycle.
    """
    base = resolve_base_path()
    state_file = base / "characters" / f"{substance}.json"
    journal_file = base / "journals" / f"{substance}_journal.json"
    state: dict[str, Any] = json.loads(state_file.read_text()) if state_file.exists() else {"cycle_count": 0}
    state.setdefault("current_state", {})
    journal: list[dict[str, Any]] = json.loads(journal_file.read_text()) if journal_file.exists() else []
    return state, journal


def probe(model: str, substance: str) -> dict[str, Any]:
    """One real cycle for one character. Returns what came back; keeps nothing."""
    state, journal = _context(substance)
    started = time.time()
    try:
        cycle = generate_cycle(substance, substance_characteristics(substance), state, journal, model=model)
    except Exception as error:
        # The failure is the finding — reported to the operator, not raised past them.
        return {
            "substance": substance,
            "ok": False,
            "seconds": time.time() - started,
            "problem": f"{type(error).__name__}: {error}",
        }
    return {"substance": substance, "ok": True, "seconds": time.time() - started, "cycle": cycle}


def print_probe(result: dict[str, Any]) -> None:
    line = f"{result['substance']:<11} {result['seconds']:5.1f}s  {'ok' if result['ok'] else 'FAILED'}"
    if not result["ok"]:
        print(f"{line}  {redact_text(result['problem'])}")
        return
    cycle = result["cycle"]
    experience = cycle["experience"]
    print(f"{line}  felt {cycle['emotional_state']} · clarity {cycle['clarity']} · integration {cycle['integration']}")
    print(f"{'':21}intensity {experience['intensity']} · novelty {experience['novelty']}")
    print(f'{"":21}"{experience["description"]}"')
    for reflection in cycle["reflections"][:2]:
        print(f"{'':21}→ {reflection}")


def _call(args: argparse.Namespace) -> int:
    base_url = args.base_url or llm_provider.OPENCODE_GO_BASE_URL
    model = llm_provider.model_for(base_url, args.call)
    substances = available_substances() if args.all else [args.substance]

    if args.dry_run:
        print("Dry run — nothing is called and nothing is written.")
        host = urlparse(base_url).hostname
        print(f"Would ask {model} at {llm_provider.provider_for(base_url).name} ({host})")
        print(f"for: {', '.join(substances)}")
        print(
            f"JSON mode: {args.json_mode}. Each call is a ledger row; "
            f"{calls_today(ledger_path())} made today of {max_calls_per_day()}."
        )
        return EXIT_OK

    api_key = llm_provider.api_key(base_url)
    if not api_key:
        wanted = llm_provider.provider_for(base_url).key_var
        print(
            f"{wanted} is not set. Add it to experiments/temporal-lab/.env — never to the page or the repository — "
            "or export it, then retry.",
            file=sys.stderr,
        )
        return EXIT_CANNOT_RUN
    # generate_cycle resolves its endpoint and JSON mode from the environment.
    os.environ["LLM_BASE_URL"] = base_url
    os.environ["LLM_JSON_MODE"] = args.json_mode
    if os.environ.get("TEMPORAL_LAB_DRY_RUN"):
        print("TEMPORAL_LAB_DRY_RUN is set: every cycle below is the lab's stub, not a model's writing.")

    print(
        f"Asking {model} at {llm_provider.provider_for(base_url).name}. "
        "Each answer is printed and dropped, not journalled."
    )
    results = [probe(model, substance) for substance in substances]
    print()
    for result in results:
        print_probe(result)
    failed = sum(not result["ok"] for result in results)
    print(
        f"\n{len(results) - failed}/{len(results)} answered. "
        "Each was a real call and is in the ledger, the failures too."
    )
    return EXIT_OK if failed == 0 else EXIT_SOME_PROBES_FAILED


def _usage(fetch: Fetch, dry_run: bool) -> int:
    if dry_run:
        print(f"Dry run — would GET {USAGE_URL} with OPENCODE_API_KEY.")
        return EXIT_OK
    api_key = llm_provider.api_key(llm_provider.OPENCODE_GO_BASE_URL)
    if not api_key:
        print("OPENCODE_API_KEY is not set. Add it to experiments/temporal-lab/.env, then retry.", file=sys.stderr)
        return EXIT_CANNOT_RUN
    print(json.dumps(redact(fetch(USAGE_URL, api_key)), indent=2))
    return EXIT_OK


def _list(fetch: Fetch, dry_run: bool) -> int:
    if dry_run:
        print_known_models()
        return EXIT_OK
    print_catalog(catalog_models(fetch(CATALOG_URL)))
    return EXIT_OK


def _parse(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="print the OpenCode Go catalog (no key needed)")
    parser.add_argument("--usage", action="store_true", help="print what the Go plan has used")
    parser.add_argument("--call", metavar="MODEL", help="ask MODEL for one cycle and print what comes back")
    parser.add_argument("--substance", help="the character to probe")
    parser.add_argument("--all", action="store_true", help="with --call: probe every character, once each")
    parser.add_argument(
        "--json-mode",
        choices=(NATIVE_JSON_MODE, "prompt"),
        default=NATIVE_JSON_MODE,
        help="how to ask for JSON (default: native response_format)",
    )
    parser.add_argument("--base-url", default=None, help="ask elsewhere than OpenCode Go, for a comparison")
    parser.add_argument("--dry-run", action="store_true", help="print what would be done; call nothing")
    args = parser.parse_args(argv)
    if not (args.list or args.usage or args.call):
        parser.error("choose one: --list, --usage, or --call MODEL")
    if args.call and not (args.substance or args.all):
        parser.error("--call needs --substance NAME or --all")
    if args.substance and args.substance not in available_substances():
        parser.error(f"unknown substance {args.substance!r}; one of: {', '.join(available_substances())}")
    return args


def main(argv: list[str] | None = None, fetch: Fetch = fetch_json) -> int:
    """``fetch`` is what reaches the network; a test passes something else."""
    args = _parse(argv)
    try:
        if args.list:
            return _list(fetch, args.dry_run)
        if args.usage:
            return _usage(fetch, args.dry_run)
        return _call(args)
    except FetchError as error:
        print(str(error), file=sys.stderr)
        return EXIT_CANNOT_RUN


if __name__ == "__main__":
    sys.exit(main())

"""Spend guardrails for the eval runners (VAL-EVAL-012).

Every *real* model run must have a sidecar ``<out>.manifest.json`` spend
manifest (written by ``bin/run_eval.py --write-manifest``, reviewed by the
operator, and re-validated at run time) before any API call is fired, and
every real run appends one manifest-annotated entry to the cumulative ledger
(``docs/evals/spend-ledger.jsonl``). The ledger sums ONLY manifest-annotated
real-run entries: dry-run rows are never written to it, so they always
contribute 0.

Hard ceiling: the sum of ledger actuals plus a new manifest's estimated cost
must stay <= ``TOTAL_CAP_USD`` ($5.00) — mission-orchestrator authorization
2026-11-01.

Cost estimates come from the provider's published list pricing, rounded UP so
an estimate never understates spend. Context caching is not credited (the
cache-hit discount is ignored: estimations stay conservative). An OpenCode Go
endpoint is priced from its catalog at the weekday peak rate: on Go that figure
is not a bill but the unit the plan's monthly allowance is counted in, and
booking it keeps one ledger with one meaning for every provider.

A manifest also carries a ceiling on its own size (``MAX_NUM_RUNS``). Dollars
alone stop bounding a run once a zero-priced model is on it; the number of
requests does not.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from altered_states import llm_provider

MANIFEST_SUFFIX = ".manifest.json"

# Cumulative real-run spend ledger (mission-dir default: committed in-tree so
# the <= $5.00 authorization is auditable from history).
REPO_LEDGER_PATH = Path(__file__).resolve().parent.parent / "docs" / "evals" / "spend-ledger.jsonl"

# Mission-enforced total cap (orchestrator authorization 2026-11-01).
TOTAL_CAP_USD = 5.00

# DeepSeek list pricing, USD per token, conservative (rounded up). Verified
# against DeepSeek's published pricing page 2026-10-31; reasoning models bill
# higher per token than chat. Update deliberately when DeepSeek reprices.
DEEPSEEK_PRICING: dict[str, dict[str, float]] = {
    "deepseek-chat": {"input": 0.30e-6, "output": 1.20e-6},
    "deepseek-v4-pro": {"input": 0.60e-6, "output": 3.00e-6},
}

SCHEMA_FIELDS = (
    "run_kind",
    "model",
    "max_tokens",
    "max_concurrent_requests",
    "max_requests",
    "estimated_cost_per_call_usd",
    "estimated_cost_usd",
    "total_cap_usd",
    "command_line",
)

VALID_RUN_KINDS = ("real", "dry_run")

# The most substance × prompt pairs one run may hold. A full sweep of the
# repository's eleven substances against its five prompts is 55; this leaves
# room for a far larger prompt set and still stops an accidental thousand-fold
# one. A bigger evaluation is two runs.
MAX_NUM_RUNS = 500


class ManifestError(ValueError):
    """A spend manifest is malformed, over-cap, or mismatches its run."""


def pricing_for(model: str, base_url: str = "") -> dict[str, float]:
    """Conservative token prices for a model id, per token.

    Which table answers depends on the endpoint: OpenCode Go from its catalog,
    anything else from DeepSeek's. A model with no row on the endpoint's table
    is refused — an estimate is never made up.
    """
    if llm_provider.provider_for(base_url).name == llm_provider.OPENCODE_GO.name:
        go_model = llm_provider.GO_MODELS.get(model)
        if go_model is not None:
            return {"input": go_model.input_price, "output": go_model.output_price}
    else:
        prices = DEEPSEEK_PRICING.get(model)
        if prices is not None:
            return prices
    raise ManifestError(
        f"no pricing table entry for model {model!r} on {llm_provider.provider_for(base_url).name} "
        "— refusing to estimate spend for an unknown model"
    )


def estimate_cost_per_call(model: str, max_tokens: int, base_url: str = "") -> float:
    """Output-side bound on the billed cost of one request capped at ``max_tokens``.

    Assumes every billed OUTPUT token is spent (the model never stops early)
    and ignores caching discounts. Billed INPUT tokens are not bounded by
    ``max_tokens``, so this is not a true worst case; the pre-run gate still
    bounds real spend by actuals in the ledger.
    """
    return max_tokens * pricing_for(model, base_url)["output"]


def estimate_cost_from_tokens(model: str, prompt_tokens: int, output_tokens: int, base_url: str = "") -> float:
    """Actual (post-run) cost from returned usage tokens, at the endpoint's list price."""
    prices = pricing_for(model, base_url)
    return prompt_tokens * prices["input"] + output_tokens * prices["output"]


def manifest_path_for(out_path: Path) -> Path:
    """Sidecar for an output JSONL: ``responses.jsonl -> responses.manifest.json``."""
    return out_path.with_name(out_path.stem + MANIFEST_SUFFIX)


def spec_key(model: str, num_runs: int, concurrency: int, exchange: int, prompts_arg: str, command_line: str) -> str:
    """A stable fingerprint of the invocation a manifest was written for."""
    payload = f"{model}|{num_runs}|{concurrency}|{exchange}|{prompts_arg}|{command_line}"
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def build_manifest(  # noqa: PLR0913 (manifest assembly needs every spend knob)
    *,
    run_kind: str,
    model: str,
    max_tokens: int,
    max_requests: int,
    concurrency: int,
    command_line: str,
    num_runs: int,
    base_url: str = "",
) -> dict[str, Any]:
    """Assemble the spend manifest for one (real) run.

    ``base_url`` names the endpoint the run will call, so the operator reviews
    who is being asked, and so the run can be refused if the environment has
    since moved it somewhere else. It defaults to DeepSeek's, the table every
    manifest was written against before providers could differ.
    """
    per_call = estimate_cost_per_call(model, max_tokens, base_url)
    total = per_call * max_requests
    return {
        "manifest_id": uuid.uuid4().hex[:12],
        "run_kind": run_kind,
        "model": model,
        "base_url": base_url or llm_provider.DEEPSEEK_BASE_URL,
        "provider": llm_provider.provider_for(base_url).name if base_url else llm_provider.DEEPSEEK.name,
        "max_tokens": max_tokens,
        "max_concurrent_requests": concurrency,
        "max_requests": max_requests,
        "num_runs": num_runs,
        "estimated_cost_per_call_usd": round(per_call, 6),
        "estimated_cost_usd": round(total, 6),
        "total_cap_usd": TOTAL_CAP_USD,
        "command_line": command_line,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def validate_manifest(manifest: dict[str, Any]) -> None:  # noqa: C901 (field-by-field contract)
    """Enforce the manifest schema and the <= $5.00 cap; raise on violation.

    The checker contract (VAL-EVAL-012): a manifest refusing values over the
    cap — for the per-run cap, the estimated total, and any malformed field.
    """
    if not isinstance(manifest, dict):
        raise ManifestError("manifest must be a JSON object")
    missing = [field for field in SCHEMA_FIELDS if field not in manifest]
    if missing:
        raise ManifestError(f"manifest missing required fields: {missing}")
    if manifest["run_kind"] not in VALID_RUN_KINDS:
        raise ManifestError(f"run_kind must be one of {VALID_RUN_KINDS}, got {manifest['run_kind']!r}")
    for field in ("max_tokens", "max_concurrent_requests", "max_requests"):
        value = manifest[field]
        if not isinstance(value, int) or value <= 0:
            raise ManifestError(f"{field} must be a positive int, got {value!r}")
    for field in ("estimated_cost_per_call_usd", "estimated_cost_usd", "total_cap_usd"):
        value = manifest[field]
        if not isinstance(value, (int, float)) or value < 0:
            raise ManifestError(f"{field} must be a non-negative number, got {value!r}")
    if manifest["run_kind"] != "real":
        return  # dry_run manifests are informational; cap checks apply to spend
    if manifest.get("num_runs", 0) > MAX_NUM_RUNS:
        raise ManifestError(
            f"num_runs ({manifest['num_runs']}) exceeds the per-run ceiling of {MAX_NUM_RUNS} — split the evaluation"
        )
    if manifest["total_cap_usd"] > TOTAL_CAP_USD:
        raise ManifestError(f"total_cap_usd exceeds the {TOTAL_CAP_USD:.2f} mission cap")
    if manifest["estimated_cost_usd"] > manifest["total_cap_usd"]:
        raise ManifestError(
            f"estimated_cost_usd ({manifest['estimated_cost_usd']:.4f}) exceeds "
            f"the manifest's own total_cap_usd ({manifest['total_cap_usd']:.4f})"
        )
    if not manifest["command_line"]:
        raise ManifestError("command_line is required for chargeability")


def load_manifest(path: Path) -> dict[str, Any]:
    try:
        data: dict[str, Any] = json.loads(Path(path).read_text())
    except FileNotFoundError as exc:
        raise ManifestError(
            f"spend manifest not found: {path}\n"
            "Manifest-before-run is enforced: run `--write-manifest` first, "
            "review the sidecar, then start the real run."
        ) from exc
    except json.JSONDecodeError as exc:
        raise ManifestError(f"spend manifest is not valid JSON: {path} ({exc})") from exc
    validate_manifest(data)
    return data


def read_ledger_entries(ledger_path: Path) -> list[dict[str, Any]]:
    if not Path(ledger_path).exists():
        return []
    entries: list[dict[str, Any]] = []
    for i, raw_line in enumerate(Path(ledger_path).read_text().splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ManifestError(f"ledger line {i} is not valid JSON: {exc}") from exc
    return entries


def chargeable_ledger_entries(ledger_path: Path) -> list[dict[str, Any]]:
    """Ledger entries that count toward the cap.

    Only manifest-annotated real-run entries are chargeable: an entry must
    carry ``run_kind == "real"``, a ``manifest_id``, and an ``actual_cost_usd``.
    Dry-run rows (``run_kind="dry_run"`` or missing annotation) contribute 0
    by construction — they are never summed.
    """
    chargeable = []
    for i, entry in enumerate(read_ledger_entries(ledger_path), start=1):
        if entry.get("run_kind") != "real":
            continue
        cost = entry.get("actual_cost_usd")
        # A $0.00 actual (e.g. a run that failed before any API call) is a
        # valid annotated entry; only a *missing* annotation is fatal.
        if not entry.get("manifest_id") or cost is None or isinstance(cost, bool):
            raise ManifestError(f"ledger line {i} is a real-run entry without manifest annotation")
        chargeable.append(entry)
    return chargeable


def ledger_total(ledger_path: Path) -> float:
    """Cumulative real-run spend to date ($), from manifest-annotated entries only."""
    return round(sum(float(e["actual_cost_usd"]) for e in chargeable_ledger_entries(ledger_path)), 6)


def enforce_pre_run_budget(manifest: dict[str, Any], ledger_path: Path) -> float:
    """Refuse a real run whose estimate would push cumulative spend over the cap.

    Returns the remaining budget after this run's estimate is reserved.
    """
    validate_manifest(manifest)
    if ledger_total(ledger_path) + manifest["estimated_cost_usd"] > TOTAL_CAP_USD + 1e-9:
        raise ManifestError(
            "real run refused: estimated_cost_usd "
            f"{manifest['estimated_cost_usd']:.4f} plus ledger actuals {ledger_total(ledger_path):.4f} "
            f"exceeds the {TOTAL_CAP_USD:.2f} mission cap"
        )
    return TOTAL_CAP_USD - ledger_total(ledger_path)


def append_ledger(ledger_path: Path, entry: dict[str, Any]) -> None:
    path = Path(ledger_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def build_ledger_entry(  # noqa: PLR0913 (entry assembly needs the path fallback knobs)
    *,
    manifest: dict[str, Any],
    model: str,
    prompt_tokens: int,
    output_tokens: int,
    output_relpath: str,
    output_abspath: str | None = None,
    partial: bool = False,
    base_url: str = "",
) -> dict[str, Any]:
    """The post-run actuals record: where the spend figure comes from.

    On OpenCode Go the figure is the list-price value of the tokens used — the
    unit of the plan's allowance — not a bill; ``provider`` says which.

    ``output_relpath`` is repo-root-relative when the output lives inside the
    repo; when it would escape the root (an output written outside the repo,
    e.g. ``/tmp``), the absolute ``output_abspath`` is recorded instead so the
    path stays resolvable.

    ``partial=True`` marks a crash-persisted entry: only the usage tokens that
    were counted before the crash are billed, and the record never
    under-reports what was counted so far. It stays manifest-annotated and
    chargeable, exactly like a completed run's entry.
    """
    output = output_relpath
    if output_abspath and output_relpath.split("/", maxsplit=1)[0] == "..":
        # relpath escapes the repo root: record the absolute path instead.
        output = output_abspath
    entry: dict[str, Any] = {
        "manifest_id": manifest["manifest_id"],
        "run_kind": "real",
        "model": model,
        "provider": llm_provider.provider_for(base_url).name if base_url else llm_provider.DEEPSEEK.name,
        "actual_cost_usd": round(estimate_cost_from_tokens(model, prompt_tokens, output_tokens, base_url), 6),
        "prompt_tokens": prompt_tokens,
        "output_tokens": output_tokens,
        "output": output,
        "recorded_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if partial:
        entry["partial"] = True
    return entry

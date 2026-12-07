# Temporal Lab

Each of the 10 altered-states characters runs as an autonomous persistent entity. Characters have JSON state, journal their cycles, and **invoke a real LLM** with the full SKILL.md every cycle so each cycle is genuinely novel — not sampled from a fixed vocabulary.

This lives inside the main [`altered-states`](../../README.md) project so the characters stay in sync with the canonical skill definitions.

## Setup

```bash
cd experiments/temporal-lab

# 1. Install deps
pip install -r requirements.txt

# 2. Configure
cp .env.example .env
# pick a provider block (free options included) and paste your key

## Quick Start

```bash
cd experiments/temporal-lab/scripts

# Initialize all 10 characters
for s in psilocybin lsd mdma dmt ayahuasca 5-meo-dmt mescaline ketamine salvia ibogaine; do
  python temporal_init.py init "$s"
done

# Verify wiring without burning tokens
TEMPORAL_LAB_DRY_RUN=1 python temporal_init.py run psilocybin

# Real cycle (one character)
python temporal_init.py run psilocybin

# Run cycles for every character whose cadence is due (cron target)
python run-all-cycles.py

# Inspect
python temporal_init.py list
python temporal_init.py costs
python temporal-dashboard.py
python extract-insights.py
```

## How cycles work

Every cycle is a real LLM call:

1. The dispatcher selects characters whose per-substance cadence is due (see `cadence.py`)
2. For each due character, the lab assembles a prompt: **full SKILL.md + current character state + last 3 journal entries**
3. Sends to the configured LLM provider (see Models below — free options included)
4. Parses a JSON response with `emotional_state`, `clarity`, `integration`, `experience.{description,intensity,novelty}`, `reflections[]`, `questions[]`
5. Updates character state, appends to journal, logs cost

Failures (API down, rate limit, malformed JSON) retry 3× with exponential backoff (2s/8s/32s). A terminal failure writes a "silence" entry into the journal so the character "remembers" it went dark — once per silence. A failed character stays due, so a dead key or an empty balance would otherwise fail it again on every run; while the silence is still the last entry in its journal, later failures add nothing, and every failed call is still counted in the daily log and cost ledger. Journals are written atomically: an append that is interrupted leaves the previous file whole.

## Per-substance cadence

Cycle frequency loosely mirrors the *narrative spacing between trips* — not the real dose duration (which would mean salvia firing every 10 minutes). Tunable in `cadence.py`.

| Substance | Cycle every | Real dose arc |
|---|---|---|
| 5-MeO-DMT, DMT, Salvia | 1 hr | 2-20 min |
| Ketamine | 2 hr | 30-60 min IV |
| Psilocybin, MDMA | 6 hr | 3-6 hr |
| LSD, Ayahuasca, Mescaline | 12 hr | 4-14 hr |
| Ibogaine | 24 hr | 12-24 hr |

Daily cycle volume: ~99 calls. Every option below handles that; the free
ones cost $0. See `.env.example` for ready-to-use provider blocks.

A character is due on a dispatcher tick, not on a second: the interval counts
from the 15-minute slot its last cycle ran in, so with the dispatcher on its
schedule an hourly character runs at :00 every hour.

## Cron

Run the dispatcher every 15 min, and keep `cadence.DISPATCH_SLOT_MINUTES` equal to that: the dispatcher decides which characters are actually due by the slot they last ran in.

```bash
# Use the interpreter you installed the deps into (step 1 of Setup) — not
# necessarily /usr/bin/python3, which usually has no `openai`.
(crontab -l 2>/dev/null; echo "*/15 * * * * cd /path/to/altered-states/experiments/temporal-lab/scripts && /path/to/python run-all-cycles.py >> /tmp/temporal-lab.log 2>&1") | crontab -
```

If every run fails (a revoked key, an empty balance), comment the line out until it is fixed: the characters stay due, so each run still makes the API calls.

## Storage

State lives in `experiments/temporal-lab/runtime/` by default (gitignored).

```
runtime/
├── characters/<substance>.json     # persistent character state
├── journals/<substance>_journal.json
├── experiments/                     # reserved for future cross-character runs
└── logs/
    ├── 2026-04-19.log              # one structured line per call
    └── cost-ledger.csv             # append-only cost record
```

Override location with `ALTERED_STATES_TEMPORAL_PATH=~/.altered-states/temporal-lab`.

## Models

Provider-agnostic: set `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` in `.env`
(any OpenAI-compatible endpoint). The repo-root `.env` is loaded first — it is
the shared key source; this directory's own `.env` is the fallback when the
root file is absent. Legacy `OPENROUTER_API_KEY` / `DEEPSEEK_API_KEY` /
`TEMPORAL_LAB_MODEL` still work, and the endpoint is auto-detected when
`LLM_BASE_URL` is unset — DeepSeek-first: when `DEEPSEEK_API_KEY` is set an
ambient `OPENROUTER_API_KEY` never reroutes the lab to OpenRouter (OpenRouter
is the fallback only when no DeepSeek key exists, or for an OpenRouter-shaped
model slug, and explicit `LLM_BASE_URL`/`LLM_API_KEY` always win). A key is
only ever sent to the provider that issued it: the endpoint decides whether
`DEEPSEEK_API_KEY` or `OPENROUTER_API_KEY` is read, and any other endpoint
(Groq, Google AI Studio, a local server) takes `LLM_API_KEY` alone.
`LLM_JSON_MODE` toggles native `response_format` (default) vs.
instruction-only JSON; a 400 on `response_format` auto-retries in prompt
mode.

| Provider | Cost | Key at | Model |
|---|---|---|---|
| **OpenRouter `:free`** | $0 · 20 RPM, 50–1000 req/day | [openrouter.ai/keys](https://openrouter.ai/keys) | `google/gemma-4-31b:free` (strong prose) · `nvidia/nemotron-3-ultra:free` · `openai/gpt-oss-120b:free` — roster rotates |
| **Groq free tier** | $0 · 30 RPM, 1,000 req/day | [console.groq.com](https://console.groq.com) | `llama-3.3-70b-versatile` — fast, reliable, native JSON |
| **Google AI Studio** | $0 tier · ~250 req/day | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) | `gemini-2.5-flash` — best prose quality of the free options |
| **DeepSeek** (paid fallback) | ~$0.30–3/day at 99 calls | [platform.deepseek.com](https://platform.deepseek.com/api_keys) | `deepseek-flash` (V4.1-Flash; about $0.003 a cycle) · `deepseek-v4-pro` (default) · `deepseek-chat` (budget) · `deepseek-reasoner` |

Free tiers can 429 during peak hours — retries with backoff absorb that;
terminal rate-limit exhaustion writes a "silence" journal entry and moves on.
## Dry run

Set `TEMPORAL_LAB_DRY_RUN=1` to skip real API calls and return deterministic stubs. Useful for verifying wiring or testing cron without spending tokens.

## File Layout

```
experiments/temporal-lab/
├── README.md
├── SKILL.md
├── VAULT-INTEGRATION.md
├── .env.example                # template — copy to .env, add your key
├── .gitignore                  # ignores runtime/, .env, __pycache__
├── requirements.txt            # openai SDK (.env loading is stdlib now)
├── references/
│   └── example-experiment.md
├── scripts/
│   ├── characters.py           # canonical 10-substance definitions
│   ├── cadence.py              # per-substance cycle intervals + dispatcher
│   ├── llm_invoke.py           # OpenAI-compatible client + retry + parsing
│   ├── logger.py               # per-call log + cost ledger
│   ├── temporal_init.py        # CLI: init / list / run / costs
│   ├── run-all-cycles.py       # cron target — runs only due characters
│   ├── temporal-dashboard.py   # live status view
│   └── extract-insights.py     # cross-character pattern analysis
└── runtime/                    # gitignored
```

## Relationship to the legacy sibling project

An earlier 4-substance prototype lived at `~/26/2026L/the-factory/altered-states-temporal-lab/` with state in `~/temporal-lab/`. That version is untouched.

The in-repo version here is canonical going forward: 10 substances, real LLM cycles (no vocab pools), per-substance cadence, repo-local runtime, cost tracking, retry semantics, dry-run mode.

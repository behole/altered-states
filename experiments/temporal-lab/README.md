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
# add your key (OpenCode Go by default — see Models). chmod 600 .env

# Which provider and model a run would use, before making one:
python scripts/temporal_init.py            # prints them at the end of the usage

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

Failures (API down, rate limit, malformed JSON) retry 3× with exponential backoff (2s/8s/32s). Two things are not retried: a request refused for who we are (401 or 403 — a wrong key, or a plan the model is not on) is logged once and raised, and no request may take longer than 180 seconds (one call once held a dispatch for 45 minutes under the SDK's 600-second default). A terminal failure writes a "silence" entry into the journal so the character "remembers" it went dark — once per silence. A failed character stays due, so a dead key or an empty balance would otherwise fail it again on every run; while the silence is still the last entry in its journal, later failures add nothing, and every failed call is still counted in the daily log and cost ledger. Journals are written atomically: an append that is interrupted leaves the previous file whole.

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

The dispatcher does not run unchecked (`scripts/dispatch.py`). Cron does not wait for the run before it, so:

- **One dispatcher at a time.** A second one that finds the first still running stands aside and makes no call. The lock is the operating system's, held for exactly as long as the process lives, so a crashed dispatcher leaves nothing stale behind.
- **A ceiling on calls per day.** `TEMPORAL_LAB_MAX_CALLS_PER_DAY` (default 300, about three full days' worth) counts every call in the ledger for today, the failed ones included. Once it is reached the dispatcher makes no more calls until the next day and says so. A dead key used to fail every character on every tick — about 3,000 calls a day for a week in November 2026, 346,971 in all.
- **A run that keeps failing is cut short.** After two cycles fail in a row the remaining characters are left for the next run: one failure can be a bad draw, two in a row is a key, a balance or an endpoint, and the rest would fail the same way. They stay due; nothing is lost.

If every run fails, fix the key or the balance — the dispatcher will keep within the cap until then.

## Storage

State lives in `experiments/temporal-lab/runtime/` by default (gitignored).

```
runtime/
├── characters/<substance>.json     # persistent character state
├── journals/<substance>_journal.json
├── experiments/                     # reserved for future cross-character runs
├── dispatcher.lock                # held while a dispatcher runs
└── logs/
    ├── 2026-04-19.log              # one structured line per call
    └── cost-ledger.csv             # append-only cost record
```

Override location with `ALTERED_STATES_TEMPORAL_PATH=~/.altered-states/temporal-lab`.

## Models

Which provider answers is settled by `altered_states/llm_provider.py`, the same way on every model-call surface (the eval runner and the same-prompt experiment included). The repo-root `.env` is loaded first — it is the shared key source; this directory's own `.env` is the fallback when the root file is absent. In order:

1. An explicit `LLM_BASE_URL` names the endpoint, always.
2. `OPENCODE_API_KEY` — the project default. OpenCode Go serves the plan's models at no per-call cost. It serves a client that is not OpenCode itself only when the client says who it is: every call carries this lab's own `User-Agent` and, in `x-opencode-session`, the character it is written for — one conversation per character.
3. `DEEPSEEK_API_KEY` — the previous default. While it is the only key set, nothing changes.
4. `OPENROUTER_API_KEY` alone, or a model slug shaped like an OpenRouter one (`provider/model`, `:free`) — the documented free endpoints. A slug's shape never outranks a key that is set.
5. Nothing configured — OpenCode Go, so the error that follows names `OPENCODE_API_KEY`.

A key is only ever sent to the provider that issued it: the endpoint decides whether `OPENCODE_API_KEY`, `DEEPSEEK_API_KEY` or `OPENROUTER_API_KEY` is read, and any other endpoint (Groq, Google AI Studio, a local server) takes `LLM_API_KEY` alone. `LLM_API_KEY` is for those endpoints and never rides to a known one.

The model is `LLM_MODEL`, else `TEMPORAL_LAB_MODEL`, else the provider's default. The lab ran DeepSeek's flash model as `deepseek-flash`; OpenCode Go serves the same model as `deepseek-v4.1-flash`, so a lab moves to Go without its model line changing. `LLM_JSON_MODE` toggles native `response_format` (default) vs. instruction-only JSON; a 400 on `response_format` retries in prompt mode.

| Provider | Cost | Key at | Model |
|---|---|---|---|
| **OpenCode Go** (default) | No per-call cost; included models draw the plan's allowance | [opencode.ai/auth](https://opencode.ai/auth) — needs a Go subscription | `deepseek-v4.1-flash` (default; the lab's `deepseek-flash`) · `hy4-flash` (cheapest included) · `beam-contributor`, `iceman-contributor-free`, `subq-savant-1.4-free` (zero-priced: no allowance drawn either) |
| **OpenRouter `:free`** | $0 · 20 RPM, 50–1000 req/day | [openrouter.ai/keys](https://openrouter.ai/keys) | `google/gemma-4-31b:free` (strong prose) · `nvidia/nemotron-3-ultra:free` · `openai/gpt-oss-120b:free` — roster rotates |
| **Groq free tier** | $0 · 30 RPM, 1,000 req/day | [console.groq.com](https://console.groq.com) | `llama-3.3-70b-versatile` — fast, reliable, native JSON |
| **Google AI Studio** | $0 tier · ~250 req/day | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) | `gemini-2.5-flash` — best prose quality of the free options |
| **DeepSeek** (paid) | ~$0.30–3/day at 99 calls | [platform.deepseek.com](https://platform.deepseek.com/api_keys) | `deepseek-flash` (V4.1-Flash; about $0.003 a cycle) · `deepseek-v4-pro` (the default on DeepSeek) · `deepseek-chat` (budget) · `deepseek-reasoner` |

Free tiers can 429 during peak hours — retries with backoff absorb that; terminal rate-limit exhaustion writes a "silence" journal entry and moves on.

**What the dollars mean.** The cost ledger records list-price value. On DeepSeek that is the bill. On OpenCode Go it is not a bill: it is the unit the plan's monthly allowance is counted in (the included `deepseek-v4.1-flash` allows about $100 of it a month, and the lab's ~99 calls use roughly $0.25 a day of that at the peak rate). A zero-priced model records $0.

**Keeping the plan to itself.** OpenCode's terms forbid making the key available to anyone else, so it belongs in `.env` (mode 600) or the environment — never in the page, the repository, a log, or a chat. The page's chat stays bring-your-own-key: a browser cannot call OpenCode Go (the endpoint sends no CORS headers, and a page cannot set its own `User-Agent`), and embedding this key there would publish it. Leave "Extra Usage" off in the OpenCode console unless you want calls to continue on metered credits once the plan's limits are reached. If a key leaks, see [`runbooks/credential-leak.md`](../../runbooks/credential-leak.md).

### Choosing a model

Which model writes the journals is a judgement about the writing, and the journals are append-only: a model that reads badly cannot be taken back out of them. So the default is the model the lab has always run, and a cheaper one is tried first:

```bash
cd experiments/temporal-lab
python3 scripts/probe-models.py --list                                   # the Go catalog; which models this repo can price
python3 scripts/probe-models.py --usage                                  # what the plan has used
python3 scripts/probe-models.py --call beam-contributor --substance salvia
python3 scripts/probe-models.py --call beam-contributor --all            # every character, once each
```

A probe asks the model for one cycle of a character — the request the dispatcher would send — and prints what comes back. It writes no journal. It is a real call: it lands in the ledger and counts towards the day's cap. When a model reads well across the characters, set `TEMPORAL_LAB_MODEL=<model>` in `.env`. `--dry-run` shows what would be sent and calls nothing.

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
│   ├── dispatch.py             # runaway guards: one dispatcher, a cap on calls a day
│   ├── temporal_init.py        # CLI: init / list / run / costs
│   ├── run-all-cycles.py       # cron target — runs only due characters
│   ├── probe-models.py         # try a model on the lab's own prompt; see the plan's usage
│   ├── temporal-dashboard.py   # live status view
│   └── extract-insights.py     # cross-character pattern analysis
└── runtime/                    # gitignored
```

## Relationship to the legacy sibling project

An earlier 4-substance prototype lived at `~/26/2026L/the-factory/altered-states-temporal-lab/` with state in `~/temporal-lab/`. That version is untouched.

The in-repo version here is canonical going forward: 10 substances, real LLM cycles (no vocab pools), per-substance cadence, repo-local runtime, cost tracking, retry semantics, dry-run mode.

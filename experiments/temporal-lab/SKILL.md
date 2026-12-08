---
name: Altered States Temporal Lab
title: Altered States Temporal Lab
category: creative
description: Autonomous temporal experiments running altered state skills as living characters that evolve over time using real LLM cycles
version: 2.1
---

# Altered States Temporal Lab

Run the 10 altered-state skills as autonomous persistent characters. Each
substance has JSON state, journals its cycles, and **invokes a real LLM
with the full SKILL.md every cycle** (PURE mode — no vocab pools) so each
cycle is genuinely novel while staying substance-faithful.

## Architecture

- **10 characters** — `scripts/characters.py` (canonical definitions, emotional ranges)
- **Per-substance cadence** — `scripts/cadence.py` (1h for DMT/Salvia/5-MeO up to 24h for Ibogaine)
- **LLM invocation** — `scripts/llm_invoke.py` (OpenAI-compatible client, retry/backoff, JSON repair, cost ledger, dry-run); provider and key rules are shared with the eval runner (`altered_states/llm_provider.py`)
- **Prompt per cycle** — full SKILL.md + character state + last 3 journal entries → JSON cycle (`emotional_state`, `clarity`, `integration`, `experience.{description,intensity,novelty}`, `reflections[]`, `questions[]`)
- **CLI** — `scripts/temporal_init.py` (init / list / run / costs)
- **Cron target** — `scripts/run-all-cycles.py` (runs only characters whose cadence is due), held to `scripts/dispatch.py`: one dispatcher at a time, a cap on calls per day, a run cut short when cycles keep failing
- **Model probe** — `scripts/probe-models.py` (try a model on the lab's own prompt; list the OpenCode Go catalog; see the plan's usage)
- **Dashboard** — `scripts/temporal-dashboard.py` · **Insights** — `scripts/extract-insights.py`

## Setup

```bash
cd experiments/temporal-lab
pip install -r requirements.txt
cp .env.example .env   # add your key (OpenCode Go by default), then: chmod 600 .env
```

Provider is config-driven — see `.env.example` for presets:

The first provider whose key is set answers — OpenCode Go, then DeepSeek, then
OpenRouter — and the endpoint decides which key is sent, so a key only ever
goes to the provider that issued it.

| Provider | Cost | Key at | Model |
|---|---|---|---|
| OpenCode Go (default) | No per-call cost; draws the plan's allowance | opencode.ai/auth (Go subscription) | `deepseek-v4.1-flash` · `hy4-flash` · zero-priced `beam-contributor` |
| OpenRouter `:free` | $0 (50–1000 req/day) | openrouter.ai/keys | `google/gemma-4-31b:free` |
| Groq free tier | $0 (1000 req/day, 30 RPM) | console.groq.com | `llama-3.3-70b-versatile` |
| Google AI Studio | $0 tier (~250 req/day) | aistudio.google.com/apikey | `gemini-2.5-flash` |
| DeepSeek (paid) | ~$0.30–3/day at 99 calls | platform.deepseek.com | `deepseek-flash` / `deepseek-v4-pro` |

The key belongs in `.env` or the environment — never in the page, the
repository, a log, or a chat. Try a model before trusting a journal to it:
`python3 probe-models.py --call <model> --substance salvia`.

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

# Run every character whose cadence is due (cron target)
python run-all-cycles.py

# Inspect
python temporal_init.py list
python temporal_init.py costs
python temporal-dashboard.py
python extract-insights.py
```

## Cron

Run the dispatcher every 15 min; it decides which characters are due. It
makes no more than `TEMPORAL_LAB_MAX_CALLS_PER_DAY` calls a day (default 300),
lets only one dispatcher run at a time, and stops a run after two cycles fail
in a row. To stop every call at once, set that variable to `0` in `.env`.

```bash
(crontab -l 2>/dev/null; echo "*/15 * * * * cd /path/to/altered-states/experiments/temporal-lab/scripts && /usr/bin/python3 run-all-cycles.py >> /tmp/temporal-lab.log 2>&1") | crontab -
```

## Storage

`experiments/temporal-lab/runtime/` by default (gitignored):
`characters/<substance>.json`, `journals/<substance>_journal.json`,
`logs/` (per-call log + `cost-ledger.csv`). Override with
`ALTERED_STATES_TEMPORAL_PATH`.

## Failure semantics

API down / rate limit / malformed JSON retry 3× with exponential backoff
(2s/8s/32s). A request refused for who we are (401/403) is not retried, and
no request runs past 180 seconds. Terminal failure writes a "silence" entry
into the journal so the character "remembers" it went dark.

## References

- `README.md` — full operational guide
- `VAULT-INTEGRATION.md` — Obsidian integration notes
- `references/example-experiment.md` — sample experiment output

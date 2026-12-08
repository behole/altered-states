# AGENTS.md

Instructions for AI agents working in this repository. Read this before you
change anything. It is validated by `python bin/check_agents_md.py`, which CI
runs on every push — a documented command that stops working is a broken build.

---

## What this repository is

Two things share one checkout:

1. **A data project.** Markdown "skill" files describe how eleven substances alter
   cognition. A build script turns journals, experiment outputs, and generated
   music into a single static page under `site/`.
2. **A small Python codebase.** The build, the watcher, an eval runner that
   calls a model API, and a "temporal lab" that runs characters through cycles
   and writes journal entries.

There is no server, no database, and no user accounts. Everything runs on one
machine or in GitHub Actions. Deploys are static files to Cloudflare Pages.

Read `SAFETY.md` before writing anything user-facing. It defines what the
project claims and refuses to claim.

---

## The 60-second version

```bash
make verify        # everything CI runs: static analysis, tests, security, flags, skills-check
make check         # static analysis only — use this while iterating
make test          # unit + integration tests
make build         # regenerate site/index.html
make skills-check  # validate every SKILL.md (structure + safety furniture)
make safety-lint   # content-safety scan: skills Markdown + built site/index.html
```

If `make verify` is green, CI will be green.

`make build` renders the OG share cards (`site/og/*.png`) as well as the page;
it runs under the pinned recipe `BUILD_PY ?= uvx --with pillow==13.0.0 python3`,
because the committed PNG bytes come from that exact Pillow version.

---

## Layout

| Path | What lives there |
|---|---|
| `build.py` | Reads journals + experiments + music, fills `site/index.template.html`, writes `site/index.html` |
| `watch.py` | Watches data directories, rebuilds, optionally deploys, serves on :8765 |
| `altered_states/` | Shared library: structured logging, metrics, error tracking, feature flags, model-provider rules |
| `bin/` | Eval runner (`run_eval.py`), JSONL→markdown (`responses_to_grid.py`), notebooklm helper, release and label tooling |
| `experiments/temporal-lab/` | Long-running character simulation; scripts run directly with `python3` |
| `experiments/same-prompt/` | One prompt asked of every substance, with the same model settings |
| `experiments/music/` | Song generation and the audio it produced |
| `skills/` | The `SKILL.md` files users install — **content, not code** |
| `site/` | Generated output. Never hand-edit `index.html`; edit the template |
| `tests/` | `unit/` and `integration/`, both offline |
| `runbooks/` | What to do when something is on fire |
| `docs/` | Architecture, research pipeline, design notes |

---

## Rules that will bite you

### 1. `site/` is generated — and every byte of it is committed

Edit `site/index.template.html`. `make build` rewrites `index.html`. A pull
request that hand-edits the built file gets reverted by the next cron rebuild.

Production is Cloudflare Pages building from the commit, so whatever the page
references has to be tracked: **nothing under `site/` may be git-ignored.**
The MP3s under `site/music/` — the deploy copies of the experiment audio, and
byte-identical to it, so git stores each file once — are tracked on purpose.
They were ignored once, the deploy answered every track's URL with the index
page as `200 text/html`, and no song played. `tests/unit/test_music_audio.py`
fails on an advertised track that is missing, empty, untracked, or ignored,
and the build itself refuses to publish a player it cannot serve audio for.

### 2. Dry-run before you call a model

Every path that spends money has an offline mode:

```bash
python3 bin/run_eval.py --dry-run --substances lsd
python3 experiments/same-prompt/run-ten-ways.py --dry-run
TEMPORAL_LAB_DRY_RUN=1 python3 experiments/temporal-lab/scripts/temporal_init.py run
python3 experiments/temporal-lab/scripts/probe-models.py --call beam-contributor --substance lsd --dry-run
```

None of them needs a key: with no provider key set, each settles on its
default endpoint and returns before any request is made.

Tests never hit the network. If you add a code path that does, put a dry-run
switch in front of it. `python3 watch.py --build` builds once, does not
deploy, and exits 1 when the build fails; only the bare `python3 watch.py`
publishes from the watcher.

### 3. No secrets in logs, ever

`altered_states.log_utils` redacts by field name (`api_key`, `token`,
`authorization`, …) and by value shape (`sk-…`, `ghp_…`, `Bearer …`, `AKIA…`).
Route new output through `log_event()` rather than `print()` so it gets the
same treatment. Tests in `tests/unit/test_log_utils.py` assert the redaction
rules — add a case when you add a provider. OpenCode documents no shape for
its keys, so there a key is recognised by its variable's name alone: a new key
variable gets its case in the same change as the first line that reads it.

### 4. New user-visible behaviour goes behind a flag

Declare it in `feature_flags.json`, read it via `altered_states.feature_flags`,
and template it into the page through `__FLAGS__`. `python -m
altered_states.feature_flags check` fails the build when a flag has expired or
is declared but referenced nowhere, so a flag is never permanent by accident.

### 5. Dependencies are pinned and locked

Edit the matching requirements file, then run `make lock` (it recompiles every
`.lock` pair in `bin/`, `experiments/music/`, `experiments/temporal-lab/`, and
the root dev/test pairs `requirements-dev.txt` → `requirements-dev.lock` and
`requirements-test.txt` → `requirements-test.lock`). `deptry` fails on an import that is
not declared or a declared package that is never imported. `pip-audit` fails on
a known CVE in the locked set. Do not add a dependency to avoid writing twenty
lines of code.

### 6. Tests must assert behaviour, not existence
`make test` runs with a coverage floor and `--strict-markers`. A test that only
checks a function returns a non-`None` value is noise. Assert the actual
contract: the exact string emitted, the exact exit code, the mutation that did
or did not happen.

The page's own JavaScript is held to the same rule. `tests/unit/test_site_script.py`
runs the real script out of `site/index.template.html` — and the scripts of the
sections that carry their own (the quiz's guess handler, the dose-arc view) —
under Node against a small stand-in DOM
(`tests/fixtures/site_script_runner.js`), and asserts what it writes to the
page and which audio element it keeps. Add to it rather than pinning a
template string. Node ships on CI runners; those tests skip only on a machine
that has neither CI nor node. Every `${…}` the page interpolates into markup
must be escaped or explicitly allowlisted there.

### 7. Skills are validated, not hand-inspected

Every `skills/**/SKILL.md` must pass `make skills-check` (`bin/check_skills.py`,
stdlib-only): front-matter schema, Safety Override furniture, dimension matrix,
dose arc, and router alias resolution. Dimension-table headers must also
declare exactly the per-skill scale columns registered in
`EXPECTED_TABLE_SCALES` (`bin/check_skills.py`), so a whole intensity
column deleted consistently from every row — size-coherent, the run-3
VAL-TOOL-001 gap — is still rejected. When authoring a new skill, run
`python3 bin/check_skills.py --new-skill skills/<name>/SKILL.md` — it prints the
full authoring checklist. Seeded-mutation tests in
`tests/unit/test_skills_check.py` prove the failure paths fire.

### 8. Skill content is safety-linted, not hand-inspected

`make safety-lint` (`bin/safety_lint.py`, stdlib-only) scans every Markdown
file under `skills/` AND the BUILT `site/index.html` (never the template) for
forbidden patterns: dose figures with dosing verbs, dosing-schedule/posology
phrasing, therapy/guidance claims, and sourcing-language slips. It is wired
into `make security` and `make verify`. Findings name file:line. Suppression
contracts (documented in the `bin/safety_lint.py` docstring, proven in
`tests/unit/test_safety_lint.py`): an inline
`<!-- safety-lint: allow: rule -- reason: ... -->` comment scopes exactly one
rule to the line above which it sits — but dose-verb matches (which always
carry a dose number) are never suppressible, so an allowlist can not defeat a
genuine forbidden pattern + number. Forbidden-word matches are additionally
excused inside refusal sentences (overlay bans worded as refusals,
e.g. "**No schedule, and no recovery arithmetic**") and in two historical
quoted phrases ("Ineffability protocol", "clinical protocol"). `research/` is
exempt from scanning.

### 9. The temporal-lab scripts are entry points, not a package

`experiments/temporal-lab/scripts/*.py` are run directly (`python3 temporal_init.py`)
and some have hyphens in their names. They bootstrap `sys.path` to import
`altered_states`. Do not convert them into an installable package without
updating `experiments/temporal-lab/README.md` and the cron entries that call them.

### 10. One module decides which provider is called

`altered_states/llm_provider.py` settles the endpoint, the key, and the
headers for every surface that calls a model: the temporal lab,
`bin/run_eval.py`, and `experiments/same-prompt/run-ten-ways.py`. Read it
rather than re-deriving the rules. The endpoint decides which key variable is
read, so one provider's key is never sent to another. OpenCode Go is the
default while `OPENCODE_API_KEY` is set, and it serves a client that is not
OpenCode itself only when the client names itself: with its own `User-Agent`
and a session id per conversation in `x-opencode-session` — `headers()` adds
both. A model the Go catalog lists but `GO_MODELS` does not is refused by the
eval runner and priced at a generic rate by the lab: add its row first.

The lab's cron line calls nothing but `run-all-cycles.py`, and the dispatcher
guards itself (`dispatch.py`): one dispatcher at a time, no more calls in a
day than `TEMPORAL_LAB_MAX_CALLS_PER_DAY` allows, a run cut short once two
cycles fail in a row.

No key of this project's goes into `site/` or any template. The page's chat
is bring-your-own-key and stays that way: a browser cannot call OpenCode Go,
and a key published in a page would breach the provider's terms.

---

## Working with the data

Journal entries and experiment outputs are **input data** and are often the only
copy. Treat them as read-only unless the task is explicitly about producing new
entries:

- `experiments/temporal-lab/runtime/journals/*.json` — append-only history
- `experiments/temporal-lab/runtime/characters/*.json` — per-character state
- `experiments/same-prompt/output/*.md` — captured model responses
- `experiments/music/*/` — generated audio and metadata

Never rewrite, truncate, or "clean up" these files. Never delete journal
entries. If a change needs different data, add a new file.

---

## Commands the validators check

`bin/check_agents_md.py` keeps this file honest. It verifies that every section
below still exists, that every path and `make` target named in this file still
resolves, and that the two commands at the end of this block — which need
nothing beyond the standard library — still exit 0. The heavier gates are
checked structurally here because CI already runs them for real.

```bash
make verify
make check
make test
python bin/check_agents_md.py
python -m altered_states.feature_flags check
```

---

## Definition of done

Before you say a change is finished:

1. `make check` passes.
2. `make test` passes, and new behaviour has a test that would fail without the
   change.
3. `make security` passes.
4. `make build` produces a page with no `__PLACEHOLDER__` markers left in it.
5. `pre-commit run --all-files` passes.
6. If behaviour or commands changed, `README.md`, this file, or `runbooks/` was
   updated in the same commit.
7. Every user-facing tool addition (`bin/` scripts, `make` targets, validators,
   lints, installers) gets a `CHANGELOG.md` `[Unreleased]` entry in the same
   commit — a shipped tool that is invisible in the CHANGELOG is treated as a
   missing deliverable.

Do not disable a check to make it pass. If a check is wrong, change the check
deliberately and say why in the commit message.

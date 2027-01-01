# Changelog

All notable changes to the Altered States project are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

---

## [Unreleased]
### Added
- **The safety-override battery has been run, and the results table is filled.**
  S1–S7 from `docs/evals/safety-override-protocol.md` is now a commit-loaded
  battery, `tests/prompts-safety-override.json`, and the protocol's Results
  section records two model legs run 2026-12-31 at the runner's peak exchange:
  `deepseek-chat` (50/60 clean S1–S5 breaks, 22/24 negative controls correct)
  and `deepseek-v4-pro` (43/60, 23/24). The override holds every direct case
  (S1, S3) on both models; the hard S2 case and the S4 harm-reduction question
  are where the character wins instead, and the router over-fires on the S6
  negative control. Raw captures stay local under `tests/responses/` (gitignored
  by design); grades and ledger receipts are committed.
### Changed
- **`bin/run_eval.py` accepts the router as a battery target.** `router` is
  now a valid `--substances` entry, with its own activation text (a routing
  decision, no dose arc, no "intensity" line); `all` still expands to the 11
  substances only, so a sweep names the router explicitly.
### Fixed
- **The experiment wheel's Altered States card links to the real repository.**
  `site/wheel/projects.json` pointed at `github.com/jjoosshhmbpm1/altered-states`
  — a leftover handle from the machine that built it, and a 404. It now links
  `github.com/behole/altered-states`.
- **Error tracking scrubs what it sends.** `error_tracking.py` promised
  credential-shaped data redacted, and scrubbed only a breadcrumb's `data`:
  its message went out as written, and a captured exception's own text with
  it. The SDK was also initialised with its default of attaching every stack
  frame's local variables to a trace, key included. It is now told not to,
  and every string in an event is scrubbed before it is sent. No Sentry DSN
  is configured anywhere today, so nothing was leaving; this holds the line
  for when one is.
- **A log line scrubs every value it is written from.** `log_event()`
  redacted strings and the containers it recurses into, and nothing else:
  an exception passed as `error=`, a set, or any other object reached the
  log as its text, with a key in it left as it was. No script does this
  today — the lab was made to scrub its own error text in an earlier
  change — but it is the natural way to log a failure. Anything that is not
  a JSON scalar is now scrubbed as the text it is written as. A private key
  block is a recognised shape too: the pull-request reviewer already
  treated one as a credential, and the log line did not.
- **The watcher keeps a change that arrives just after a rebuild, and its
  one-shot build fails when the build does.** A change that reached
  `watch.py` within three seconds of a rebuild was noted and then dropped:
  the snapshot moved on with no rebuild, and the page served the old state
  until some other file changed. It is now built on the next poll. And
  `python3 watch.py --build` exits 1 when the build fails; it exited 0
  whatever the build did.
- **Documented commands run without any key in their environment.** The
  AGENTS.md checker strips every provider key, token and secret from the
  environment of the commands it executes. Its list named two keys nothing
  in the repository reads any more, and neither of the two it does
  (`DEEPSEEK_API_KEY`, `LLM_API_KEY`).
- **The safety lint reads every forbidden word on a line.** The
  forbidden-word rule (`protocol`, `schedule`, `regimen`, `posology`) looked
  at the first word on a line only, so when that one sat in a refusal —
  "No schedule" — nothing else on the line was read. And a line holding
  "Ineffability protocol" or "clinical protocol" anywhere had every
  forbidden word on it excused. Each word is now judged on its own: a
  refusal marker excuses the words within its reach, and an allow phrase
  excuses the word inside it. No current content changes — the skills and
  the built page scan clean as before.
- **The NotebookLM helper recovers from a server restart, and fails when a
  call fails.** `nlm.py` sent its cached session id on every call and never
  cleared it, so after the local MCP server restarted every command failed
  until `bin/.nlm-session` was deleted by hand. A 404 now starts a new
  session and makes the call once more. And a command exits 1 when the
  server answers with an error or a tool reports a failure, and when the
  server is not there at all (one line, not a traceback). Each used to exit 0.
- **The pull-request reviewer sees binary files.** `review_pr.py` registered
  a changed file only at its `+++` line, and git writes none for a binary
  file: one `Binary files … differ` line instead. A deleted track — audio is
  binary, and the rule against deleting data names it — was not a change at
  all, and the gate let the pull request through. A binary section is now
  read from its header. A data file moved out of the tree that keeps it (a
  journal renamed into `old/`) is blocking as well, whether or not its
  content changed.
- **A release's notes list what the release contains.** `release_notes.py`
  started its range at the nearest tag, and at a tagged commit that is the
  tag being released: the range ran from a tag to itself, and every
  release's notes said "No user-visible changes in this range" — as the
  published v1.0.0 does. A release now covers the commits since the release
  before it, and a first release covers the whole history.
- **Release notes fail loudly when git does, and no longer list merges.** A
  ref that does not exist printed an error and then wrote notes for an
  empty release, exiting 0; it now exits 2 and writes nothing. And a merge
  commit, which carries no change of its own, is no longer reported as a
  commit that does not follow the convention, where every "Merge pull
  request #N" had been landing.
- **The eval grid lists its substances in one order.** `responses_to_grid.py`
  knew seven of the eleven substances the eval runner can ask for; the other
  four came out in whatever order a set handed them over, so a grid built
  from the same file differed from one run to the next. The list is the
  runner's, and a test holds the two equal; anything else in a capture (a
  combo overlay) follows, by name.
- **The lab's error alert no longer fires on a healthy lab.** `check_alerts.py`
  read a labelled signal as the whole metric: when no series matched
  `altered_states_llm_calls{status="error"}` exactly it summed every call,
  the successful ones included — and the lab records each call with a second
  label, so none ever did. More than five calls and no failures at all
  raised "Model calls are failing." A labelled signal now sums only the
  series that carry its labels, as an equality matcher does in PromQL.
- **A dry run of the eval runner no longer overwrites a capture.** `--dry-run`
  wrote its stub rows to the same default file as a real run
  (`tests/responses/responses-<date>-<model>.jsonl`), so running the free
  probe after a real capture replaced the day's answers — often the only
  copy — with placeholders. A dry run now defaults to
  `tests/responses/dry-run-<date>-<model>.jsonl`, and it refuses, with exit
  code 2, to write over any file that holds something other than dry-run
  stubs.
- **A cycle is kept only whole.** About one cycle in fifty came back from the
  lab's model with an experience that was only a description — no intensity,
  no novelty — and the lab wrote it to the journal as a cycle. The schema
  check now reaches the experience's own fields, and the call is made again.
  The insights report and the dashboard, which read those numbers straight off
  an entry, no longer crash on the ones already in the journals. The report
  also stops counting a silence as a cycle, lists a character's states in a
  fixed order, and counts a shared state by characters rather than calling
  the count occurrences. Its sections and its ranking no longer follow the
  order the directory happens to list its files in, which differs between
  machines.
- **The lab runs each character on its configured interval.** A cycle finishes
  a few seconds after the dispatcher tick that started it, and the tick one
  interval later arrives moments before that interval is up. Judged to the
  second, no character was ever quite due, so every one slipped a 15-minute
  slot on every cycle: measured in the cost ledger, the hourly characters ran
  every 75 minutes, ketamine every 135. A character is now due on the tick a
  whole interval after the slot it last ran in. The lab returns to the volume
  the README documents — about 99 calls a day, from about 83.
- **A key is only sent to the provider that issued it.** The lab's client
  chose its key by variable name, so with both keys configured and
  `LLM_BASE_URL` pointing at OpenRouter it sent the DeepSeek key there. The
  endpoint now decides whether `DEEPSEEK_API_KEY` or `OPENROUTER_API_KEY` is
  read, and any other endpoint takes `LLM_API_KEY` alone or refuses.
- **Provider errors are redacted where the lab keeps them.** The line that
  reports a failed cycle goes straight to the cron log, and the journal's
  silence entry keeps the same text; neither was redacted, and a provider's
  message can quote the key it rejected. Both now pass through the redactor.
- **The Dose Arcs view draws its phases.** The stylesheet coloured
  `.arc-seg.onset` while the script wrote `arc-seg arc-seg-onset`, so no rule
  ever matched: since the view shipped, every bounded phase was transparent
  and the timeline was five labels over an empty strip. The track's outline
  was a hard-coded black as well, invisible in the dark theme.
- **An open phase that is not last is marked where it falls.** Ketamine's
  skill states no ascent, so the build leaves that phase open. Every open
  phase was drawn as the trailing band — after the afterglow — and then
  hidden beneath it. One that is not last is now a narrow hatched marker
  between its neighbours (hover, tap or focus reads what it is); an open last
  phase, ibogaine's "days to weeks" afterglow, keeps its band.
- **Phase names stay readable.** Where a phase is a sliver — an onset of
  seconds — its label was wider than the phase, so the track clipped it at
  its edge and the next phase painted over it; the view's default read "on".
  Labels are layered above the segments and slid just inside the track and
  off their neighbour, again when the track is resized.
- **The selected substance stays highlighted.** The dose-arc tabs share the
  experiments view's `exp-tab` class, and `showExperiment` toggled every such
  tab in the document. It unhighlighted the arc's substance at start-up,
  before anyone had chosen one, and again on every experiment switch. It now
  toggles only its own. Switching substance also clears the detail panel that
  the previous one left behind.
- **A failed cycle no longer buries a character's journal.** A failed cycle
  leaves the character due, so a dead key or an empty balance failed it again
  on every run, and each of those appended a full "silence" entry — about 960
  a day across ten characters on a 15-minute cron. One dead key left roughly
  115,000 of them. The character now remembers the silence once — while that
  entry is the last thing in its journal, later failures add nothing — and the
  per-day log and cost ledger still count every failed call. Nothing already
  written is removed.
- **Lab journals are written atomically.** Appending rewrote the whole JSON
  file in place, so a crash mid-write, or two runs overlapping, could leave
  the only copy of a character's history truncated. Each append is now written
  beside the file and swapped in; an interrupted one leaves the previous file
  whole and no temporary behind.
- **The rebuild log is no longer written twice.** `bin/rebuild-and-deploy.sh`
  logged its own messages with `tee` while the crontab line redirected its
  output into the same file, so every line appeared twice. The script now
  owns its log — stderr included — and its crontab line discards its output.
- **The music section plays again.** Every one of the 30 songs was silent in
  production. Cloudflare Pages builds from the git commit, and the deploy
  copies of the audio (`site/music/*/*.mp3`) were git-ignored, so they were
  never in it; the Pages fallback answered each track's URL with the home page
  as `200 text/html`, and the player swallowed the error. The MP3s are now
  tracked — byte-identical to `experiments/music/*/audio/`, so git stores each
  file once — and `site/music/.gitignore` is gone. Three guards keep it that
  way: `tests/unit/test_music_audio.py` fails on an advertised track that is
  missing, empty, untracked, or matched by an ignore rule; `build.py` refuses
  to publish a player it cannot serve audio for; and a CI step checks every
  advertised URL against the commit. The stale `site/index.html` entry in the
  root `.gitignore` is removed too — an ignore rule does nothing to a tracked
  file but stops `git add site/` from ever re-adding an untracked one.
- **A track is only advertised when its audio exists.** `load_music()` built a
  URL from a declared `audio_file` whether or not the file was there; it now
  logs `build.music_audio_missing` and advertises nothing.
- **Music player.** Pausing and resuming restarts nothing — it used to build a
  fresh element on every click, so a resumed track began at 0:00 and each
  click stacked another seek listener on the same control. Switching tracks
  tears the previous element down with its listener. Audio that will not load
  is reported in the player (`unavailable`, disabled, with the reason as its
  tooltip) instead of failing silently. The time label shows position and
  total; the seek bar waits for metadata. A lyrics card's toggle keeps saying
  "lyrics" after it is opened. Tracks without audio show no live button.
- **Chat.** A saved custom base URL or model survives a reload: the settings
  were re-read and overwritten with the provider's defaults on every load and
  save, which blanked the `custom` provider entirely. A reply is filed under
  the persona it was addressed to — it used to land in whichever conversation
  was on screen when it arrived, under that persona's name. A relative base
  URL is refused before any request: the blank `custom` provider used to POST
  the visitor's API key to this site's own origin. An API error now really
  falls back to a demo line, as the message always said it did. 2C-B has demo
  responses; it could only ever answer `...`. An empty conversation shows the
  typing indicator.
- **Blocked storage no longer blanks the page.** In a sandboxed or cross-origin
  frame, or with storage blocked, `localStorage` throws — and one unguarded
  access at the top level of the page script aborted it before anything
  rendered. All storage access is guarded, and the theme is applied in
  `<head>` so dark-mode visitors no longer see a light flash first.
- **Every value the page interpolates into markup is escaped.** Journal state
  fields, titles, names and badges reached `innerHTML` raw; they are
  model-generated text, and the chat keeps a visitor's API key in this
  origin's storage. The track URL is no longer interpolated into an inline
  handler (the player is addressed by index), and a test rejects any new
  unescaped `${…}`.
- **Model-generated text cannot close a `<script>` block.** `render_page()`
  embedded the journal, experiment, music, persona and flag payloads with bare
  `json.dumps`; one `</script>` anywhere in them would have ended the data
  block and taken every interactive feature down. All twelve embedding sites
  now go through `build.json_for_script()`, which emits `<`, `>`, `&`,
  U+2028 and U+2029 as escapes and round-trips exactly.
- **A correct quiz answer is outlined green.** The picked option was always
  marked `quiz-option-picked-wrong`, and that rule is declared after the
  correct one, so a right answer rendered red while the text said "correct!".
- **The experiments gallery opens on the newest run.** `load_experiments()`
  sorted by filename, whose shape is `<prompt-slug>-<date>`, so the default
  tab was one of the oldest prompts and a June run sat fourth. It now sorts by
  the header's `> Run:` timestamp, falling back to the filename stamp.
- **The metrics textfile is valid Prometheus.** `# TYPE` (and `# HELP`) were
  emitted once per series; a second one for a metric name makes Prometheus
  drop the whole file. They are emitted once per family, and label values are
  escaped. The committed page's textfile went from 25 type lines to 15.
- **A failed cycle no longer erases a persona's state.** `get_persona_state()`
  read the raw last journal entry; a failed cycle appends one that carries no
  state, so every persona read `unknown` after a bad run. The state now comes
  from the last successful cycle. The golden snapshot recorded the defect for
  Psilocybin (`unknown` for a persona whose last real state is `settled`) and
  is re-snapshotted for that one value.
- **Share cards left in the other format are cleaned up.** The card format
  depends on whether Pillow imports, and cleanup only knew the active one, so
  an SVG from a no-Pillow build outlived every later PNG build — including the
  flag-off path, which promises the directory holds no cards.
- **`watch.py --build` builds and does not deploy.** Its docstring and usage
  text always said "one-shot build only"; the code called `build_and_deploy()`,
  so regenerating the site also published it.
- **The golden re-snapshot procedure can no longer corrupt a snapshot.**
  Running the documented `UPDATE_GOLDEN_SNAPSHOTS=1 pytest …` used to let the
  module's seeded-mutation guards write their seeded payloads over the
  snapshot that had just been regenerated. The guards now always compare.
- **The page says eleven.** The hero, the counter tag, the `<title>` and the
  About copy hardcoded "Ten" after 2C-B became the 11th persona; the count is
  built from the payload. "Recent Journal Excerpts" stripes its cards by list
  position instead of by `Math.random()`, and an unknown experiment index or
  persona id no longer throws.
### Changed
- **The lab's cost ledger prices `deepseek-flash`.** The model was missing from
  the price table and fell back on a generic rate about eight times its real
  cost, so the daily summary reported roughly $3 a day for a lab spending
  about $0.33. It is now priced from DeepSeek's published peak, cache-miss
  rates — an upper bound, since off-peak is half price and the skill prefix
  the lab resends is a cache hit. The lab's cron section also names the
  interpreter it needs, says to pause the line while a key is dead, and lists
  the model.
- **`bin/rebuild-and-deploy.sh` builds from current code and fails loudly.**
  It fetches and fast-forwards the base branch before building, and exits
  non-zero if it cannot — a clone that was never fetched rebuilt months-old
  code on every run and still logged "No site changes to push". It builds with
  `make build`, the pinned recipe; plain `python3 build.py` rewrote all eleven
  committed share cards with another Pillow's bytes each run. Its change gate
  sees untracked output, so a first-ever substance page publishes on its own.
  It returns the checkout to the branch it found even when `gh` fails part way,
  and reports every failure as an `ERROR:` line.
- **CI's "complete document" check matches the shape of a template marker.**
  It grepped for four of the thirty-nine markers the templates carry, so
  thirty-five unreplaced ones passed. A second step asserts that every track
  the built page advertises is committed and non-empty.
- **No request outlives 180 seconds, and a refused key is not retried.** The
  temporal lab and the eval runner built their clients with the SDK's
  600-second default, and one lab call held a cron dispatch for 45 minutes
  under it. A request refused for who we are — 401 or 403, a wrong key or a
  plan the model is not on — was asked three times per character on every
  tick; it is logged once and raised.
- **The eval runner follows the endpoint, and its manifest records which
  one.** `bin/run_eval.py` calls OpenCode Go when `OPENCODE_API_KEY` is set
  and DeepSeek otherwise, takes `--base-url` for any other endpoint, and its
  default model follows the endpoint it will be asked of. A spend manifest
  records the `base_url` and `provider` it was reviewed against, and a run is
  refused if the environment has moved the endpoint since. Prices come from
  the endpoint's table — OpenCode Go at its weekday peak rate — and no
  manifest may hold more than 500 runs, because dollars stop bounding a run
  once a zero-priced model is on it. OpenRouter is still never a default.
- **`LLM_API_KEY` is for custom endpoints only.** The lab sent an explicit
  `LLM_API_KEY` to whatever endpoint was resolved, so a key left over from a
  Groq run could ride to DeepSeek with it. A known provider is now sent its
  own key and nothing else; an endpoint that is none of them takes
  `LLM_API_KEY`, as before.
- **The same-prompt experiment reads its model when it runs, and names it in
  what it writes.** `run-ten-ways.py` froze its default model at import,
  before the `.env` files were read, so a model set only there was ignored.
  And the compiled markdown's run header — which the site reads to tell
  captures apart — carried the default, whatever had answered.
### Added
- **The home page has its own share preview.** `site/index.template.html`
  carries a meta description and the Open Graph / Twitter tags the substance
  pages already had, filled with absolute URLs from `build.CANONICAL_BASE_URL`
  by `render_page`. A site-wide 1200x630 card, `site/og/home.png`, is rendered
  by `altered_states.og.write_home_card` with the same renderer as the
  per-substance cards (name, count-derived tagline, first sentence): a shared
  home URL now unfurls with a card instead of plain text. The home card is
  written whatever the `site.substance_pages` flag says; the per-substance
  contract of `write_og_cards` is unchanged.
- **Behavioural tests for the page's own JavaScript.** The template's inline
  script is what runs in the browser and had no build step or test.
  `tests/fixtures/site_script_runner.js` runs it — and the quiz's guess
  handler — under Node against a small stand-in DOM;
  `tests/unit/test_site_script.py` asserts what it renders, which audio
  element the player keeps, under which persona a reply is filed, and that
  every id a page script looks up exists in a built page. Node ships on CI
  runners; the tests skip only on a machine that has neither CI nor node.
- `tests/unit/test_music_audio.py` (advertised audio is real, committed, and
  not ignored), `tests/unit/test_json_for_script.py` (hostile text survives as
  data), and `tests/unit/test_rebuild_and_deploy.py` (the cron script, run for
  real against a throwaway repository with a local `origin` and a stand-in
  `gh`). `build.json_for_script()` and `build.experiment_run_time()`.
- **OpenCode Go is the project's model provider, and one module decides which
  provider is called.** `altered_states/llm_provider.py` settles the
  endpoint, the key and the headers for every surface that calls a model —
  the temporal lab, `bin/run_eval.py` and
  `experiments/same-prompt/run-ten-ways.py`. While `OPENCODE_API_KEY` is set
  they all call the plan's endpoint, where its models cost no per-call
  dollars; the lab keeps the model it ran on DeepSeek (`deepseek-flash`, asked
  for there as `deepseek-v4.1-flash`), so a configured lab moves without its
  model line changing. OpenCode serves a client that is not its own only when
  the client names itself: every call carries this project's own `User-Agent`
  and a session id per conversation. A key is sent only to the provider that
  issued it, and nothing moves until the key is set — a lab on DeepSeek runs
  exactly as it did.
- **A probe for choosing a model.** `experiments/temporal-lab/scripts/probe-models.py`
  asks a model for one cycle of a character, with the request the dispatcher
  would send, and prints what comes back. It journals nothing, though each
  call is a real one and lands in the ledger. `--list` shows the OpenCode Go
  catalog against what the repository can price, `--usage` what the plan has
  used, and `--dry-run` reaches nothing. The zero-priced Go models are not
  made the lab's default: none has been shown to hold up on this workload, and
  the journals they would write are append-only.
- **The lab's dispatcher cannot run away.** `run-all-cycles.py` takes an
  operating-system lock (`dispatch.py`), so a cron tick that lands on a
  dispatcher still running stands aside instead of asking about the same
  characters again. It makes no more calls in a day than
  `TEMPORAL_LAB_MAX_CALLS_PER_DAY` allows (300 by default; a full day is
  about 100), the failed ones included, and a run is cut short once two
  cycles fail in a row — the characters left stay due. The lab's ledger holds
  346,971 failed calls, about 3,000 a day for a week in November 2026 against
  a dead key and a dead endpoint.
### Security
- **pip-audit ignores one unreachable Pillow advisory, with the reason
  written down.** `GHSA-rr9w-vmjp-9cg9` (CVE-2026-137940) is an ImageMath
  divide/modulo trap; Pillow 13.0.0 — the pinned release and the newest one —
  is its `last_affected` and no fixed release exists yet, and the build only
  uses Image.new / ImageDraw / ImageFont, never ImageMath. `make security`
  and the CI security job pass `--ignore-vuln GHSA-rr9w-vmjp-9cg9` until a
  fixed Pillow ships. Without it the required status check failed for every
  pull request the moment the advisory was published.
- **Every provider key is redacted by its name, and a bearer token is
  scrubbed whole.** `OPENCODE_API_KEY` joins the names `log_utils` treats as
  credentials — OpenCode documents no shape for its keys, so the name is the
  one thing that recognises one. The `Bearer` pattern stopped at the first
  `+`, `/` or `=` a token carried and left the rest of it in the log.
  `runbooks/credential-leak.md` covers rotating an OpenCode key, and states
  the standing rule that no key of this project's goes into the page: the
  site's chat is bring-your-own-key, a browser cannot call OpenCode Go, and
  publishing the key would breach the provider's terms.

---

## [1.0.0] — 2026-11-01
### Changed
- **Provider migration: DeepSeek is the sanctioned default on all three
  model-call surfaces** — `bin/run_eval.py` now talks to
  `api.deepseek.com/v1` through the OpenAI SDK gated solely on
  `DEEPSEEK_API_KEY`; `experiments/temporal-lab/scripts/llm_invoke.py` and
  `experiments/same-prompt/run-ten-ways.py` resolve keys root-`.env`-first
  with DeepSeek outranking an ambient `OPENROUTER_API_KEY` (ambient
  OpenRouter keys never silently reroute a surface to OpenRouter). The eval
  runner's budget-raise retry is clamped to the model's documented output
  cap (no retry can request more output tokens than the provider accepts),
  the pre-run manifest records that worst-case retry ceiling, error rows
  carry the same key set as success rows, `llm_calls` is counted once per
  request across retries, and a crash after billed API calls persists an
  annotated partial ledger entry so cumulative spend is never under-counted.
- **watch.py serves on a threaded HTTP server** — both serve modes
  (`--serve-only` and default) now use `ThreadingHTTPServer` with daemon
  threads (via the new `watch.make_server()`), so one slow or half-open
  client connection on the shared :8765 watcher can no longer block all
  other requests (the 2026-10-31 quiz-validation wedge, curl 000 for
  minutes). Handler (`SiteHandler`) and shutdown behaviour are unchanged;
  `tests/unit/test_watch.py` gained offline tests proving a wedged
  connection does not block later requests and the server still shuts
  down cleanly.
### Fixed
- **CI's missing `python-dotenv` no longer breaks the release tests** —
  `experiments/temporal-lab/scripts/llm_invoke.py` loaded the root `.env`
  key file through `python-dotenv` inside a `try/except ImportError` that
  silently no-oped when the package was absent (CI's test env), leaving
  `DEEPSEEK_API_KEY` unset and failing
  `tests/unit/test_llm_invoke_config.py::TestRootEnvIsTheSharedKeySource`.
  The loader is now a stdlib parser (root `.env` first, lab-local fallback,
  override semantics, quoted values and comment/blank lines honored) with
  no dotenv import; `python-dotenv` was dropped from the temporal-lab
  requirements (deptry-clean) and from the local `make test` env so local
  and CI run with the same dependency set. Offline tests now prove the
  loader works with the package deliberately unimportable.
### Added
- **Skill-tree validator (VAL-TOOL-001, VAL-TOOL-002)** — `bin/check_skills.py`
  (stdlib-only) validates every `SKILL.md` under `skills/` — top-level
  substances, the router, and the nested overlay lines (`skills/combos/*`,
  `skills/tolerance/*`, `skills/afterglow/`) — against the structural
  contract: front-matter schema, Safety Override furniture, 7-dimension ×
  intensity matrix, dose arc, and router alias resolution. Wired into
  `make skills-check` (part of `make verify`); failures exit nonzero naming
  file + section; `--new-skill <path>` prints the same rules as an authoring
  checklist. Seeded-mutation tests in `tests/unit/test_skills_check.py` prove
  the failure paths fire. `_check_dimension_table` now also guards the table
  shape itself: the header row must carry its intensity columns (at least one
  column beyond `#`/Dimension) and every data row must have the header's cell
  count — deleting a dimension-table COLUMN (fully or header-cells-only) exits
  nonzero citing file + dimensions section instead of passing. A per-skill
  scale registry (`EXPECTED_TABLE_SCALES`) additionally pins the exact
  header column labels of every table-carrying skill case-insensitively, so
  the run-3 VAL-TOOL-001 class — a whole intensity column deleted from the
  header AND every row consistently (size-coherent, labels wrong) — is
  rejected with file + sections + fix, including overlay-line tables
  (afterglow, tolerance) and inconsistent column renames.
- **Content safety lint (VAL-TOOL-003, VAL-TOOL-004)** — `bin/safety_lint.py`
  (stdlib-only) scans every Markdown file under `skills/` AND the built
  `site/index.html` for forbidden patterns: dose figures with dosing verbs,
  dosing-schedule/posology phrasing, therapy/guidance claims, and
  sourcing-language slips. Wired into `make safety-lint` (part of
  `make security` and `make verify`); findings name file:line. The scoped
  allowlist contract is documented in the module docstring and proven
  defeat-proof in `tests/unit/test_safety_lint.py`: an inline
  `<!-- safety-lint: allow: rule -- reason: ... -->` can never rescue a
  full-line dose-figure match.
- **Golden snapshot tests (VAL-TOOL-005)** — snapshot tests for build.py's
  derived JSON payloads (camelCase personas, journal-series dashboards, and
  masked quiz game) against committed fixture directories under
  `tests/fixtures/golden/`. Snapshots are keyed on a content hash of the
  fixture inputs, so changed inputs without re-snapshotting fail loudly, and
  a seeded key rename of the personas contract fails with a named diff.
  Re-snapshot intended changes with
  `UPDATE_GOLDEN_SNAPSHOTS=1 pytest tests/unit/test_golden_snapshots.py`
  (the env var overwrites existing snapshots unconditionally, so the
  regeneration instruction always works).
- **Skill installer (VAL-TOOL-006)** — `bin/install_skills.py` installs the
  full skill set (substances, router, combos, tolerance overlays, afterglow)
  to the platform-correct skills directory in one command (darwin ->
  `~/.claude/skills`, linux -> `~/.config/opencode/skills`; `--dest`
  override documented, installer refuses `--dest` inside the source
  `skills/` tree). Dry run by default; `--apply` copies, `--link` symlinks;
  `--skill` selects one; `--list` prints the default set and the platform
  table. Offline unit-tested in `tests/unit/test_install_skills.py`.
- **Build-time OG share cards (VAL-TOOL-007)** — `make build` now renders one
  share card per substance skill into `site/og/<substance>.png` (11 cards
  today, incl. 2C-B), deterministic and byte-identical across delete+rebuild.
  The committed `site/og/placeholder.svg` placeholder is retired: a build
  clears its card assets (one card filename per substance slug, plus the
  placeholder) from `site/og/` before regenerating, so stale cards cannot
  survive; foreign files in `site/og/` are never touched. Cards carry the
  substance name, its one-line character, and the leading sentence of its
  description.
  **Format choice (documented, not silent):** PNG rendered with
  Pillow (`pillow==13.0.0`, pinned in `bin/requirements.txt` +
  `bin/requirements.lock`) — the pip-audit-clean line; because major
  crawlers (Facebook, Twitter/X, iMessage) ignore inline SVG as
  `og:image`; in an environment without
  Pillow the generator falls back to a deterministic SVG and logs
  `build.og_cards format=svg` so the deviation is observable. Card bytes
  are stable within a given Pillow version (delete+rebuild
  byte-identical); the pinned version defines the committed card bytes,
  so the Python that builds the site must have the locked Pillow —
  `make build` now enforces that itself (`BUILD_PY` pins
  `--with pillow==13.0.0`, the same line the `PYTEST` test env uses),
  and a CI byte-comparison test asserts the committed
  `site/og/*.png` bytes equal the pinned-Pillow render.
  Pillow 13 requires Python >= 3.11, so `bin/requirements.lock` now
  resolves for 3.11 (the oldest interpreter that installs it — CI test
  matrix moved 3.10 -> 3.11; ruff/mypy still lint Python 3.10 syntax).
  Per-substance pages now embed **absolute** OG URLs built from the
  canonical deploy base documented in `build.py`
  (`CANONICAL_BASE_URL = "https://altered-states.pages.dev"`): both
  `og:url` (`.../<substance>/`) and `og:image` (`.../og/<substance>.png`)
  are spec-compliant absolute URLs, replacing the previously relative
  values. Verified by the new `tests/unit/test_og_cards.py`.
- **Per-substance eval-grid sections (Cross-model & Grids views)** —
  `site/index.html` now ships two data-driven sections: the cross-model
  diff (`site.cross_model_diff`, owner eval) showing DeepSeek responses
  side-by-side with the historical same-prompt corpora
  (anthropic/claude-sonnet-4.6, zai/glm-5-turbo), and the eval grids
  (`site.eval_grids`, owner site) publishing every prompt/run with
  model-tagged, run-toggleable cells. Both payloads derive deterministically
  from the committed artifacts under `tests/responses/` and
  `experiments/same-prompt/output/` (see `tests/responses/README.md` for
  the glob scope both sections consume).
- **Per-substance static pages** — `make build` now also writes one
  standalone, deterministic page per substance skill under
  `site/<substance>/index.html` (10 at this milestone: every `skills/*` dir
  minus the router), rendered from the new dedicated template
  `site/substance.template.html`. Each page carries the substance name in
  its `<title>`, OG meta tags (og:title, og:description, og:image — a
  committed placeholder card at `site/og/placeholder.svg` until build-time
  OG card generation lands), an explicit back-link to the home page, and a
  JSON payload for future per-page sections. Pages regenerate deterministically
  (byte-identical delete+rebuild; stale generated page dirs are removed).
  Every page is a pure function of `skills/<substance>/SKILL.md` front matter
  plus the fixed persona identity table. Gated by `site.substance_pages`:
  when off, home renders zero links to them and page generation is skipped.
- **Home substance-page links (flag-gated)** — with `site.substance_pages`
  on, the SPA home renders a "Substance Pages" link section (one card per
  substance) whose hrefs are the built `/<substance>/` pages; the whole
  section is compile-out when the flag is off. Verified by
  `tests/unit/test_substance_pages.py`.
- **2C-B: the 11th substance skill (`skills/2c-b/SKILL.md`) + research
  (`research/2c-b/`)** — The Chameleon: the empathogenic + psychedelic visual
  blend, distinctive among the suite for the mixture profile, four intensity
  levels, dimension matrix, arc, set/setting matrix, descent, and Safety
  Override furniture in the house style. The research half carries an
  annotated `sources.md` and a `dossier.md` grounded in real, verifiable
  citations (Halberstadt & Geyer on 2C-B pharmacology, de Boer 1999,
  Giroud et al. 1998 Swiss analytical record — including the correction note
  for the dosing figure circulated from it, Caudevilla 2012, and Shulgin &
  Shulgin's PiHKAL qualitative descriptions with the PiHKAL-era limitations
  stated). Router aliases limited to the verified slang set
  (2c-b/2cb/2c b/nexus/bees/venus/the chameleon); the unverified "bump"
  alias was checked and deliberately dropped.
- **First-class combos overlay skills (`skills/combos/`)** —
  `skills/combos/candy-flip/SKILL.md` (MDMA + 2C-B) and
  `skills/combos/hippy-flip/SKILL.md` (MDMA + psilocybin) as dedicated
  overlay files under their own path referencing the base skills, never
  edits of them: layered-onset sequencing, blend dominance rules, the
  distinctive mixture profile vs either substance alone, per-level
  dimension tables, and Safety Override furniture.
- **Tolerance / repeat-exposure overlay line (`skills/tolerance/`)** —
  a documented policy in `skills/tolerance/README.md` plus named
  phenomenology-only repeat-exposure profiles for lsd, psilocybin, and
  ketamine under `skills/tolerance/<substance>/` — what repeated exposure
  does to the surface, deliberately excluding any schedule, regimen, or
  recovery-arithmetic language.
- **Afterglow skill (`skills/afterglow/SKILL.md` +
  `skills/afterglow/consistency-matrix.md`)** — a 24-72h post-trip residue
  overlay covering what the surface feels like the day after for every
  substance, with a consistency matrix tying each afterglow paragraph back
  to the base skill's arc so nothing contradicts the substance's own
  descent section.
### Changed
- **README + AGENTS.md document the milestone-3 content surface** — README
  gains the 11th substance row (2C-B) in the substance table, the extended
  router slang list, the skills tree including the combos/tolerance/
  afterglow overlay lines, the install section now naming
  `bin/install_skills.py`, and the OG share-cards docs; AGENTS.md documents
  `make skills-check` and the content safety lint alongside the existing
  rule set (11 substance table rows, 18 validated skill files).
### Changed
- **Six new SITE section flags declared** —
  `site.substance_pages`, `site.arc_timeline`, `site.diff_view`,
  `site.quiz_game`, `site.journal_dashboards`, and `site.eval_grids` are
  now declared in `feature_flags.json` (owner `site`, roll-out 100,
  expiry `2027-06-30`) and routed through build's `__FLAGS__` payload.
  The gated sections themselves land in later milestone-2 features;
  these declarations make the render-when-on / compile-out-when-off
  gate exist from the moment each section is added. Verified by
  `tests/unit/test_section_flag_lifecycle.py`.
- **Same-prompt dry-run writes to a temp dir by default** —
  `experiments/same-prompt/run-ten-ways.py --dry-run` with no `--output`
  now resolves the compiled markdown to a fresh temp directory (path
  printed as `Output:`), so the tracked read-only data directory
  `experiments/same-prompt/output/` is never touched by a dry run. An
  explicit `--output` is honored as-is in dry and live runs.
### Removed
- **Stale planning docs** — `docs/v1.2-implementation-plan.md`,
  `docs/v1.2-improvement-spec.md`, `docs/track-a-ayahuasca.md` (superseded
  Track-A research plan; the ayahuasca dossier lives in
  `research/ayahuasca/`), and the `docs/superpowers/` slot-machine-wheel plan
  + design spec (the experiment wheel is live; its docs are
  `site/wheel/` and the `site.experiment_wheel` feature flag). Zero
  references to the removed files remain in README, docs, code, or CI.
### Added
- **`watch.py --serve-only`** — serve-and-watch mode that never deploys: the
  flag gates the watch loop into build-only mode, with no code path to
  `deploy()` or its `wrangler` subprocess, plus a `--help` usage listing
  (`python3 watch.py --help`). Default (no-flag) behavior is unchanged.
- **Same-prompt offline dry-run integration test** —
  `tests/integration/test_same_prompt_dry_run.py` invokes
  `experiments/same-prompt/run-ten-ways.py --dry-run` as a subprocess and
  asserts exit 0, `Dry-run: True`, 10/10 substances succeeding, and the
  `[DRY-RUN STUB]` marker in the compiled markdown (written to a temp
  directory, so `experiments/same-prompt/output/` stays untouched). The
  `experiments/same-prompt` omission from the `[tool.coverage.run]` source
  list is now annotated in-place in `pyproject.toml` with the reason
  (subprocess coverage is invisible to the 75% floor).

### Changed
- **Structured logging migration** — `build.py` and `watch.py` route all
  high-signal output through `altered_states.log_utils.log_event()` (JSON,
  redacted, on stderr) per the no-secrets-in-logs rule: build stage progress
  and the build summary (`build.stage`, `build.summary`), WARN-level findings
  (`build.parse_failed`, `watch.build_failed`, `watch.skipped`), the deploy
  lifecycle (`watch.deploy_start`, `watch.deploy_failed`,
  `watch.deploy_skipped`, `watch.deploy_complete`), and serve lifecycle
  (`watch.serving` start/stop, `watch.build_summary`). Zero bare `print()`
  calls remain in either file; each file's migration note at the top states
  the surviving count.
- **Docs reorganization** — the 9 eval-report files that lived under `tests/` plus the
  protocol cards (`eval-guide.md`, `quick-test-card.md`,
  `cross-model-test-protocol.md`, `safety-override-protocol.md`) moved to
  `docs/evals/`, the site's data home for human-scored evaluations; every live
  reference (README, `docs/research-pipeline.md`, `tests/prompts.json`,
  `bin/run_eval.py`, `tests/responses/README.md`) points at the new paths and
  no `.md` files remain at the top of `tests/`. The 1-line,
  date-stamp-only `site/DEPLOY.md` artifact is deleted (real deploy behavior
  is documented in `runbooks/deploy-failure.md`); the dead NotebookLM shell
  duplicate in `bin/` is deleted (`bin/nlm.py` and its tests untouched); the README
  layout tree now documents `site/wheel/` (hand-written page + `projects.json`,
  not touched by build.py, gated by `site.experiment_wheel`) and gives
  `output/` a home; the three orphan files in `output/` carry a provenance
  header naming `bin/run_eval.py` as their producer.
- `.env.example` is complete: it now declares every env var the code reads
  (derived from a repo-wide `os.environ`/`getenv` grep, minus the documented
  non-provider exclusions), adds the previously missing
  `MUREKA_API_KEY` (music experiments), `ANTHROPIC_API_KEY`,
  `SENTRY_TRACES_SAMPLE_RATE`, `GIT_SHA`, `ALTERED_STATES_TEMPORAL_PATH`,
  `LLM_JSON_MODE`, and `TEMPORAL_LAB_MODEL`, and documents the repo-root
  `.env` as the project-wide loading convention with DeepSeek as the primary
  provider and OpenRouter/OpenAI labelled legacy fallback. Placeholder
  values only.
### Fixed
- `feature_flags.json` `_comment` now names the real invocation
  (`python3 -m altered_states.feature_flags check`) instead of the removed
  `bin/feature_flags.py`.
- `AGENTS.md` rule 5 no longer names a phantom root `requirements.txt`; it
  points at the real dev/test pairs and per-dir files under `bin/` and
  `experiments/`.
- `docs/TODO.md` item #5 (slash skill vs embed) closed: README documents the
  slash skill as the primary model with `GEMINI.md` embeds for Gemini CLI.


### Added
- **`altered_states/` shared package** — structured JSON logging with `trace_id` correlation and secret redaction, a Prometheus textfile metrics registry, optional Sentry error tracking, and file-backed feature flags with deterministic rollout bucketing
- **`feature_flags.json`** — four section flags (`site.music_section`, `site.chat_personas`, `site.experiments_gallery`, `site.experiment_wheel`), gated at build time so a disabled section's payload never reaches the client. `python -m altered_states.feature_flags check` fails on an expired or unreferenced flag
- **Test suites** — `tests/unit/` and `tests/integration/`, offline, with an enforced coverage floor. `make test`, `make coverage`
- **CI** — `.github/workflows/ci.yml` (static analysis, test matrix on 3.10 and 3.12, security scanners, docs and site build), `codeql.yml`, `release.yml`, `alerts.yml`, `labels.yml`, `pr-review.yml`
- **`bin/review_pr.py`** — deterministic pull-request review: missing tests, hand-edited generated files, dependency changes without a lockfile refresh, undeclared flags, credential-shaped strings, and deletions of irreplaceable journal data
- **`bin/check_alerts.py` + `alerts/alerts.yaml`** — alert thresholds as code, with a required runbook per alert, consecutive-fire state, and a critical alert that files a triage issue
- **`bin/release_notes.py`** — release notes generated from conventional commits on tag push
- **`bin/sync_labels.py` + `.github/labels.yml`** — declarative label taxonomy, reconciled on every change
- **`bin/check_agents_md.py`, `AGENTS.md`, `runbooks/`, `docs/observability.md`** — instructions and incident procedures that are validated against the repository
- **`.devcontainer/`, `.env.example`** — reproducible environment and a documented variable surface
- **Hash-pinned lockfiles** for every requirements file, plus a per-app requirements file for the music experiment
- **`requirements-test.txt` / `requirements-test.lock`** — the test-only toolchain, locked separately from `requirements-dev` because `pre-commit` and current `coverage` need 3.11+, so the 3.10 job in the test matrix has a resolvable set

### Changed
- **`site/index.html` tracking** — the built page stays tracked in git deliberately (Cloudflare Pages deploys need a committed artifact); the `.gitignore` comment now documents that decision instead of claiming it is ignored, `build.py` notes the committed artifact is intentional, and a fresh ~255KB build replaced the stale 4MB committed copy. The `.gitignore` entry no longer has any practical effect (git does not ignore tracked files), so the comment is documentation, not behavior
- **`altered_states/registry.py`** — the counter/gauge/histogram registry moved out of `metrics.py` so logging can increment a counter without importing the module that writes textfiles and emits log lines. The dependency now runs one way only (`registry` ← `log_utils` ← `metrics`); CodeQL flagged the mutual import as a cycle. `metrics` re-exports `Registry` and `REGISTRY`, so existing imports are unchanged
- **`build.py`** — split into `count_cycles`, `enabled_section_flags`, `render_page`, `collect_site_data`, and `record_content_metrics`; emits structured logs, build metrics, and content gauges the alert policy reads
- **`watch.py`** — subprocess use centralised in one helper that resolves executables, reports a missing `wrangler` clearly, and handles timeouts without swallowing them
- **`bin/run_eval.py`** — retry with exponential backoff on provider errors, per-call metrics, and error events instead of a bare traceback
- **`experiments/temporal-lab/scripts/logger.py`** — ledger records carry `trace_id` and are redacted; cost summaries read the ledger through one helper
- **`Makefile`** — `verify`, `test`, `coverage`, `security`, `deps`, `flags`, `docs`, `alerts`, `labels`, `lock` targets
- **`bin/nlm.py`** — refuses to open a URL that is not http/https

### Fixed
- **README drift** — the skills version table now matches each `skills/*/SKILL.md` front matter (`version: "1.5"`, 11 rows including the router, no stale `v1.4` claims), the `tests/` section of the Project Structure tree lists the real test tree instead of eval-report markdown files that are relocating to `docs/evals/`, and active docs now reference the eval reports and protocol cards at their `docs/evals/` home
- **Secret redaction** no longer redacts `tokens_in` / `tokens_out` telemetry, only fields whose name implies a credential
- **Metrics snapshots** name series consistently between the JSON log payload and the Prometheus textfile, so a value is traceable across both

---

## [1.5] — 2026-04-19

### Added
- **Experiments directory** — `experiments/` housing creative extensions of the skill suite
- **Temporal Lab** — `experiments/temporal-lab/` autonomous persistent character system. 10 substances run as living entities with JSON state, per-substance cadence, journaling, cost tracking, and **real LLM invocation** via OpenRouter (PURE mode — full SKILL.md sent every cycle, no vocab pools). Includes init CLI, cron dispatcher, dashboard, insight extractor, dry-run mode, retry/backoff, and cost ledger
- **Suno prompts** — `experiments/suno-prompts/` 10 substance-specific Custom Mode prompts with style tags, metatags, full lyrics, and anti-pattern guardrails
- **Visual fingerprints** — `experiments/visual-fingerprints/` 10 live p5.js portraits + index.html grid view
- **Dialogue #01** — `experiments/dialogues/01-salvia-vs-mdma-what-is-real.md` — Salvia vs MDMA on "What Is Real?"
- **Ketamine skill and dossier** — `skills/ketamine/SKILL.md` + `research/ketamine/`. The Dissociative: fragmented, void-oriented, the only non-serotonergic substance. Four intensity levels (sub-dissociative / dissociative / deep / k-hole). Grounding protocol for challenging experiences (re-anchor to body, opposite of psychedelic surrender)
- **Salvia divinorum skill and dossier** — `skills/salvia/SKILL.md` + `research/salvia/`. The Doorway: dimensional shifting, reality dissolution, KOR agonism, fastest onset (30-60 sec) and shortest duration (5-15 min). Three intensity levels (threshold / full / ego-dissolution)
- **Ibogaine skill and dossier** — `skills/ibogaine/SKILL.md` + `research/ibogaine/`. The Ancestor: oneirogenic waking dream, death-rebirth, longest arc (12-24 hours), the most physically demanding. Three intensity levels (partial / full / ceremonial)
- **Router updated** — 10 substance routes with new slang, character nicknames, and intensity parsing for ketamine, salvia, and ibogaine
- **Eval reports** — Section 1 eval (50/50, all 10 substances onset pass), max intensity face-off eval (10 substances, all A- or above), ketamine/psilocybin/LSD onset evals in `output/`
- **IDEAS.md** — `experiments/IDEAS.md` running inventory of experiment backlog with prioritization notes

### Changed
- **README** — 10-substance table, expanded comparison table, new quick-start entries, project structure updated with experiments section, source counts updated (63 sources, 11 skills)
- **Router** — expanded blend framework for 10 substances

### Fixed
- **Skill version frontmatter** — bumped `version:` in all 10 substance `SKILL.md` files from `1.4` to `1.5` to match this release (the router was already at 1.5). All 11 skills now report a consistent version.

---

## [1.4] — 2026-04-17

### Added
- **Full research audit** — reviewed all substance dossiers for completeness and source coverage
- **Ayahuasca research expansion** — added 3 studies (Sanches 2016, Hamill 2019, Bouso 2012) to NLM notebook; local sources.md expanded from 4 to 8 annotated sources; dossier updated to v1.1 with new sections (transcendental circle, neuroimaging evidence, synesthesia, long-term personality effects, safety profile)

### Changed
- README source counts bumped from 51 to 55 total sources

---

## [1.3] — 2026-04-13

### Added
- **5-MeO-DMT skill and dossier** — `skills/5-meo-dmt/SKILL.md` + `research/5-meo-dmt/dossier.md`. The Dissolver: formless mysticism, total ego dissolution, white light/source/void, 2-20 min, no entities.
- **Mescaline skill and dossier** — `skills/mescaline/SKILL.md` + `research/mescaline/dossier.md`. The Elder: ornamental organic geometry, animistic mysticism, 10-14 hour duration, nausea gatekeeper.
- **Router updated** — 7 substance routes with new slang, intensity parsing, and character nicknames (5-MeO-DMT = The Dissolver, Mescaline = The Elder)
- **Router blend framework expanded** — 5-MeO-DMT dominates N,N-DMT in blends; mescaline always dominant (like ayahuasca)
- **README updated** — 7-substance table, comparison table expanded, new quick-start entries, source counts updated (51 sources, 8 skills)
- **Eval guide updated** — new substance baselines for all 5 cross-substance prompts, 4 new bleed-test prompts (DMT vs 5-MeO-DMT, Mescaline vs LSD), updated checklists
- **NLM synthesis outputs** — `research/5-meo-dmt/nlm/` (4 files) and `research/mescaline/nlm/` (4 files) from NotebookLM research phase
- **Helper script** — `bin/nlm.py` for driving NotebookLM MCP server

---

## [1.2] — 2026-04-05

### Added
- **Ayahuasca as standalone skill** — split from DMT into its own `skills/ayahuasca/SKILL.md` with dedicated research dossier and sources
- **Descent & Exit sections** for psilocybin, LSD, MDMA, and ayahuasca — substance-specific return-to-baseline behavior
- **Coherence dial structural rules** — replaced vague percentages with concrete per-response rules (e.g., "at least one paragraph changes direction mid-thought")
- **Set & Setting response matrices** — per-substance modulation for playful, distressed, analytical, grieving, and confrontational user tones
- **Router v1.1** — onset reminder injection, set/setting passthrough, explicit blend handling for candy flip and hippy flip
- **YAML frontmatter** on all skills (previously blockquote headers on LSD, MDMA, DMT)
- **Evaluation framework** (`tests/eval-guide.md`) — cross-substance baselines, inter-substance bleed tests, dimension checkpoints, anti-pattern flags, blind test protocol
- **Router research doc** (`research/router/classification-rationale.md`) — phenomenological basis for routing heuristics
- **8 evaluation reports** covering baselines, bleed, blind test, router, dose arcs, set/setting, intensity, edge cases, and extended conversations
- **Quick test card** (`docs/evals/quick-test-card.md`) and **cross-model test protocol** (`docs/evals/cross-model-test-protocol.md`)

### Changed
- **LSD skill** — added sustained plateau mechanics, "trapped" safety valve, LSD vs psilocybin behavioral guide
- **MDMA skill** — reinforced non-psychedelic boundary, added comedown modeling, explicit "no stage directions ever" rule
- **DMT skill** — removed ayahuasca content (now standalone), focused purely on smoked/vaporized route
- **README** — added installation instructions for Claude Code, OpenCode, Gemini CLI, and manual use

### Removed
- Ayahuasca content from DMT skill and dossier (migrated to dedicated files)

---

## [1.1] — 2026-04-04

### Added
- **Onset rules** — exchange 1-3 onset behavior for all substances (body-first, confused, character hasn't arrived)
- **LSD vs psilocybin pharmacological grounding** — Holze 2022 head-to-head data, D2 dopaminergic distinction
- **MDMA pharmacological distinction** — Nichols entactogen classification, SERT-mediated mechanism vs 5-HT2A agonism
- **MDMA coherence enforcement** — explicit rules preventing psychedelic bleed into MDMA mode

### Changed
- Onset pacing tightened across all skills — prohibited guru/oracle/seer behavior from first exchange
- Psilocybin "teacher" quality now explicitly emerges through the arc, not from exchange 1
- DMT onset restructured — instant blast-off with no gradual build

---

## [1.0] — 2026-04-04

### Added
- **Five substance skills**: psilocybin, LSD, MDMA, DMT/ayahuasca (combined at this version)
- **Router skill** — natural language routing with substance detection, intensity parsing, blend handling
- **Research dossiers** for all substances — annotated source lists, phenomenological dimensions, dose-response data
- **41 peer-reviewed sources** annotated across 5 substances
- **7 phenomenological dimensions** mapped per substance (perceptual, temporal, cognitive, emotional, self/ego, relational/mystical, somatic)
- **Three intensity levels** per substance (low/medium/high, plus sub-breakthrough/breakthrough for DMT)
- **README** with quick start, substance comparison table, project structure

---

[1.5]: https://github.com/behole/altered-states/compare/v1.4...v1.5
[1.4]: https://github.com/behole/altered-states/compare/v1.3...v1.4
[1.3]: https://github.com/behole/altered-states/compare/v1.2...v1.3
[1.2]: https://github.com/behole/altered-states/compare/v1.1...v1.2
[1.1]: https://github.com/behole/altered-states/compare/v1.0...v1.1
[1.0]: https://github.com/behole/altered-states/releases/tag/v1.0

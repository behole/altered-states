# Runbook: deploy failure

The build is fine, but the wrong thing is live.

## Symptom

- `altered-states.pages.dev` (or the custom domain) serves an old page.
- The cron rebuild logged an `ERROR:` line.
- A pull request merged but nothing changed in production.
- A song will not play, or a link opens the home page under its own URL.

## How deploys actually work

There are two paths, and knowing which one should have run is half the fix:

1. **Cron rebuild.** `bin/rebuild-and-deploy.sh` runs on a schedule on the
   maintainer's machine. It brings the base branch up to date, runs
   `make build`, and — if anything under `site/` changed, including a file the
   build just created — commits `site/` to `chore/site-autorebuild`, pushes,
   and opens a pull request with auto-merge. If the site content changed, this
   is the path. It always leaves the checkout on the branch it found, and it
   exits non-zero with an `ERROR:` line rather than building from a checkout
   it could not update.

   It needs `make`, `uvx` and `gh` on `PATH`, and it owns its log. Cron's
   default `PATH` has only `make` and `git`, so its crontab line carries the
   rest and discards the script's output:

   ```cron
   */30 * * * * PATH=/opt/homebrew/bin:/usr/bin:/bin /path/to/bin/rebuild-and-deploy.sh >/dev/null 2>&1
   ```
2. **Cloudflare Pages builds from the commit.** A push to `main` triggers the
   Pages build, which publishes `site/` exactly as committed. There is no
   build step on Cloudflare's side: a file that is on the maintainer's disk but
   not in the commit does not exist in production.

So a stale site means either the cron never ran, or it ran from a stale
checkout, or the push failed, or Pages failed to build.

**A `200` is not proof that an asset exists.** The site has no `404.html`, so
Cloudflare Pages answers every unknown path with the home page and status
`200`. That is how thirty unreachable songs looked healthy to every check that
only read a status code:

```bash
curl -s -o /dev/null -w '%{http_code} %{content_type}\n' \
  https://altered-states.pages.dev/music/covers/lsd.mp3
# 200 audio/mpeg        — good
# 200 text/html         — the file is not in the commit
```

## Confirm

```bash
tail -50 /tmp/site-rebuild.log          # cron path
gh run list --workflow=CI --limit 5     # Actions path
```

Every message in that log should appear once. If each one is there twice, the
crontab line is redirecting the script's output into the log as well as the
script writing it — change the line to `>/dev/null 2>&1`.

Is the cron's checkout current? This is the first thing to rule out, because a
stale one rebuilds old code forever and still reports success:

```bash
cd <the checkout the crontab names>     # crontab -l | grep rebuild
git fetch -q origin main && git rev-parse HEAD origin/main
```

Then check what production is actually serving:

```bash
curl -s https://altered-states.pages.dev | grep -o '[0-9]* temporal cycles' | head -1
```

Compare with the committed page:

```bash
grep -o '[0-9]* temporal cycles' site/index.html | head -1
```

## Stop the bleeding

If production is serving something broken and the committed page is good,
re-deploy from the known-good commit:

```bash
git checkout <good-sha> -- site/index.html
git commit -m "revert(site): redeploy known-good page"
git push origin main
```

If the committed page is *also* bad, fix forward: run the build locally with the
data present, verify, commit.

## Find the cause

| Log line | Cause | Fix |
|---|---|---|
| `ERROR: could not fetch origin/main` | no network, or the remote moved | check the remote URL and the connection |
| `ERROR: main could not be fast-forwarded to origin/main` | the cron's checkout has commits or conflicts of its own | `git status` and `git log origin/main..HEAD` in that checkout; reconcile it by hand |
| `No site changes to push` every run | the cron runs from a checkout that is months out of date, or the build is not picking up new data | compare the checkout's `HEAD` with `origin/main` (above); then check the data directory the build reads |
| `ERROR: site build failed` | the build refused; the reason is in the lines just above | read them — commonly audio the page advertises but the tree cannot serve |
| `uvx: command not found`, `gh: command not found`, or `make: command not found` | cron's default `PATH` does not include them | prefix the crontab line with `PATH=<where they live>:/usr/bin:/bin` |
| `ERROR: could not open a pull request` / `Could not arm auto-merge` | `gh` is missing from `PATH`, unauthorised, or the checks have not registered | `gh auth status`; the branch is already pushed, so open the PR by hand |
| `wrangler is not installed` | `watch.py deploy()` ran on a machine without the CLI | install wrangler, or rely on the Pages build |
| Pages build failed | the artifact is missing or oversized | read the Pages build log; check `site/` size |
| Audio URL returns `200 text/html` | the MP3 is not in the commit — ignored, or never added | `git status --short --ignored site/`; nothing under `site/` may be ignored |

**Branch protection vs. the cron push.** `main` is protected: required status
checks must pass and changes arrive through a pull request. The cron script
therefore pushes to `chore/site-autorebuild` and arms `gh pr merge --auto`, so
the pull request merges itself once CI is green. If auto-merge could not be
armed, the pull request is open and waiting — merge it by hand after reading the
failure. Do not disable protection on `main` to make a deploy go through.

## Verify

```bash
curl -s https://altered-states.pages.dev | grep -c '</html>'   # must be 1
curl -s https://altered-states.pages.dev | grep -o '[0-9]* temporal cycles' | head -1
# every track is audio, not the fallback page — all 30 must say audio/mpeg:
grep -o '"audio_url": "[^"]*"' site/index.html | cut -d'"' -f4 | while read -r url; do
  curl -s -o /dev/null -w "$url %{content_type}\n" "https://altered-states.pages.dev/$url"
done | grep -vc 'audio/mpeg'                                   # must be 0
```

## Write it down

Record which of the two deploy paths failed. If both can fail independently,
say so in `docs/research-pipeline.md` so the next person does not debug the
wrong one.

"""Runs bin/rebuild-and-deploy.sh for real, against a throwaway repository.

The script pushes a branch and opens a pull request, so its failure modes are
outward-facing: reporting success while publishing nothing, building from a
clone months out of date, or leaving the checkout stranded on the publishing
branch. Here ``origin`` is a local bare repository, ``make build`` runs a
one-line stand-in for the site builder, and ``gh`` is a shim on PATH that
records its calls — nothing leaves the machine.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "bin" / "rebuild-and-deploy.sh"
PUBLISH_BRANCH = "chore/site-autorebuild"

pytestmark = pytest.mark.skipif(
    shutil.which("make") is None and not os.environ.get("CI"), reason="needs make and git (always present in CI)"
)

# The stand-in site builder: `make build` runs whatever this is.
NO_CHANGE = "exit 0"
HUB_PAGE_CHANGED = "printf 'v2\\n' > site/index.html"
NEW_PAGE_ONLY = "mkdir -p site/new-substance && printf '<html></html>' > site/new-substance/index.html"

GH_SHIM = """#!/usr/bin/env bash
# Stand-in for the GitHub CLI. Records every call, answers `pr list` with no
# open pull request and `pr create` with a number, and fails any invocation
# whose arguments contain the word in $GH_FAIL.
printf '%s\\n' "$*" >> "$GH_LOG"
for arg in "$@"; do
  if [ -n "$GH_FAIL" ] && [ "$arg" = "$GH_FAIL" ]; then exit 1; fi
done
case "$1 $2" in
  "pr list") ;;  # no open pull request: the real gh prints nothing
  "pr create") printf '77\\n' ;;
esac
"""


def _git_env() -> dict[str, str]:
    # Hermetic: none of this machine's git configuration (hooks, signing,
    # URL rewrites, default branch) reaches the throwaway repository.
    return {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


def _git(where: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(where), *args], capture_output=True, text=True, check=True, env=_git_env()
    )
    return completed.stdout.strip()


@dataclass
class Repo:
    clone: Path
    origin: Path
    shims: Path
    log: Path
    gh_log: Path

    def cron_env(self, *, gh_fails_on: str | None = None) -> dict[str, str]:
        """What the script finds in its environment on the maintainer's cron."""
        return {
            **_git_env(),
            "PATH": f"{self.shims}{os.pathsep}{os.environ['PATH']}",
            "SITE_REBUILD_LOG": str(self.log),
            "GH_LOG": str(self.gh_log),
            "GH_FAIL": gh_fails_on or "",
        }

    def run(self, build: str, *, gh_fails_on: str | None = None) -> tuple[int, str]:
        """Run the script with `build` as the site builder's body."""
        (self.clone / "build.sh").write_text("#!/bin/sh\n" + build + "\n")
        env = self.cron_env(gh_fails_on=gh_fails_on)
        completed = subprocess.run(
            ["bash", str(self.clone / "bin" / "rebuild-and-deploy.sh")],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
            check=False,
        )
        return completed.returncode, self.log.read_text()

    # -- readers ---------------------------------------------------------
    def branch(self) -> str:
        return _git(self.clone, "rev-parse", "--abbrev-ref", "HEAD")

    def published_head(self) -> str:
        """The commit origin holds for the publishing branch; empty until one exists."""
        completed = subprocess.run(
            ["git", "-C", str(self.origin), "rev-parse", "--verify", "-q", PUBLISH_BRANCH],
            capture_output=True,
            text=True,
            env=_git_env(),
            check=False,
        )
        return completed.stdout.strip()

    def gh_calls(self) -> list[str]:
        return self.gh_log.read_text().splitlines() if self.gh_log.exists() else []


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", "--initial-branch=main", str(origin))
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-q", str(origin), str(clone))
    _git(clone, "checkout", "-q", "-b", "main")
    _git(clone, "config", "user.name", "Rebuild Test")
    _git(clone, "config", "user.email", "rebuild@example.invalid")

    (clone / "bin").mkdir()
    shutil.copy(SCRIPT, clone / "bin" / "rebuild-and-deploy.sh")
    (clone / "site").mkdir()
    (clone / "site" / "index.html").write_text("v1\n")
    (clone / "Makefile").write_text("build:\n\t@sh build.sh\n")
    _git(clone, "add", "-A")
    _git(clone, "commit", "-q", "-m", "seed")
    _git(clone, "push", "-q", "-u", "origin", "main")

    shims = tmp_path / "shims"
    shims.mkdir()
    (shims / "gh").write_text(GH_SHIM)
    (shims / "gh").chmod(0o755)
    return Repo(clone, origin, shims, tmp_path / "rebuild.log", tmp_path / "gh.log")


def test_nothing_changed_publishes_nothing(repo: Repo) -> None:
    code, log = repo.run(NO_CHANGE)
    assert code == 0, log
    assert log.strip().endswith("No site changes to push")
    assert repo.published_head() == ""  # no publishing branch reaches origin
    assert repo.gh_calls() == []
    assert repo.branch() == "main"


def test_a_changed_page_is_committed_pushed_and_opened_as_a_pr(repo: Repo) -> None:
    code, log = repo.run(HUB_PAGE_CHANGED)
    assert code == 0, log
    assert "Opened pull request #77" in log and "Auto-merge armed for pull request #77" in log
    assert [call.split()[:2] for call in repo.gh_calls()] == [
        ["pr", "list"],
        ["pr", "create"],
        ["pr", "merge"],
    ]
    assert f"--head {PUBLISH_BRANCH} --base main" in repo.gh_calls()[1]
    # What was pushed is the rebuilt page, on top of the branch the script found.
    published = repo.published_head()
    assert _git(repo.origin, "show", f"{published}:site/index.html") == "v2"
    assert _git(repo.origin, "rev-parse", f"{published}^") == _git(repo.clone, "rev-parse", "main")
    assert _git(repo.origin, "log", "-1", "--format=%s", published).startswith("chore(site): auto-rebuild ")
    assert repo.branch() == "main"


def test_a_new_untracked_page_alone_is_a_change(repo: Repo) -> None:
    """The gate used to be `git diff`, which cannot see a file that is not
    tracked yet, so a first-ever substance page published nothing."""
    code, log = repo.run(NEW_PAGE_ONLY)
    assert code == 0, log
    assert "No site changes to push" not in log
    assert _git(repo.origin, "ls-tree", "--name-only", repo.published_head(), "site/").splitlines() == [
        "site/index.html",
        "site/new-substance",
    ]


def test_a_stale_clone_is_updated_before_it_builds(repo: Repo) -> None:
    """A checkout that was never fetched rebuilt months-old code on every run
    and still reported success. The script now syncs the base branch first."""
    seed = _git(repo.clone, "rev-parse", "HEAD")
    (repo.clone / "upstream.txt").write_text("newer on origin\n")
    _git(repo.clone, "add", "-A")
    _git(repo.clone, "commit", "-q", "-m", "landed elsewhere")
    landed = _git(repo.clone, "rev-parse", "HEAD")
    _git(repo.clone, "push", "-q", "origin", "main")
    _git(repo.clone, "reset", "-q", "--hard", seed)  # back to the stale state
    assert _git(repo.clone, "rev-parse", "HEAD") == seed

    code, log = repo.run(NO_CHANGE)

    assert code == 0, log
    assert _git(repo.clone, "rev-parse", "HEAD") == landed, "the base branch was not brought up to date"
    assert repo.branch() == "main"


def _land_a_commit_on_origin_from_elsewhere(repo: Repo, clone_dir: Path) -> str:
    """Advance origin/main from a second clone, the way another machine would."""
    other = clone_dir / "elsewhere"
    _git(clone_dir, "clone", "-q", str(repo.origin), str(other))
    _git(other, "config", "user.name", "Someone Else")
    _git(other, "config", "user.email", "elsewhere@example.invalid")
    (other / "upstream.txt").write_text("landed on origin\n")
    _git(other, "add", "-A")
    _git(other, "commit", "-q", "-m", "landed elsewhere")
    _git(other, "push", "-q", "origin", "main")
    return _git(other, "rev-parse", "HEAD")


def test_a_clone_that_cannot_be_updated_stops_before_building(repo: Repo, tmp_path: Path) -> None:
    """A local base branch that has diverged is not something to build on
    silently. The script says so and does nothing else."""
    landed = _land_a_commit_on_origin_from_elsewhere(repo, tmp_path)
    (repo.clone / "local.txt").write_text("only in this checkout\n")
    _git(repo.clone, "add", "-A")
    _git(repo.clone, "commit", "-q", "-m", "local history")  # never pushed: diverged
    assert _git(repo.clone, "rev-parse", "HEAD") != landed

    code, log = repo.run(HUB_PAGE_CHANGED)

    assert code == 1, log
    assert "ERROR: main could not be fast-forwarded to origin/main" in log
    assert (repo.clone / "site" / "index.html").read_text() == "v1\n", "it built anyway"
    assert repo.gh_calls() == []
    assert repo.branch() == "main"


def test_a_failed_pr_call_leaves_the_checkout_where_it_found_it(repo: Repo) -> None:
    """It used to `git checkout -B` the publishing branch and only return at
    the very end, so a failed `gh` call stranded the checkout on that branch
    and every later run built there."""
    code, log = repo.run(HUB_PAGE_CHANGED, gh_fails_on="create")
    assert code == 1, log
    assert "ERROR: could not open a pull request" in log
    assert repo.branch() == "main"
    # The push had already gone out, so the work is on origin, not lost.
    assert repo.published_head() != ""

    code, log = repo.run(HUB_PAGE_CHANGED, gh_fails_on="merge")
    assert code == 1, log
    assert "it is open and waiting for a human" in log
    assert repo.branch() == "main"


def test_the_build_runs_through_the_pinned_recipe() -> None:
    """`make build` is the one place the Pillow pin lives: the committed share
    cards are pillow==13.0.0 output, and the ambient python3 has another
    version, whose bytes differ."""
    script = SCRIPT.read_text()
    assert "make build" in script
    assert "python3 build.py" not in script and "python build.py" not in script


def test_discarding_the_output_writes_each_message_once_and_loses_nothing(repo: Repo) -> None:
    """The crontab line sends the script's output to /dev/null, because the
    script owns its log. It used to share that job with the line, and every
    message was written twice."""
    (repo.clone / "build.sh").write_text("#!/bin/sh\nexit 0\n")

    completed = subprocess.run(
        ["bash", str(repo.clone / "bin" / "rebuild-and-deploy.sh")],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=repo.cron_env(),
        timeout=120,
        check=False,
    )

    log = repo.log.read_text()
    assert completed.returncode == 0, log
    assert log.count("No site changes to push") == 1
    assert sum(line.startswith("=== ") for line in log.splitlines()) == 1


def test_what_a_tool_reports_on_stderr_lands_in_the_log(repo: Repo) -> None:
    """Otherwise `>/dev/null 2>&1` on the crontab line would throw away the
    reason a run died."""
    (repo.shims / "git").write_text("#!/bin/sh\necho 'git: fake failure' >&2\nexit 1\n")
    (repo.shims / "git").chmod(0o755)

    completed = subprocess.run(
        ["bash", str(repo.clone / "bin" / "rebuild-and-deploy.sh")],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        env=repo.cron_env(),
        timeout=120,
        check=False,
    )

    assert completed.returncode != 0
    assert "git: fake failure" in repo.log.read_text()
    assert completed.stderr == ""

"""The published page only advertises audio the deploy can actually serve.

Production is built by Cloudflare Pages from the git commit, not from a
working tree. An MP3 that exists on disk but is not tracked never reaches the
deploy, and the Pages SPA fallback answers its URL with the index page as
``200 text/html`` — so the browser reports nothing and every song goes silent.
That is how the whole music section broke. These tests pin both halves of the
fix: the build never advertises audio it cannot materialise, and every file it
does advertise is a real, committed MP3.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

import build

REPO_ROOT = Path(build.BASE).resolve()
SITE_DIR = REPO_ROOT / "site"

# One MPEG frame sync (11 set bits, any layer/version) or an ID3v2 tag: enough
# to tell audio apart from the HTML fallback body that masked the failure.
MP3_MAGIC = (b"ID3", b"\xff\xfb", b"\xff\xfa", b"\xff\xf3", b"\xff\xf2", b"\xff\xe3", b"\xff\xe2")


def _advertised_urls() -> list[str]:
    music = build.load_music()
    return [track["audio_url"] for experiment in music for track in experiment["tracks"] if track.get("audio_url")]


def _tracked_site_paths() -> set[str]:
    """Every path under ``site/`` in the git index, read in one git call."""
    result = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--", "site"],
        capture_output=True,
        text=True,
        check=True,
    )
    return {entry for entry in result.stdout.split("\0") if entry}


class TestAdvertisedAudioExistsOnDisk:
    def test_music_section_advertises_at_least_one_track(self) -> None:
        """Guard against the assertions below passing vacuously."""
        assert len(_advertised_urls()) >= 10

    def test_every_advertised_url_is_a_non_empty_audio_file(self) -> None:
        urls = _advertised_urls()
        assert urls, "no track advertises audio"
        for url in urls:
            path = SITE_DIR / url
            assert path.is_file(), f"advertised audio is missing on disk: {path}"
            assert path.stat().st_size > 0, f"advertised audio is empty: {path}"
            with open(path, "rb") as handle:
                head = handle.read(3)
            assert head.startswith(MP3_MAGIC), f"not an MP3: {path} starts {head!r}"

    def test_every_advertised_url_is_relative_to_the_site_root(self) -> None:
        """``new Audio(url)`` resolves against the page, so a leading slash or
        scheme would bypass the site's own asset tree."""
        for url in _advertised_urls():
            assert not url.startswith(("/", "http:", "https:", "//")), url
            assert ".." not in Path(url).parts, url


@pytest.mark.skipif(not (REPO_ROOT / ".git").exists(), reason="needs a git checkout to ask what is committed")
class TestPublishedArtifactsAreCommitted:
    """The deploy is the commit. On-disk-but-untracked is exactly how the
    music section went silent, so existence alone proves nothing."""

    def test_every_advertised_url_is_tracked_by_git(self) -> None:
        tracked = _tracked_site_paths()
        missing = [url for url in _advertised_urls() if f"site/{url}" not in tracked]
        assert missing == [], (
            "the page advertises audio that is not committed, so a git-built deploy "
            f"cannot serve it: {', '.join(missing)}"
        )

    def test_tracked_check_really_fails_for_an_untracked_path(self) -> None:
        """Defeat guard: the assertion above must be able to fail."""
        assert "site/music/does-not-exist.mp3" not in _tracked_site_paths()

    def test_no_tracked_site_artifact_matches_an_ignore_rule(self) -> None:
        """An ignore entry does nothing to a file that is tracked, but it
        stops ``git add site/`` from ever re-adding one that is not — the trap
        that hid the MP3s, and that an old ``site/index.html`` line had set for
        the page itself. Nothing published may be on both lists."""
        tracked = sorted(_tracked_site_paths())
        assert "site/index.html" in tracked
        assert any(path.startswith("site/music/") for path in tracked)
        result = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "check-ignore", "--no-index", "-z", "--stdin"],
            input="\0".join(tracked) + "\0",
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 1, f"an ignore rule matches a published artifact: {result.stdout!r}"
        assert result.stdout == ""


class TestLoadMusicAdvertisesOnlyExistingAudio:
    def _music_dir(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, with_audio: bool) -> None:
        experiment = tmp_path / "their-song"
        experiment.mkdir()
        (experiment / "metadata.json").write_text(json.dumps({"title": "T", "prompt": "p", "date": "2026-01-01"}))
        (experiment / "tracks.json").write_text(
            json.dumps({"tracks": [{"persona_id": "lsd", "audio_file": "lsd.mp3"}]})
        )
        if with_audio:
            (experiment / "audio").mkdir()
            (experiment / "audio" / "lsd.mp3").write_bytes(b"ID3\x04\x00")
        monkeypatch.setattr(build, "MUSIC_DIR", str(tmp_path))

    def test_track_with_audio_on_disk_gets_a_url(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self._music_dir(tmp_path, monkeypatch, with_audio=True)
        assert build.load_music()[0]["tracks"][0]["audio_url"] == "music/their-song/lsd.mp3"

    def test_track_whose_audio_file_is_missing_gets_no_url(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A declared ``audio_file`` whose file is gone must not ship a play
        button that can only fail in the browser."""
        self._music_dir(tmp_path, monkeypatch, with_audio=False)
        assert build.load_music()[0]["tracks"][0]["audio_url"] is None
        warnings = [json.loads(line) for line in capsys.readouterr().err.splitlines() if line.startswith("{")]
        assert [warning["event"] for warning in warnings] == ["build.music_audio_missing"]
        assert {key: warnings[0][key] for key in ("level", "experiment", "audio_file")} == {
            "level": "WARN",
            "experiment": "their-song",
            "audio_file": "lsd.mp3",
        }


class TestSyncMusicAudioVerifiesItsOwnOutput:
    def _layout(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
        source = tmp_path / "experiments" / "music" / "their-song"
        (source / "audio").mkdir(parents=True)
        (source / "audio" / "lsd.mp3").write_bytes(b"ID3\x04\x00source")
        (tmp_path / "site").mkdir()
        monkeypatch.setattr(build, "BASE", str(tmp_path))
        monkeypatch.setattr(build, "MUSIC_DIR", str(tmp_path / "experiments" / "music"))
        monkeypatch.setattr(build, "SITE_DIR", str(tmp_path / "site"))
        return [{"title": "T", "tracks": [{"audio_file": "lsd.mp3", "audio_url": "music/their-song/lsd.mp3"}]}]

    def test_copies_experiment_audio_into_the_site_tree(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        music = self._layout(tmp_path, monkeypatch)
        build.sync_music_audio(music, required=True)
        assert (tmp_path / "site" / "music" / "their-song" / "lsd.mp3").read_bytes() == b"ID3\x04\x00source"

    def test_raises_naming_every_track_it_could_not_materialise(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        music = self._layout(tmp_path, monkeypatch)
        monkeypatch.setattr(shutil, "copy2", lambda src, dst: None)  # the copy silently does nothing
        with pytest.raises(RuntimeError, match=re.escape("site/music/their-song/lsd.mp3")):
            build.sync_music_audio(music, required=True)

    def test_an_empty_destination_file_counts_as_missing(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        music = self._layout(tmp_path, monkeypatch)
        destination = tmp_path / "site" / "music" / "their-song" / "lsd.mp3"
        destination.parent.mkdir(parents=True)
        destination.write_bytes(b"")
        with pytest.raises(RuntimeError, match=re.escape("lsd.mp3")):
            build.sync_music_audio(music, required=True)

    def test_is_advisory_while_the_music_section_is_off(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The flag's contract: turning the section off must let a content
        deploy through even when its audio cannot be produced."""
        music = self._layout(tmp_path, monkeypatch)
        monkeypatch.setattr(shutil, "copy2", lambda src, dst: None)
        build.sync_music_audio(music, required=False)  # must not raise

    def test_build_fails_loudly_when_advertised_audio_is_absent(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """End to end through build(): a broken audio sync is a failed build,
        not a page full of dead players."""
        music = self._layout(tmp_path, monkeypatch)
        monkeypatch.setattr(shutil, "copy2", lambda src, dst: None)
        monkeypatch.setattr(build, "load_music", lambda: music)
        monkeypatch.setattr(build, "OUTPUT", str(tmp_path / "index.html"))
        monkeypatch.setattr(build, "OG_DIR", str(tmp_path / "site" / "og"))
        with pytest.raises(RuntimeError, match=re.escape("lsd.mp3")):
            build.build()
        assert not (tmp_path / "index.html").exists(), "the broken page was written anyway"

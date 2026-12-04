"""Behavioural tests for the page script in site/index.template.html, and for
the section scripts that carry their own (the quiz, the dose-arc view).

The page's JavaScript has no build step: the templates' inline scripts are what
run in the browser. These tests run that exact code — its data placeholders
filled from fixtures — under Node against a small stand-in DOM
(``tests/fixtures/site_script_runner.js``), so what visitors get is asserted
directly: the markup a renderer writes to ``innerHTML``, which audio element
the player keeps, under which persona a chat reply is filed.

Node ships on every CI runner; the suite skips only on a machine that has
neither CI nor node.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

import build
from tests.script_elements import script_elements

REPO_ROOT = Path(build.BASE).resolve()
TEMPLATE = REPO_ROOT / "site" / "index.template.html"
RUNNER = REPO_ROOT / "tests" / "fixtures" / "site_script_runner.js"

requires_node = pytest.mark.skipif(
    shutil.which("node") is None and not os.environ.get("CI"), reason="needs node (always present in CI)"
)

# Markup that must never reach the DOM as markup.
HOSTILE = '<img src=x onerror="alert(1)">'
PLAY, PAUSE = "&#9654;", "&#9646;&#9646;"

PERSONAS: list[dict[str, Any]] = [
    {
        "id": "alpha",
        "name": f"Alpha {HOSTILE}",
        "emoji": "🜁",
        "character": f"The First {HOSTILE}",
        "currentState": f"open {HOSTILE}",
        "cycleCount": 3,
        "chatPrompt": "You are Alpha.",
    },
    {
        "id": "beta",
        "name": "Beta",
        "emoji": "🜂",
        "character": "The Second",
        "currentState": "quiet",
        "cycleCount": 0,
        "chatPrompt": "You are Beta.",
    },
]
JOURNALS: dict[str, Any] = {
    "alpha": [
        {
            "cycle": 1,
            "timestamp": "2026-04-21T20:07:08",
            "emotional_state": f"awed {HOSTILE}",
            "clarity": f"high {HOSTILE}",
            "integration": "",
            "intensity": "",
            "experience": "<script>alert(1)</script> the floor",
            "reflections": [f"<b>raw</b> {HOSTILE}"],
            "questions": ["who is asking?"],
        }
    ],
    "beta": [{"cycle": 1, "timestamp": "2026-04-22T09:00:00", "emotional_state": "plain"}],
}
EXPERIMENTS: list[dict[str, Any]] = [
    {
        "title": f"What is {HOSTILE}?",
        "substances": [
            {"emoji": "🜁", "name": "Alpha", "character": "The First", "intensity": "MEDIUM", "response": "<i>resp</i>"}
        ],
    }
]
MUSIC: list[dict[str, Any]] = [
    {
        "title": "Their song",
        "tracks": [
            {
                "emoji": "🜁",
                "name": "Alpha",
                "character": "The First",
                "lyrics": "<b>la</b>",
                "audio_url": "music/t/alpha.mp3",
            },
            {
                "emoji": "🜂",
                "name": "Beta",
                "character": "The Second",
                "description": "<i>desc</i>",
                "audio_url": "music/t/beta.mp3",
            },
            {"emoji": "🜃", "name": "Gamma", "character": "The Third", "lyrics": "x", "audio_url": None},
        ],
    },
    {
        "title": "Covers",
        "tracks": [{"emoji": "🜁", "name": "Alpha", "character": "", "lyrics": "y", "audio_url": "music/c/alpha.mp3"}],
    },
]
FLAGS = dict.fromkeys(build.SECTION_FLAGS, True)

# A player control tree the way showMusic's markup describes it. The page
# builds its cards with innerHTML, which stays a string in the stand-in, so a
# scenario that drives the player supplies the controls itself.
PLAYER_CARD = """
function card() {
  const player = test.element('div', 'music-player');
  const btn = test.element('button', 'play-btn'); btn.innerHTML = '__PLAY_ICON__';
  const seek = test.element('input', 'seek-bar'); seek.disabled = true;  // markup: enabled once metadata loads
  const time = test.element('span', 'time'); time.textContent = '0:00';
  player.appendChild(btn); player.appendChild(seek); player.appendChild(time);
  test.mount(player);
  return { player, btn, seek, time };
}
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
""".replace("__PLAY_ICON__", PLAY)

# Every id the page's own markup declares, read from the template.
STATIC_IDS = sorted(set(re.findall(r'id="([^"]+)"', TEMPLATE.read_text(encoding="utf-8"))))


def _template() -> str:
    return TEMPLATE.read_text(encoding="utf-8")


def _page_script(
    *,
    personas: list[dict[str, Any]] = PERSONAS,
    journals: dict[str, Any] = JOURNALS,
    experiments: list[dict[str, Any]] = EXPERIMENTS,
    music: list[dict[str, Any]] = MUSIC,
) -> str:
    """The template's main script with its data placeholders filled."""
    # Found by content: the template also carries a theme script in <head>.
    (block,) = [body for _attributes, body in script_elements(_template()) if "const PERSONAS = __PERSONAS__;" in body]
    main: str = block
    for placeholder, payload in (
        ("__PERSONAS__", personas),
        ("__JOURNALS__", journals),
        ("__EXPERIMENTS__", experiments),
        ("__MUSIC__", music),
        ("__FLAGS__", FLAGS),
    ):
        main = main.replace(placeholder, build.json_for_script(payload))
    leftovers = re.findall(r"__[A-Z][A-Z0-9_]*__", main)
    assert leftovers == [], f"template markers left in the page script: {leftovers}"
    return main


def _run(
    tmp_path: Path,
    scenario: str,
    *,
    storage: str = "ok",
    seed: dict[str, str] | None = None,
    script: str | None = None,
    static_ids: list[str] | None = None,
) -> dict[str, Any]:
    script_path = tmp_path / "page.js"
    script_path.write_text(script if script is not None else _page_script(), encoding="utf-8")
    scenario_path = tmp_path / "scenario.js"
    scenario_path.write_text(scenario, encoding="utf-8")
    completed = subprocess.run(
        [
            "node",
            str(RUNNER),
            str(script_path),
            str(scenario_path),
            storage,
            json.dumps(seed or {}),
            json.dumps(STATIC_IDS if static_ids is None else static_ids),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode in (0, 3), f"runner crashed ({completed.returncode}):\n{completed.stderr}"
    report: dict[str, Any] = json.loads(completed.stdout)
    if "error" in report:
        pytest.fail(f"page script threw {report['error']['name']}: {report['error']['message']}")
    return report


# ── init ──


@requires_node
def test_init_renders_every_section_from_the_payloads(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        "return {"
        " personas: test.byId('persona-grid').innerHTML.length,"
        " experiments: test.byId('exp-content').innerHTML.length,"
        " music: test.byId('music-content').innerHTML.length,"
        " chat: test.byId('chat-sidebar').innerHTML.length };",
    )
    assert all(count > 0 for count in report["result"].values())


@requires_node
def test_init_survives_empty_payloads(tmp_path: Path) -> None:
    """A gallery with no experiments used to throw in showExperiment(0) and
    take every section rendered after it down with it."""
    report = _run(
        tmp_path,
        "return { music: test.byId('music-content').innerHTML, chat: test.byId('chat-sidebar').innerHTML.length };",
        script=_page_script(personas=[], journals={}, experiments=[], music=[]),
    )
    assert report["result"] == {"music": "", "chat": 0}


@requires_node
def test_blocked_storage_does_not_abort_init(tmp_path: Path) -> None:
    """In a sandboxed or cross-origin frame localStorage throws. One unguarded
    access at the top level used to abort the script before anything rendered."""
    report = _run(
        tmp_path,
        "return { personas: test.byId('persona-grid').innerHTML.length,"
        " music: test.byId('music-content').innerHTML.length,"
        " keyField: test.byId('chat-api-key').value };",
        storage="blocked",
    )
    assert report["result"]["keyField"] == ""
    assert report["result"]["personas"] > 0 and report["result"]["music"] > 0


# ── rendering escapes every data field ──


@requires_node
def test_persona_grid_escapes_every_field(tmp_path: Path) -> None:
    report = _run(tmp_path, "return test.byId('persona-grid').innerHTML;")
    grid = report["result"]
    assert "<img" not in grid
    for field in ("Alpha &lt;img src=x", "The First &lt;img src=x", "open &lt;img src=x"):
        assert field in grid, field
    # href makes the card focusable; the id reaches the handler as text.
    assert 'href="#journals" onclick="showJournal(\'alpha\'); return false;"' in grid


@requires_node
def test_journal_view_escapes_state_fields_and_bodies(tmp_path: Path) -> None:
    report = _run(tmp_path, "showJournal('alpha'); return test.byId('journal-entries').innerHTML;")
    entries = report["result"]
    # escHtml leaves quotes alone; with "<" escaped they are inert text, and
    # no tag can start.
    for raw in ("<img", "<script", "<b>raw"):
        assert raw not in entries, raw
    assert "&lt;script&gt;alert(1)&lt;/script&gt; the floor" in entries
    assert "awed &lt;img src=x" in entries and "clarity: high &lt;img" in entries
    assert "&lt;b&gt;raw&lt;/b&gt;" in entries


@requires_node
def test_recent_excerpts_escape_and_stripe_deterministically(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        "const renders = [];"
        "for (let n = 0; n < 12; n++) { renderRecentExcerpts(); renders.push(test.byId('recent-excerpts').innerHTML); }"
        "return renders;",
    )
    renders = report["result"]
    assert len(set(renders)) == 1, "striping changed between renders of the same data"
    assert "<img" not in renders[0] and "&lt;img" in renders[0]
    # Newest entry first (beta, 04-22); the second card is the warm one.
    assert renders[0].index("Beta") < renders[0].index("warm-bg") < renders[0].index("Alpha")
    assert renders[0].count("warm-bg") == 1


@requires_node
def test_experiment_gallery_escapes_title_and_header_fields(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        "return { tabs: test.byId('exp-tabs').innerHTML, body: test.byId('exp-content').innerHTML };",
    )
    assert "<img" not in report["result"]["tabs"] and "What is &lt;img" in report["result"]["tabs"]
    assert "<i>resp</i>" not in report["result"]["body"]


@requires_node
def test_show_experiment_ignores_an_unknown_index(tmp_path: Path) -> None:
    report = _run(tmp_path, "showExperiment(7); return 'reached';")
    assert report["result"] == "reached"


# ── music section markup ──


@requires_node
def test_music_cards_address_the_player_by_index_not_by_url(tmp_path: Path) -> None:
    """The track URL used to be interpolated into an inline onclick attribute.
    An index cannot break out of the attribute or the string."""
    report = _run(tmp_path, "return test.byId('music-content').innerHTML;")
    cards = report["result"]
    assert 'onclick="togglePlay(this, 0, 1)"' in cards
    assert "music/" not in cards.split('<div class="music-player">')[1].split("</div>")[0]
    assert 'aria-label="Play Beta"' in cards


@requires_node
def test_music_card_without_audio_shows_no_live_play_button(tmp_path: Path) -> None:
    report = _run(tmp_path, "return test.byId('music-content').innerHTML;")
    gamma = report["result"].split('aria-label="Play Gamma"')[1].split("</div>")[0]
    assert " disabled" in gamma and "--:--" in gamma
    assert 'onclick="togglePlay(this, 0, 2)"' in report["result"]  # present, inert


@requires_node
def test_music_cards_escape_track_fields_and_keep_the_toggle_noun(tmp_path: Path) -> None:
    report = _run(tmp_path, "return test.byId('music-content').innerHTML;")
    cards = report["result"]
    assert "&lt;b&gt;la&lt;/b&gt;" in cards and "<b>la</b>" not in cards
    assert "&lt;i&gt;desc&lt;/i&gt;" in cards
    toggle_markup = (
        r'<div class="music-description-toggle" data-noun="(?P<noun>\w+)" onclick="toggleDesc\(this\)">\s*'
        r'<span class="arrow">&#9654;</span> <span class="toggle-label">Read (?P=noun)</span>'
    )
    # A card has either lyrics or a description, never both, and the label names the one it has.
    labels = re.findall(toggle_markup, cards)
    assert labels == ["lyrics", "description", "lyrics"]


@requires_node
def test_switching_music_experiments_rerenders_and_reclicking_the_same_tab_does_not(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        "showMusic(1);"
        "const covers = test.byId('music-content').innerHTML;"
        "test.byId('music-content').innerHTML = 'sentinel';"
        "showMusic(1);"
        "return { covers, afterReclick: test.byId('music-content').innerHTML };",
    )
    assert 'onclick="togglePlay(this, 1, 0)"' in report["result"]["covers"]
    assert report["result"]["afterReclick"] == "sentinel"


@requires_node
def test_toggle_keeps_the_noun_it_was_written_with(tmp_path: Path) -> None:
    """A lyrics card used to relabel itself 'Hide description' once opened."""
    report = _run(
        tmp_path,
        PLAYER_CARD
        + """
        const toggle = test.element('div', 'music-description-toggle');
        toggle.dataset.noun = 'lyrics';
        const arrow = test.element('span', 'arrow'); const label = test.element('span', 'toggle-label');
        label.textContent = 'Read lyrics';
        toggle.appendChild(arrow); toggle.appendChild(label);
        const body = test.element('div', 'music-description-body.music-lyrics-body');
        test.mount(toggle); test.mount(body);
        toggleDesc(toggle); const opened = { label: label.textContent, bodyOpen: body.classList.contains('open') };
        toggleDesc(toggle); const closed = { label: label.textContent, bodyOpen: body.classList.contains('open') };
        return { opened, closed, arrowOpen: arrow.classList.contains('open') };
        """,
    )
    assert report["result"] == {
        "opened": {"label": "Hide lyrics", "bodyOpen": True},
        "closed": {"label": "Read lyrics", "bodyOpen": False},
        "arrowOpen": False,
    }


# ── player ──


@requires_node
def test_pause_and_resume_keep_the_same_audio_element(tmp_path: Path) -> None:
    """Pausing used to drop the element, so pressing play restarted the track
    from 0:00 and stacked another seek listener on the same control."""
    report = _run(
        tmp_path,
        PLAYER_CARD
        + """
        const c = card();
        togglePlay(c.btn, 0, 0); const playing = c.btn.innerHTML;
        togglePlay(c.btn, 0, 0); const paused = c.btn.innerHTML;
        togglePlay(c.btn, 0, 0);
        return { instances: test.audioInstances.length, calls: test.audioInstances[0].calls,
                 playing, paused, seekListeners: c.seek.listenerCount('input') };
        """,
    )
    assert report["result"] == {
        "instances": 1,
        "calls": ["play", "pause", "play"],
        "playing": PAUSE,
        "paused": PLAY,
        "seekListeners": 1,
    }


@requires_node
def test_switching_tracks_tears_the_previous_element_down(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        PLAYER_CARD
        + """
        const a = card(); const b = card();
        togglePlay(a.btn, 0, 0); togglePlay(b.btn, 0, 1);
        return { instances: test.audioInstances.length, first: test.audioInstances[0].calls,
                 aSeekListeners: a.seek.listenerCount('input'), bSeekListeners: b.seek.listenerCount('input'),
                 aIcon: a.btn.innerHTML, bIcon: b.btn.innerHTML };
        """,
    )
    assert report["result"] == {
        "instances": 2,
        "first": ["play", "pause", "load"],
        "aSeekListeners": 0,
        "bSeekListeners": 1,
        "aIcon": PLAY,
        "bIcon": PAUSE,
    }
    # The loaded track is the one the click addressed.
    assert [entry for entry in report["audio"] if entry[0] == "new"] == [
        ["new", "music/t/alpha.mp3"],
        ["new", "music/t/beta.mp3"],
    ]


@requires_node
def test_audio_that_will_not_load_is_reported_in_the_player(tmp_path: Path) -> None:
    """This is what production served for every track: a 200 of HTML instead
    of audio. play() rejects, and the visitor was told nothing."""
    rejection = "Object.assign(new Error('no decodable source'), { name: 'NotSupportedError' })"
    report = _run(
        tmp_path,
        PLAYER_CARD
        + f"""
        const c = card();
        test.setPlayResult(() => Promise.reject({rejection}));
        togglePlay(c.btn, 0, 0);
        await tick();
        const viaPlay = {{ disabled: c.btn.disabled, time: c.time.textContent, seekDisabled: c.seek.disabled,
                           icon: c.btn.innerHTML, title: c.btn.title, torn: test.audioInstances[0].calls }};
        test.setPlayResult(null);
        const d = card();
        togglePlay(d.btn, 0, 1);
        test.audioInstances[1].emit('error');
        const viaError = {{ disabled: d.btn.disabled, time: d.time.textContent, seekDisabled: d.seek.disabled }};
        return {{ viaPlay, viaError }};
        """,
    )
    assert report["result"]["viaPlay"] == {
        "disabled": True,
        "time": "unavailable",
        "seekDisabled": True,
        "icon": PLAY,
        "title": "Audio could not be loaded",
        "torn": ["play", "pause", "load"],
    }
    assert report["result"]["viaError"] == {"disabled": True, "time": "unavailable", "seekDisabled": True}


@requires_node
def test_an_interrupted_play_is_not_a_failure(tmp_path: Path) -> None:
    """AbortError just means the request was superseded (paused again right
    away, or another track was chosen). The card must stay playable."""
    report = _run(
        tmp_path,
        PLAYER_CARD
        + """
        const c = card();
        test.setPlayResult(() => Promise.reject(Object.assign(new Error('interrupted'), { name: 'AbortError' })));
        togglePlay(c.btn, 0, 0);
        await tick();
        return { disabled: c.btn.disabled, time: c.time.textContent, seekDisabled: c.seek.disabled };
        """,
    )
    assert report["result"] == {"disabled": False, "time": "0:00", "seekDisabled": True}


@requires_node
def test_time_label_shows_position_and_total_once_metadata_is_loaded(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        PLAYER_CARD
        + """
        const c = card(); togglePlay(c.btn, 0, 0);
        const el = test.audioInstances[0];
        el.emit('loadedmetadata'); const ready = { seekDisabled: c.seek.disabled, time: c.time.textContent };
        el.currentTime = 65; el.emit('timeupdate');
        return { ready, position: c.seek.value, time: c.time.textContent };
        """,
    )
    assert report["result"]["ready"] == {"seekDisabled": False, "time": "0:00 / 3:00"}
    assert report["result"]["position"] == (65 / 180) * 100
    assert report["result"]["time"] == "1:05 / 3:00"


@requires_node
def test_seeking_moves_the_loaded_track(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        PLAYER_CARD
        + """
        const c = card(); togglePlay(c.btn, 0, 0);
        const el = test.audioInstances[0];
        c.seek.value = 50; c.seek.emit('input');
        return { currentTime: el.currentTime };
        """,
    )
    assert report["result"] == {"currentTime": 90}


@requires_node
def test_a_track_without_audio_is_ignored_by_the_player(tmp_path: Path) -> None:
    report = _run(
        tmp_path, PLAYER_CARD + "const c = card(); togglePlay(c.btn, 0, 2); return test.audioInstances.length;"
    )
    assert report["result"] == 0


# ── chat ──

CHAT_FORM = """
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
function setForm(settings) {
  test.byId('chat-provider').value = settings.provider;
  test.byId('chat-api-key').value = settings.apiKey;
  test.byId('chat-base-url').value = settings.baseUrl;
  test.byId('chat-model').value = settings.model;
}
function form() {
  return { provider: test.byId('chat-provider').value, apiKey: test.byId('chat-api-key').value,
           baseUrl: test.byId('chat-base-url').value, model: test.byId('chat-model').value };
}
"""


@requires_node
def test_a_reply_is_filed_under_the_persona_it_was_addressed_to(tmp_path: Path) -> None:
    """Switching persona while a reply was in flight used to append it, under
    the new persona's name, to the new persona's conversation."""
    report = _run(
        tmp_path,
        CHAT_FORM
        + """
        let finish;
        test.setFetchResponder(() => new Promise(resolve => { finish = resolve; }));
        setForm({ provider: 'custom', apiKey: 'sk-test', baseUrl: 'https://api.example/v1', model: 'm' });
        selectChatPersona('alpha');
        test.byId('chat-input').value = 'hello alpha';
        const sending = sendChatMessage();
        await tick();
        const typingWhileWaiting = !!test.byId('chat-typing');
        selectChatPersona('beta');
        const typingAfterSwitch = !!test.byId('chat-typing');
        finish({ ok: true, status: 200, json: async () => ({ choices: [{ message: { content: 'alpha reply' } }] }) });
        await sending;
        return { typingWhileWaiting, typingAfterSwitch, conversations: Object.keys(chatHistory),
                 betaHistory: chatHistory.beta ? chatHistory.beta.length : 0,
                 alphaHistory: chatHistory.alpha };
        """,
    )
    result = report["result"]
    assert result["typingWhileWaiting"] is True
    assert result["typingAfterSwitch"] is False
    assert result["conversations"] == ["alpha"], "the reply meant for alpha opened a conversation under beta"
    assert result["betaHistory"] == 0
    assert [message["content"] for message in result["alphaHistory"]] == ["hello alpha", "alpha reply"]


@requires_node
def test_returning_to_a_persona_shows_its_own_conversation(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        CHAT_FORM
        + """
        selectChatPersona('alpha'); test.byId('chat-input').value = 'to alpha'; await sendChatMessage();
        selectChatPersona('beta'); test.byId('chat-input').value = 'to beta'; await sendChatMessage();
        const betaShown = test.byId('chat-messages').innerHTML;
        selectChatPersona('alpha'); const alphaShown = test.byId('chat-messages').innerHTML;
        return { betaShown, alphaShown };
        """,
    )
    shown = report["result"]
    assert "to alpha" not in shown["betaShown"] and "to beta" in shown["betaShown"]
    assert "to beta" not in shown["alphaShown"] and "to alpha" in shown["alphaShown"]


@requires_node
def test_switching_back_to_a_persona_still_waiting_shows_the_indicator(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        CHAT_FORM
        + """
        let finish;
        test.setFetchResponder(() => new Promise(resolve => { finish = resolve; }));
        setForm({ provider: 'custom', apiKey: 'k', baseUrl: 'https://api.example/v1', model: 'm' });
        selectChatPersona('alpha'); test.byId('chat-input').value = 'hi';
        const sending = sendChatMessage();
        await tick();
        selectChatPersona('beta'); selectChatPersona('alpha');
        const back = !!test.byId('chat-typing');
        finish({ ok: true, status: 200, json: async () => ({ choices: [{ message: { content: 'done' } }] }) });
        await sending;
        return { back, after: !!test.byId('chat-typing') };
        """,
    )
    assert report["result"] == {"back": True, "after": False}


@requires_node
def test_saved_custom_settings_survive_startup_and_are_what_gets_sent(tmp_path: Path) -> None:
    """loadChatSettings() re-applied the provider defaults and saved them on
    every load, so a custom base URL or model was discarded on the first send
    after a reload — the 'custom' provider was blanked entirely."""
    saved = {
        "alteredStatesChat": json.dumps(
            {"provider": "custom", "apiKey": "k", "baseUrl": "https://proxy.example/v1", "model": "my-model"}
        )
    }
    report = _run(
        tmp_path,
        CHAT_FORM
        + """
        const atStartup = form();
        selectChatPersona('alpha'); test.byId('chat-input').value = 'hi';
        await sendChatMessage();
        const call = test.fetchLog.at(-1);
        return { atStartup, url: call.url, model: call.body.model, auth: call.headers.Authorization,
                 stored: JSON.parse(test.storageEntries()['alteredStatesChat']) };
        """,
        seed=saved,
    )
    result = report["result"]
    assert result["atStartup"] == {
        "provider": "custom",
        "apiKey": "k",
        "baseUrl": "https://proxy.example/v1",
        "model": "my-model",
    }
    assert (result["url"], result["model"], result["auth"]) == (
        "https://proxy.example/v1/chat/completions",
        "my-model",
        "Bearer k",
    )
    assert (result["stored"]["baseUrl"], result["stored"]["model"]) == ("https://proxy.example/v1", "my-model")


@requires_node
def test_startup_does_not_rewrite_stored_settings(tmp_path: Path) -> None:
    saved = {
        "alteredStatesChat": json.dumps(
            {"provider": "openrouter", "apiKey": "k", "baseUrl": "", "model": "anthropic/claude-x"}
        )
    }
    report = _run(
        tmp_path,
        CHAT_FORM + "const atStartup = form(); return { atStartup, writes: test.storageLog() };",
        seed=saved,
    )
    assert report["result"]["writes"] == []
    # A blank saved base URL falls back to the provider's; a chosen model is kept.
    assert report["result"]["atStartup"] == {
        "provider": "openrouter",
        "apiKey": "k",
        "baseUrl": "https://openrouter.ai/api/v1",
        "model": "anthropic/claude-x",
    }


@requires_node
def test_choosing_a_provider_fills_in_its_defaults(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        CHAT_FORM
        + """
        test.byId('chat-provider').value = 'openrouter'; onChatProviderChange(); const openrouter = form();
        test.byId('chat-base-url').value = 'https://mine.example/v1'; saveChatSettings();
        test.byId('chat-provider').value = 'custom'; onChatProviderChange(); const custom = form();
        return { openrouter, custom, stored: JSON.parse(test.storageEntries()['alteredStatesChat']) };
        """,
    )
    result = report["result"]
    assert result["openrouter"]["baseUrl"] == "https://openrouter.ai/api/v1"
    assert result["openrouter"]["model"] == "openai/gpt-4.1-mini"
    assert result["custom"] == {"provider": "custom", "apiKey": "", "baseUrl": "", "model": ""}
    assert result["stored"]["provider"] == "custom"


@requires_node
def test_a_relative_base_url_never_leaves_with_the_key(tmp_path: Path) -> None:
    """The custom provider starts blank, and '' + '/chat/completions' is a
    same-origin POST carrying the visitor's API key to this site's own host."""
    report = _run(
        tmp_path,
        CHAT_FORM
        + """
        setForm({ provider: 'custom', apiKey: 'sk-secret', baseUrl: '', model: 'm' });
        selectChatPersona('alpha'); test.byId('chat-input').value = 'hi';
        await sendChatMessage();
        return { fetches: test.fetchLog.length, reply: chatHistory.alpha.at(-1).content };
        """,
    )
    assert report["result"]["fetches"] == 0
    assert report["result"]["reply"].startswith(
        "[Error: add an absolute base URL (https://…) in Settings. Falling back to demo mode.]"
    )
    assert report["fetch"] == []


@requires_node
def test_the_request_carries_the_persona_prompt_and_a_clean_url(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        CHAT_FORM
        + """
        setForm({ provider: 'custom', apiKey: 'k', baseUrl: 'https://api.example/v1/', model: 'm' });
        selectChatPersona('beta'); test.byId('chat-input').value = 'first'; await sendChatMessage();
        test.byId('chat-input').value = 'second';
        const sending = sendChatMessage(); await sending;
        const call = test.fetchLog.at(-1);
        return { url: call.url, method: call.method, messages: call.body.messages, body: call.body };
        """,
    )
    call = report["result"]
    assert call["url"] == "https://api.example/v1/chat/completions" and call["method"] == "POST"
    assert call["messages"][0] == {"role": "system", "content": "You are Beta."}
    assert [message["role"] for message in call["messages"][1:]] == ["user", "assistant", "user"]
    assert call["body"]["temperature"] == 0.9 and call["body"]["max_tokens"] == 512


@requires_node
def test_an_api_error_is_reported_and_answers_with_a_demo_line(tmp_path: Path) -> None:
    """The panel always said 'Falling back to demo mode'; it used to only say so."""
    report = _run(
        tmp_path,
        CHAT_FORM
        + """
        test.setFetchResponder(() => Promise.resolve({ ok: false, status: 500, text: async () => 'upstream boom' }));
        setForm({ provider: 'custom', apiKey: 'k', baseUrl: 'https://api.example/v1', model: 'm' });
        selectChatPersona('beta'); test.byId('chat-input').value = 'hi';
        await sendChatMessage();
        return { reply: chatHistory.beta.at(-1).content };
        """,
    )
    # "beta" is a fixture persona with no lines of its own, so the fallback is
    # the generic demo answer — but the reason is on top, not lost.
    assert report["result"]["reply"] == "[Error: API 500: upstream boom. Falling back to demo mode.]\n\n..."


@requires_node
def test_typed_but_unsaved_settings_are_what_gets_sent(tmp_path: Path) -> None:
    """Settings are read from the form, not re-read from storage at send time,
    so a key typed without blurring the field is used."""
    report = _run(
        tmp_path,
        CHAT_FORM
        + """
        test.byId('chat-api-key').value = 'sk-just-typed';
        test.byId('chat-base-url').value = 'https://typed.example/v1';
        test.byId('chat-model').value = 'typed-model';
        selectChatPersona('alpha'); test.byId('chat-input').value = 'hi';
        const sending = sendChatMessage(); await tick();
        const call = test.fetchLog.at(-1);
        return { url: call.url, model: call.body.model, auth: call.headers.Authorization };
        """,
    )
    assert report["result"] == {
        "url": "https://typed.example/v1/chat/completions",
        "model": "typed-model",
        "auth": "Bearer sk-just-typed",
    }


@requires_node
def test_demo_mode_answers_in_every_personas_own_voice(tmp_path: Path) -> None:
    """With no key the chat runs on pre-written lines. A persona without any
    could only ever answer '...' — which is what 2C-B did."""
    report = _run(
        tmp_path,
        "const answers = {}; for (const p of PERSONAS) answers[p.id] = await demoResponse(p.id, 'hello');"
        "return { answers, covered: Object.keys(DEMO_RESPONSES) };",
        script=_page_script(personas=build.PERSONAS, journals={}, experiments=[], music=[]),
    )
    result = report["result"]
    assert set(result["covered"]) == {persona["id"] for persona in build.PERSONAS}
    for persona_id, answer in result["answers"].items():
        assert answer not in ("...", ""), persona_id
    assert len(set(result["answers"].values())) == len(result["answers"]), "two personas share a demo line"


# ── theme ──


@requires_node
def test_theme_toggle_flips_the_attribute_and_saves_the_choice(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        "const before = document.documentElement.getAttribute('data-theme');"
        "toggleTheme(); const after = document.documentElement.getAttribute('data-theme');"
        "const icon = test.byId('theme-toggle').innerHTML; toggleTheme();"
        "const restored = document.documentElement.getAttribute('data-theme');"
        "return { before, after, icon, stored: test.storageEntries()['theme'], restored };",
    )
    assert report["result"] == {"before": None, "after": "dark", "icon": "&#9788;", "stored": "light", "restored": ""}


@requires_node
def test_theme_toggles_even_when_storage_is_blocked(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        "toggleTheme(); return document.documentElement.getAttribute('data-theme');",
        storage="blocked",
    )
    assert report["result"] == "dark"


# ── quiz (site/quiz.template.html) ──

QUIZ_TEMPLATE = REPO_ROOT / "site" / "quiz.template.html"
QUIZ_IDS = sorted(set(re.findall(r'id="((?:quiz-[\w-]+|view-quiz))"', QUIZ_TEMPLATE.read_text(encoding="utf-8"))))
QUIZ_ANSWER = {
    "id": "x1",
    "correct": "dmt",
    "options": [
        {"id": "lsd", "emoji": "⚡", "label": "LSD"},
        {"id": "dmt", "emoji": "💎", "label": "DMT"},
        {"id": "mdma", "emoji": "💛", "label": "MDMA"},
    ],
    "emoji": "💎",
    "label": "DMT",
    "href": "/dmt/",
}
QUIZ_DATA = {
    "items": [{"id": "x1", "prompt": "What is love?", "excerpt": "Love is a root system."}],
    "answers": [QUIZ_ANSWER],
}


def _quiz_page_script() -> str:
    """The quiz's script with its final render call swapped for a hand-off of
    its handlers: it is an IIFE, so its own functions are the only way in."""
    # The quiz template also carries its data in a JSON-typed script element.
    script = next(
        body
        for _attributes, body in script_elements(QUIZ_TEMPLATE.read_text(encoding="utf-8"))
        if "function onGuess" in body
    )
    init = "  renderQuizView();\n})();"
    assert script.count(init) == 1
    # renderQuizView() shuffles the round order and draws; keep the shuffle so
    # the handlers see the state a visitor is in, and hand the handlers over
    # instead of drawing (the stand-in keeps innerHTML as a string).
    handed_over = script.replace(
        init,
        "  reshuffle();\n  return { onGuess, state: function () { return { score, streak, roundsPlayed }; } };\n})();",
    )
    return (
        "document.getElementById('quiz-data').textContent = "
        + json.dumps(json.dumps(QUIZ_DATA))
        + ";\nconst quizPage = "
        + handed_over
    )


# The option buttons showCurrent() renders, supplied as real elements because
# the stand-in keeps innerHTML as a string.
QUIZ_BOARD = """
const options = test.element('div', '', 'quiz-options');
const answer = __ANSWER__;
for (const [index, option] of answer.options.entries()) {
  const button = test.element('button', 'quiz-option');
  button.dataset.optionIndex = String(index); button.dataset.optionId = option.id; button.dataset.itemId = answer.id;
  options.appendChild(button);
}
test.mount(options);
const option = id => options.querySelector('.quiz-option[data-option-id="' + id + '"]');
const marked = button => button.classList._values().filter(c => c !== 'quiz-option');
const classes = () => Object.fromEntries(answer.options.map(o => [o.id, marked(option(o.id))]));
""".replace("__ANSWER__", json.dumps(QUIZ_ANSWER))


@requires_node
@pytest.mark.parametrize(
    ("picked", "classes", "state", "reveal"),
    [
        (
            "dmt",
            {"lsd": [], "dmt": ["quiz-option-correct"], "mdma": []},
            {"score": 1, "streak": 1, "roundsPlayed": 1},
            "correct!",
        ),
        (
            "lsd",
            {"lsd": ["quiz-option-picked-wrong"], "dmt": ["quiz-option-correct"], "mdma": []},
            {"score": 0, "streak": 0, "roundsPlayed": 1},
            "That was",
        ),
    ],
)
def test_a_guess_outlines_the_right_options(
    tmp_path: Path, picked: str, classes: dict[str, list[str]], state: dict[str, int], reveal: str
) -> None:
    """A right answer used to be outlined red: the picked option was always
    marked 'wrong', and that rule is declared after the 'correct' one."""
    report = _run(
        tmp_path,
        QUIZ_BOARD
        + f"""
        quizPage.onGuess({{ currentTarget: option('{picked}') }});
        const nextEnabled = !test.byId('quiz-next').disabled;
        return {{ classes: classes(), state: quizPage.state(), reveal: test.byId('quiz-reveal').innerHTML,
                 allDisabled: answer.options.every(o => option(o.id).disabled), nextEnabled }};
        """,
        script=_quiz_page_script(),
        static_ids=QUIZ_IDS,
    )
    result = report["result"]
    assert result["classes"] == classes
    assert result["state"] == state
    assert reveal in result["reveal"] and "/dmt/" in result["reveal"]
    assert result["allDisabled"] is True and result["nextEnabled"] is True


@requires_node
def test_only_the_first_guess_of_a_round_counts(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        QUIZ_BOARD
        + """
        quizPage.onGuess({ currentTarget: option('lsd') });
        quizPage.onGuess({ currentTarget: option('dmt') });
        return { state: quizPage.state(), classes: classes() };
        """,
        script=_quiz_page_script(),
        static_ids=QUIZ_IDS,
    )
    assert report["result"]["state"] == {"score": 0, "streak": 0, "roundsPlayed": 1}
    assert report["result"]["classes"]["dmt"] == ["quiz-option-correct"]


@requires_node
def test_a_guess_for_another_round_is_ignored(tmp_path: Path) -> None:
    report = _run(
        tmp_path,
        QUIZ_BOARD
        + """
        option('lsd').dataset.itemId = 'some-other-round';
        quizPage.onGuess({ currentTarget: option('lsd') });
        return { state: quizPage.state(), classes: classes() };
        """,
        script=_quiz_page_script(),
        static_ids=QUIZ_IDS,
    )
    assert report["result"]["state"] == {"score": 0, "streak": 0, "roundsPlayed": 0}
    assert report["result"]["classes"] == {"lsd": [], "dmt": [], "mdma": []}


@requires_node
def test_switching_experiments_leaves_another_views_tabs_alone(tmp_path: Path) -> None:
    """The dose-arc view's substance tabs share the ``exp-tab`` class.
    showExperiment toggled every ``.exp-tab`` in the document, so it
    unhighlighted the arc's selected substance at start-up — before anyone had
    chosen one — and again on every experiment switch."""
    report = _run(
        tmp_path,
        """
        const tab = index => {
          const t = test.element('button', 'exp-tab' + (index === 0 ? '.active' : ''));
          t.dataset.index = String(index);
          return t;
        };
        const first = tab(0), second = tab(1);
        test.byId('exp-tabs').appendChild(first); test.byId('exp-tabs').appendChild(second);
        // The arc view's tab, as its own script writes it: no data-index.
        const arcTab = test.element('button', 'exp-tab.active', 'arc-tab-lsd');
        arcTab.dataset.substanceId = 'lsd';
        test.mount(arcTab);
        showExperiment(1);
        const active = t => t.classList.contains('active');
        return { first: active(first), second: active(second), arcTab: active(arcTab) };
        """,
        script=_page_script(experiments=EXPERIMENTS * 2),
    )
    assert report["result"] == {"first": False, "second": True, "arcTab": True}


# ── dose arcs (site/arc.template.html) ──

ARC_TEMPLATE = REPO_ROOT / "site" / "arc.template.html"
ARC_IDS = sorted(set(re.findall(r'id="((?:arc-[\w-]+|view-arc))"', ARC_TEMPLATE.read_text(encoding="utf-8"))))


def _phase(name: str, lo: float | None, hi: float | None) -> dict[str, Any]:
    """One phase as the arc payload carries it (build._unbounded_phase)."""
    return {"name": name, "min_seconds": lo, "max_seconds": hi, "label": "", "summary": f"{name} summary"}


# Ketamine's shape: its skill states no ascent, so the build leaves that phase
# open, between an onset that ends where the peak begins. Ibogaine's is the
# other open phase in the skills: an afterglow of "days to weeks", which is last.
ARC_DATA = {
    "substances": [
        {
            "id": "k",
            "name": "Ketamine",
            "emoji": "🧊",
            "arc": {
                "phases": [
                    _phase("onset", 0, 300),
                    _phase("ascent", None, None),
                    _phase("peak", 300, 1800),
                    _phase("descent", 1200, 3600),
                    _phase("afterglow", 3600, 10800),
                ],
                "bounded_min_seconds": 0,
                "bounded_max_seconds": 10800,
                "duration_label": "0 s\u20133 h",
            },
        },
        {
            "id": "i",
            "name": "Ibogaine",
            "emoji": "💀",
            "arc": {
                "phases": [
                    _phase("onset", 3600, 10800),
                    _phase("ascent", 10800, 21600),
                    _phase("peak", 21600, 43200),
                    _phase("descent", 43200, 86400),
                    _phase("afterglow", None, None),
                ],
                "bounded_min_seconds": 3600,
                "bounded_max_seconds": 86400,
                "duration_label": "1 h\u201324 h",
            },
        },
    ]
}


def _arc_page_script(payload: dict[str, Any], *, hand_over: tuple[str, ...] = ()) -> str:
    """The dose-arc view's own script with its payload filled. It is an IIFE,
    so with ``hand_over`` its final call also returns the named functions —
    the only way in for a scenario."""
    template = ARC_TEMPLATE.read_text(encoding="utf-8")
    script = next(body for _attributes, body in script_elements(template) if "function renderArcPanel" in body)
    if hand_over:
        init = "  renderArc();\n})();"
        assert script.count(init) == 1
        script = script.replace(init, "  renderArc();\n  return { " + ", ".join(hand_over) + " };\n})();")
        script = "const arcPage = " + script
    return "document.getElementById('arc-data').textContent = " + json.dumps(json.dumps(payload)) + ";\n" + script


def _segments(panel: str) -> list[tuple[list[str], str, str, str, bool]]:
    """(classes, phase, bounded, style, has a label) for each segment of a panel."""
    found = re.findall(
        r'<div class="([^"]+)"[^>]*?data-phase="([^"]+)"[^>]*?data-bounded="(\w+)"'
        r'[^>]*?style="([^"]+)"[^>]*>(.*?)</div>',
        panel,
    )
    assert len(found) == 5, f"expected five phases in the panel, saw {len(found)}"
    return [
        (classes.split(), phase, bounded, style, "arc-seg-label" in inner)
        for classes, phase, bounded, style, inner in found
    ]


def _painting_rules(template: str) -> list[tuple[frozenset[str], str]]:
    """Every class-only rule of the template's own style block that paints a
    background, as (the classes it requires, its declarations)."""
    block = re.search(r"<style>(.*?)</style>", template, re.S)
    assert block is not None, "the template carries a style block"
    style = block.group(1)
    style = re.sub(r"/\*.*?\*/", "", style, flags=re.S)
    rules = []
    for group, declarations in re.findall(r"([^{}]+)\{([^{}]*)\}", style):
        if not re.search(r"background(?:-color|-image)?\s*:", declarations):
            continue
        for part in group.split(","):
            selector = re.sub(r":[\w-]+", "", part).strip()
            if re.fullmatch(r"(?:\.[\w-]+)+", selector):
                rules.append((frozenset(re.findall(r"\.([\w-]+)", selector)), declarations))
    return rules


@requires_node
def test_every_phase_is_painted_by_the_pages_own_stylesheet(tmp_path: Path) -> None:
    """The style block coloured ``.arc-seg.onset`` while the script wrote
    ``arc-seg arc-seg-onset``. No rule matched, so the timeline shipped as
    five labels over an empty strip."""
    report = _run(
        tmp_path,
        "return { panel: test.byId('arc-content').innerHTML };",
        script=_arc_page_script(ARC_DATA),
        static_ids=ARC_IDS,
    )
    rules = _painting_rules(ARC_TEMPLATE.read_text(encoding="utf-8"))
    assert len(rules) >= 6, "the extraction broke: fewer painting rules than phases"
    for classes, phase, _bounded, _style, _label in _segments(report["result"]["panel"]):
        assert [needed for needed, _decl in rules if needed <= set(classes)], (
            f"{phase} ({classes}) matches no rule that paints it"
        )


@requires_node
def test_an_open_phase_that_is_not_last_is_marked_where_it_falls(tmp_path: Path) -> None:
    """Ketamine's ascent used to be drawn as the trailing band — after the
    afterglow, at 92% — and hidden beneath it."""
    report = _run(
        tmp_path,
        "arcPage.showArc('k'); const ketamine = test.byId('arc-content').innerHTML; arcPage.showArc('i');"
        " return { ketamine, ibogaine: test.byId('arc-content').innerHTML, tabs: test.byId('arc-tabs').innerHTML };",
        script=_arc_page_script(ARC_DATA, hand_over=("showArc",)),
        static_ids=ARC_IDS,
    )
    ketamine = _segments(report["result"]["ketamine"])
    assert [(phase, bounded, style, label) for _c, phase, bounded, style, label in ketamine] == [
        ("onset", "true", "left:0.00%;width:2.78%;", True),
        # Right after the onset, as wide as the narrowest phase, unlabelled.
        ("ascent", "false", "left:2.78%;width:0.8%;", False),
        ("peak", "true", "left:2.78%;width:13.89%;", True),
        ("descent", "true", "left:11.11%;width:22.22%;", True),
        ("afterglow", "true", "left:33.33%;width:66.67%;", True),
    ]
    assert ketamine[1][0] == ["arc-seg", "arc-seg-ascent", "arc-seg-unbounded"]
    assert 'aria-label="ascent phase"' in report["result"]["ketamine"], "the marker is still announced"
    # Ibogaine's open afterglow is last: the band over the end of the track.
    ibogaine = _segments(report["result"]["ibogaine"])
    assert (ibogaine[-1][1], ibogaine[-1][2], ibogaine[-1][3], ibogaine[-1][4]) == (
        "afterglow",
        "false",
        "left:92%;width:8%;",
        True,
    )
    # The tab of the substance on screen is the one marked.
    assert 'data-substance-id="i"' in report["result"]["tabs"] and "onclick=" not in report["result"]["tabs"]


@requires_node
def test_switching_substance_clears_the_reading_of_the_previous_one(tmp_path: Path) -> None:
    """The detail panel kept the last phase read of the substance that had just
    been switched away from, under a track it no longer described."""
    report = _run(
        tmp_path,
        """
        const peak = test.element('div', 'arc-seg arc-seg-peak');
        peak.setAttribute('data-phase', 'peak'); peak.setAttribute('data-bounded', 'true');
        peak.setAttribute('data-summary', 'Ibogaine peak summary');
        arcPage.showArcDetail(peak);
        const afterReading = test.byId('arc-detail').innerHTML;
        arcPage.showArc('k');
        return { afterReading, afterSwitch: test.byId('arc-detail').textContent };
        """,
        script=_arc_page_script(ARC_DATA, hand_over=("showArc", "showArcDetail")),
        static_ids=ARC_IDS,
    )
    result = report["result"]
    assert "<strong>peak</strong>" in result["afterReading"] and "Ibogaine peak summary" in result["afterReading"]
    assert result["afterSwitch"] == "Hover or tap a phase to reveal its phenomenology summary."


@requires_node
def test_labels_are_kept_inside_the_track_and_off_their_neighbour(tmp_path: Path) -> None:
    """A phase that is a sliver — an onset of seconds — has a label wider than
    itself: the track clipped it at its edge, and the next phase painted over
    it. Each label is slid just far enough, again when the track is resized."""
    report = _run(
        tmp_path,
        """
        // A track 1052 wide at x=100, with labels where slivers put them: the
        // first runs past the track's start, the second over the first, the
        // fourth past its end. The stand-in keeps innerHTML as a string, so
        // the track the panel draws is supplied here, after the panel is drawn.
        arcPage.showArc('k');
        const track = test.element('div', 'arc-track');
        const layout = width => { track.getBoundingClientRect = () => ({ left: 100, right: 100 + width, width }); };
        const boxes = [[97, 126], [120, 156], [600, 626], [1150, 1176]];
        const labels = boxes.map(([left, right]) => {
          const label = test.element('span', 'arc-seg-label');
          label.getBoundingClientRect = () => ({ left, right, width: right - left });
          track.appendChild(label);
          return label;
        });
        test.byId('arc-content').appendChild(track);
        const place = width => {
          layout(width);
          window.listeners.resize.forEach(fn => fn());
          return labels.map(l => l.style.marginLeft);
        };
        return { narrow: place(1052), wide: place(2104) };
        """,
        script=_arc_page_script(ARC_DATA, hand_over=("showArc",)),
        static_ids=ARC_IDS,
    )
    assert report["result"] == {"narrow": ["6px", "15px", "", "-27px"], "wide": ["6px", "15px", "", ""]}


@requires_node
@pytest.mark.parametrize(
    ("left", "right", "reach", "edge", "shift"),
    [
        (97, 126, 103, 1152, 6),  # past the start of the track
        (120, 156, 135, 1152, 15),  # over the label before it
        (600, 626, 174, 1152, 0),  # clear of everything
        (1150, 1176, 174, 1152, -27),  # past the end of the track
        (540, 570, 537, 520, -3),  # past the end, but the label before it is too close to clear it
    ],
)
def test_a_label_moves_as_far_as_it_must_and_no_further(
    tmp_path: Path, left: int, right: int, reach: int, edge: int, shift: int
) -> None:
    report = _run(
        tmp_path,
        f"return arcPage.labelShift({left}, {right}, {reach}, {edge}, 3);",
        script=_arc_page_script(ARC_DATA, hand_over=("labelShift",)),
        static_ids=ARC_IDS,
    )
    assert report["result"] == shift


# ── static guarantees ──

SAFE_CALLS = ("escHtml", "escAttr", "formatDate", "formatTime")
# Loop indices and constants the script defines itself; never data.
LOOP_INDICES_AND_CONSTANTS = {"i", "index", "trackIndex", "noun", "PLAY_ICON"}
# Interpolations that are data rather than markup, and so are escaped where
# they are rendered. Each names where.
DATA_INTERPOLATIONS = {
    "persona.emoji": "journal title, bound through textContent",
    "persona.name": "journal title, bound through textContent",
    "persona.character": "journal title, bound through textContent",
    "(e && e.message) || e": "chat reply string, rendered through escHtml(m.content)",
}


def _interpolations(script: str) -> list[str]:
    found, i = [], 0
    while (start := script.find("${", i)) >= 0:
        depth, j = 1, start + 2
        while j < len(script) and depth:
            depth += {"{": 1, "}": -1}.get(script[j], 0)
            j += 1
        found.append(script[start + 2 : j - 1].strip().replace("\n", " "))
        i = j
    return found


def _top_level(expression: str, needle: str) -> int:
    """Index of the first ``needle`` outside strings, brackets and braces."""
    depth, quote = 0, ""
    for index, char in enumerate(expression):
        if quote:
            if char == quote and expression[index - 1] != "\\":
                quote = ""
        elif char in "'\"`":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == needle and depth == 0:
            return index
    return -1


def _unwrap(expression: str) -> str:
    """Drop parentheses that enclose the whole expression."""
    while expression.startswith("(") and expression.endswith(")"):
        depth, quote, wrapped = 0, "", True
        for index, char in enumerate(expression):
            if quote:
                if char == quote and expression[index - 1] != "\\":
                    quote = ""
            elif char in "'\"`":
                quote = char
            elif char in "([{":
                depth += 1
            elif char in ")]}":
                depth -= 1
                if depth == 0 and index < len(expression) - 1:
                    wrapped = False
        if not wrapped:
            break
        expression = expression[1:-1].strip()
    return expression


def _reduce(expression: str) -> tuple[str, bool]:
    """Strip what cannot carry data: string and template literals, and calls
    of the escaping helpers. A ``${...}`` inside a template literal is checked
    recursively rather than dropped."""
    text = re.sub(r"'(?:[^'\\]|\\.)*'", "''", expression)
    text = re.sub(r'"(?:[^"\\]|\\.)*"', '""', text)
    nested_ok = True
    for _ in range(50):
        inner = re.search(r"\$\{([^{}]*)\}", text)
        if inner is None:
            break
        nested_ok &= _emits_only_safe_values(inner.group(1))
        text = text[: inner.start()] + "0" + text[inner.end() :]
    text = re.sub(r"`[^`]*`", "``", text)
    for _ in range(50):
        reduced = re.sub(r"\b(?:escHtml|escAttr|formatDate|formatTime)\((?:[^()]|\([^()]*\))*\)", "0", text)
        if reduced == text:
            break
        text = reduced
    return text, nested_ok


def _is_escaped_list(expression: str) -> bool:
    """``items.map(x => `…`).join(sep)``: a reduced expression of this shape
    emits only what its template literal emits, and that was checked."""
    return re.fullmatch(r".+\.map\(\s*[\w$]+\s*=>\s*``\s*\)\s*\.join\(\s*(?:''|\"\")\s*\)", expression) is not None


def _emits_only_safe_values(expression: str) -> bool:
    """True when an interpolation can only emit escaped text, literals, or a
    script constant — whatever the data holds."""
    raw = _unwrap(expression.strip())
    if raw in LOOP_INDICES_AND_CONSTANTS or raw in DATA_INTERPOLATIONS:
        return True
    reduced, nested_ok = _reduce(raw)
    if not nested_ok:
        return False
    # A conditional: the condition itself is only evaluated, never emitted.
    reduced = _unwrap(reduced.strip())
    question = _top_level(reduced, "?")
    if question >= 0:
        colon = _top_level(reduced[question + 1 :], ":")
        if colon >= 0:
            when_true = reduced[question + 1 : question + 1 + colon]
            when_false = reduced[question + 2 + colon :]
            return _emits_only_safe_values(when_true) and _emits_only_safe_values(when_false)
    if _is_escaped_list(reduced):
        return True
    # Otherwise nothing that could name a field may be left over.
    return not re.search(r"[A-Za-z_$]", reduced)


def test_every_interpolation_in_the_page_script_is_escaped_or_structural() -> None:
    """A template literal that reaches innerHTML must not interpolate a data
    field raw. Anything new has to be escaped, be a loop index or constant, or
    be a conditional whose branches are — or be listed in DATA_INTERPOLATIONS
    with the reason it is data rather than markup."""
    found = _interpolations(_page_script())
    assert len(found) > 60, "suspiciously few interpolations found; the extraction broke"
    offenders = [expression for expression in found if not _emits_only_safe_values(expression)]
    assert offenders == [], f"unescaped interpolation(s) in site/index.template.html: {offenders}"


@pytest.mark.parametrize(
    "expression",
    [
        "p.name",
        "entry.emotional_state",
        "cond ? x.y : ''",
        "cond ? 'a' : t.lyrics",
        "hasLyrics ? `<b>${t.lyrics}</b>` : ''",
        "(cond ? `${t.platform}` : '')",
        "Number(p.cycleCount) + p.name",
        "'Cycle ' + entry.cycle",
        "escHtml(p.emoji) + p.name",
        "items.map(x => `<li>${x.text}</li>`).join('')",
        "items.map(x => `<li>${escHtml(x)}</li>`).join(sep)",
    ],
)
def test_the_interpolation_check_rejects_raw_data(expression: str) -> None:
    assert not _emits_only_safe_values(expression), expression


@pytest.mark.parametrize(
    "expression",
    [
        "escHtml(p.name)",
        "escAttr(p.id)",
        "formatDate(entry.timestamp)",
        "i",
        "noun",
        "i % 2 === 1 ? ' warm-bg' : ''",
        "entry.clarity ? `<span>${escHtml(entry.clarity)}</span>` : ''",
        "hasGenre ? `<span>${escHtml(t.genre)}</span>` : (t.platform ? `<span>${escHtml(t.platform)}</span>` : '')",
        "persona ? 'Say something to ' + escHtml(persona.name) + '...' : 'Select a persona from the sidebar to begin.'",
        "m.role === 'user' ? '👤' : escHtml(persona ? persona.emoji : '🤖')",
        "escHtml(persona ? persona.emoji : '🧪')",
        "entry.questions && entry.questions.length ? "
        + "`<ul>${entry.questions.map(q => `<li>${escHtml(q)}</li>`).join('')}</ul>` : ''",
    ],
)
def test_the_interpolation_check_accepts_escaped_values(expression: str) -> None:
    assert _emits_only_safe_values(expression), expression


def test_the_page_script_has_no_unguarded_storage_access() -> None:
    """Storage is only touched inside the ``store`` helper and the head's
    theme restore, both of which catch. Nothing else may name localStorage."""
    template = _template()
    uses = [
        line.strip() for line in template.splitlines() if re.search(r"localStorage\.(getItem|setItem|removeItem)", line)
    ]
    assert len(uses) == 3, uses
    assert all("try {" in use for use in uses), uses


# Ids a script creates at run time; nothing in the markup declares them.
RUNTIME_CREATED_IDS = frozenset({"chat-typing"})


def test_every_id_a_page_script_looks_up_exists_in_that_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """getElementById returns null for an id the page lacks, and the next
    property access throws — taking the rest of that script with it. Checked
    against a real build, because a section's ids only come together there."""
    monkeypatch.setattr(build, "OUTPUT", str(tmp_path / "index.html"))
    monkeypatch.setattr(build, "SITE_DIR", str(tmp_path / "site"))
    monkeypatch.setattr(build, "OG_DIR", str(tmp_path / "site" / "og"))
    monkeypatch.setattr(build, "sync_music_audio", lambda music, required=False: None)
    build.build()

    pages = sorted(path for path in tmp_path.rglob("*.html") if path.name == "index.html")
    assert len(pages) == 1 + len(build.PERSONAS), "expected the hub page and one page per substance"

    missing = []
    checked = 0
    for page_path in pages:
        page = page_path.read_text(encoding="utf-8")
        declared = set(re.findall(r'\bid="([^"]+)"', page))
        for _attributes, script in script_elements(page):
            for looked_up in re.findall(r"""getElementById\(\s*(['"])([^'"]+)\1\s*\)""", script):
                element_id = looked_up[1]
                if element_id in RUNTIME_CREATED_IDS:
                    continue
                checked += 1
                if element_id not in declared:
                    missing.append((str(page_path.relative_to(tmp_path)), element_id))
    assert checked > 40, f"suspiciously few lookups checked ({checked}); the extraction broke"
    assert missing == [], f"scripts look up ids the page does not declare: {missing}"

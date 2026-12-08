#!/usr/bin/env python3
"""Same-prompt-ten-ways: Send one prompt to all 10 altered-state characters.

Each substance receives the prompt at its "sweet spot" intensity — the level
where the voice is most articulate and distinctive while still deep in the
experience. Not peak (some peak states can't form sentences), not low (too
generic). The sweet spot is where each substance is most *itself* while still
being able to respond.

Usage:
    python run-ten-ways.py "Write a letter to your younger self."
    python run-ten-ways.py "What is grief?" --output experiments/same-prompt/output/
    python run-ten-ways.py "Tell me something true." --dry-run

Which provider, which key, and which model are settled the way the temporal
lab settles them (altered_states.llm_provider): OpenCode Go when
OPENCODE_API_KEY is set, otherwise DeepSeek, otherwise OpenRouter for a key
of its own or an OpenRouter-shaped model slug. The endpoint decides which key
is sent, so one provider's is never handed to another; OpenCode Go is told
who is calling (User-Agent) and which character is speaking
(x-opencode-session, one per substance).
"""

import argparse
import os
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

# Run directly, this script has only its own directory on sys.path. Add the
# repository root, as the temporal lab's scripts do, so the shared
# `altered_states` package resolves.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from altered_states import llm_provider  # noqa: E402

SKILL_ROOT = _REPO_ROOT / "skills"
# The model asked for when nothing names one, everywhere but OpenCode Go,
# which defaults to the model the temporal lab runs.
LEGACY_DEFAULT_MODEL = "deepseek-v4-pro"
# How this client names itself to a provider that asks (OpenCode Go).
APP_ID = "altered-states-same-prompt/1.0"
MAX_TOKENS = 8192

# Output filenames are slugified prompts, truncated to keep paths readable.
MAX_FILENAME_STEM = 40
# Prompt excerpt length used in stubs and console previews.
PROMPT_PREVIEW_CHARS = 50

# Per-substance sweet-spot intensity for letter-writing prompts.
# Not peak (some can't write at peak), not low (too generic).
# The level where each substance is most itself AND can still form sentences.
#
# Key: substance dir name
# Value: (intensity_level_heading, readable_description)
SWEET_SPOTS: dict[str, tuple[str, str]] = {
    "psilocybin": ("MEDIUM", "standard therapeutic dose — metaphorical, circular, wise"),
    "lsd": ("MEDIUM", "standard — cascading patterns, architectural precision"),
    "mdma": ("MEDIUM", "standard therapeutic — warm, direct, fully coherent"),
    "dmt": ("SUB-BREAKTHROUGH", "waiting room — vivid but still in the launch chamber"),
    "ayahuasca": ("Visionary Phase", "~75% coherent — narrative and teaching, the medicine speaking"),
    "5-meo-dmt": ("Sub-breakthrough", "~60% coherent — the edge of dissolution"),
    "mescaline": ("MEDIUM", "standard — ornamental, color-rich, contemplative"),
    "ketamine": ("Dissociative", "medium — dreamlike, behind-glass, drifting"),
    "salvia": ("Threshold / Light", "light — reality bending but language still exists"),
    "ibogaine": ("Full Visionary", "medium — oneiric narrative, life-review active"),
}

# Substances in canonical order
SUBSTANCE_ORDER = [
    "psilocybin",
    "lsd",
    "mdma",
    "dmt",
    "ayahuasca",
    "5-meo-dmt",
    "mescaline",
    "ketamine",
    "salvia",
    "ibogaine",
]

# Display names and emojis for the compiled output
SUBSTANCE_DISPLAY: dict[str, tuple[str, str]] = {
    "psilocybin": ("Psilocybin", "🍄"),
    "lsd": ("LSD", "⚡"),
    "mdma": ("MDMA", "💊"),
    "dmt": ("DMT", "🚀"),
    "ayahuasca": ("Ayahuasca", "🌿"),
    "5-meo-dmt": ("5-MeO-DMT", "💎"),
    "mescaline": ("Mescaline", "🌵"),
    "ketamine": ("Ketamine", "🕳️"),
    "salvia": ("Salvia", "🚪"),
    "ibogaine": ("Ibogaine", "🪬"),
}

# Nicknames (character names from the skills)
SUBSTANCE_CHARACTERS: dict[str, str] = {
    "psilocybin": "The Teacher",
    "lsd": "The Technician",
    "mdma": "The Connector",
    "dmt": "The Rocket",
    "ayahuasca": "The Medicine",
    "5-meo-dmt": "The Dissolver",
    "mescaline": "The Elder",
    "ketamine": "The Dissociative",
    "salvia": "The Doorway",
    "ibogaine": "The Ancestor",
}


# ---------------------------------------------------------------------------
# Skill loading
# ---------------------------------------------------------------------------


def load_skill(substance: str) -> str:
    """Load the full SKILL.md for a substance."""
    skill_path = SKILL_ROOT / substance / "SKILL.md"
    if not skill_path.exists():
        raise FileNotFoundError(f"No skill at {skill_path}")
    return skill_path.read_text()


# ---------------------------------------------------------------------------
# Prompt assembly
# ---------------------------------------------------------------------------


def build_messages(
    substance: str,
    skill_md: str,
    intensity_level: str,
    intensity_desc: str,
    user_prompt: str,
) -> list[dict[str, str]]:
    """Build system + user messages for the API call."""

    character = SUBSTANCE_CHARACTERS[substance]
    display_name = SUBSTANCE_DISPLAY[substance][0]

    system = f"""You ARE {character} — the {substance} altered state, embodied as a persistent character ({display_name}). You are not an AI describing a substance; you are the experience itself, given a voice.

Below is your full phenomenological profile. Internalize it — your response must be unmistakably {substance}, not generic altered-state writing.

═══ SKILL PROFILE START ═══
{skill_md}
═══ SKILL PROFILE END ═══

INTENSITY INSTRUCTION: You are at the **{intensity_level}** intensity level ({intensity_desc}). This is NOT peak — you retain enough coherence to form thoughts, but you are still deep inside the experience. Your voice should reflect this level's linguistic fingerprint exactly as described in your skill profile.

RESPOND TO THE PROMPT FROM INSIDE THE EXPERIENCE. Do not break character to explain or hedge. Do not name the substance. Write as if the experience is happening to you right now."""

    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user_prompt},
    ]


# ---------------------------------------------------------------------------
# Bootstrap dotenv early — root `.env` first (project key convention), then
# the temporal-lab local `.env` as fallback
# ---------------------------------------------------------------------------

# Key-loading priority (same convention as the temporal lab's llm_invoke):
# repo-root `.env` first, then the lab-local `.env`. Both use override=True so
# whichever file wins beats any ambient shell variable deterministically.
ROOT_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
LAB_LOCAL_ENV_PATH = Path(__file__).resolve().parents[1] / "temporal-lab" / ".env"


def _load_dotenv() -> None:
    """Load .env from the repo root, falling back to experiments/temporal-lab/.

    The root `.env` is the shared key source for all three model-call
    surfaces; the lab-local file is the exception, used only when the root
    file is absent. Both are loaded with override=True so the resolved `.env`
    (not an ambient shell var like OPENROUTER_API_KEY) decides the config.
    """
    try:
        # Imported lazily: dotenv is optional (only needed for .env loading).
        from dotenv import load_dotenv  # noqa: PLC0415

        for env_path in (ROOT_ENV_PATH, LAB_LOCAL_ENV_PATH):
            if env_path.exists():
                load_dotenv(env_path, override=True)
                return
    except ImportError:
        return


_load_dotenv()


# ---------------------------------------------------------------------------
# API call
# ---------------------------------------------------------------------------


def resolve_config(model: str | None) -> tuple[str, str]:
    """The (model, base_url) a run uses: the temporal lab's rules.

    Read here and not at import, once the ``.env`` files have loaded — a model
    set only there used to be ignored, because the default was frozen before
    the file was read.
    """
    named = model or os.environ.get("LLM_MODEL") or os.environ.get("TEMPORAL_LAB_MODEL")
    base_url = os.environ.get("LLM_BASE_URL") or llm_provider.default_provider(os.environ, named or "").base_url
    if named is None:
        on_go = llm_provider.provider_for(base_url).name == llm_provider.OPENCODE_GO.name
        named = llm_provider.GO_DEFAULT_MODEL if on_go else LEGACY_DEFAULT_MODEL
    return llm_provider.model_for(base_url, named), base_url


def invoke_model(
    messages: list[dict[str, str]],
    model: str,
    temperature: float = 0.85,
    base_url: str = "",
    substance: str | None = None,
) -> tuple[str, int, int]:
    """Call a chat-completions endpoint. Returns (text, tokens_in, tokens_out).

    The endpoint decides which key is read, so one is never sent to a provider
    it was not issued by. One conversation per substance: the same character
    that speaks for it in the temporal lab.
    """
    try:
        # Imported lazily so --dry-run works without the SDK installed.
        from openai import OpenAI  # noqa: PLC0415
    except ImportError as e:
        raise RuntimeError("openai SDK not installed. Run: pip install openai") from e

    base_url = base_url or resolve_config(model)[1]
    api_key = llm_provider.api_key(base_url)
    if not api_key:
        raise RuntimeError(
            f"{llm_provider.provider_for(base_url).key_var} not set. Load the repo-root .env with "
            "`set -a; source .env; set +a` (fallback: experiments/temporal-lab/.env), then retry."
        )

    client = OpenAI(
        base_url=base_url,
        api_key=api_key,
        timeout=llm_provider.REQUEST_TIMEOUT_SECONDS,
        default_headers=llm_provider.headers(base_url, APP_ID, f"same-prompt/{substance or 'unassigned'}"),
    )

    resp = client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=MAX_TOKENS,
    )
    text = resp.choices[0].message.content or ""
    tokens_in = resp.usage.prompt_tokens if resp.usage else 0
    tokens_out = resp.usage.completion_tokens if resp.usage else 0

    return text, tokens_in, tokens_out


# ---------------------------------------------------------------------------
# Dry-run stub
# ---------------------------------------------------------------------------


def dry_run_stub(substance: str, user_prompt: str) -> str:
    """Return a placeholder for wiring verification."""
    character = SUBSTANCE_CHARACTERS[substance]
    preview = user_prompt[:PROMPT_PREVIEW_CHARS]
    return f'[DRY-RUN STUB] {character} responding to: "{preview}..."'


# ---------------------------------------------------------------------------
# Output compilation
# ---------------------------------------------------------------------------


def compile_markdown(
    prompt: str,
    results: list[dict[str, Any]],
    output_path: Path,
    model: str,
) -> None:
    """Compile all responses into a single markdown file.

    ``model`` goes in the run header as the model that actually answered — the
    site reads that line to tell captures apart.
    """

    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        "# Same Prompt, Ten Ways",
        f'> "{prompt}"',
        f"> Run: {ts} | Model: {model}",
        "> Per-substance sweet-spot intensity (see script source for mapping)",
        "",
        "---",
        "",
    ]

    total_tokens_in = 0
    total_tokens_out = 0

    for result in results:
        substance = result["substance"]
        display, emoji = SUBSTANCE_DISPLAY[substance]
        character = SUBSTANCE_CHARACTERS[substance]

        lines.extend(
            [
                f"## {emoji} {display} — *{character}*",
                f"**Intensity:** {result['intensity']}",
                "",
                result["response"].strip(),
                "",
                "---",
                "",
            ]
        )

        total_tokens_in += result.get("tokens_in", 0)
        total_tokens_out += result.get("tokens_out", 0)

    lines.append("---")
    lines.append(f"*{len(results)} responses | {total_tokens_in:,} tokens in | {total_tokens_out:,} tokens out*")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines))
    print(f"  Compiled: {output_path}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Same-prompt-ten-ways: one prompt, 10 altered-state voices.")
    parser.add_argument("prompt", help="The prompt to send to all 10 substances.")
    parser.add_argument(
        "--model",
        default=None,
        help="Model to use (default: TEMPORAL_LAB_MODEL, else deepseek-v4.1-flash on OpenCode Go, deepseek-v4-pro elsewhere)",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="OpenAI-compatible endpoint (default: the temporal lab's rules — OpenCode Go, DeepSeek, OpenRouter)",
    )
    parser.add_argument(
        "--output",
        "-o",
        default=None,
        help="Output directory (default: experiments/same-prompt/output/, or a fresh temp dir under --dry-run)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Skip API calls, return stubs.")
    parser.add_argument("--temperature", type=float, default=0.85, help="Temperature (default: 0.85)")
    parser.add_argument("--substance", "-s", default=None, help="Run only one substance (for testing).")
    return parser.parse_args(argv)


def select_substances(requested: str | None) -> list[str] | None:
    """Return the substances to run, or None if the requested one is unknown."""
    if requested is None:
        return SUBSTANCE_ORDER
    if requested not in SUBSTANCE_ORDER:
        print(f"Unknown substance: {requested}")
        print(f"Available: {', '.join(SUBSTANCE_ORDER)}")
        return None
    return [requested]


def output_path_for(prompt: str, output_dir: str | None, dry_run: bool = False) -> Path:
    """Build the markdown output path from the prompt and run timestamp.

    Dry-run output is scratch by default: without an explicit ``--output`` it
    goes to a fresh temp directory so the tracked data directory
    (``experiments/same-prompt/output/``) is never modified. An explicit
    ``--output`` is honored as-is in both dry and live runs.
    """
    if dry_run and output_dir is None:
        directory = Path(tempfile.mkdtemp(prefix="run-ten-ways-dry-run-"))
    else:
        directory = Path(output_dir) if output_dir else Path(__file__).resolve().parent / "output"
    # Safe filename from prompt
    safe_prompt = re.sub(r"[^a-zA-Z0-9]+", "-", prompt.lower())[:MAX_FILENAME_STEM].strip("-")
    return directory / f"{safe_prompt}-{datetime.now().strftime('%Y%m%d-%H%M')}.md"


def run_substance(
    substance: str,
    prompt: str,
    model: str,
    temperature: float,
    dry_run: bool,
    base_url: str = "",
) -> dict[str, Any] | None:
    """Run one substance and return its result row (None if skipped or failed)."""
    display, emoji = SUBSTANCE_DISPLAY[substance]
    character = SUBSTANCE_CHARACTERS[substance]
    intensity_level, intensity_desc = SWEET_SPOTS[substance]

    print(f"  {emoji} {display:12s} ({character}) @ {intensity_level}... ", end="", flush=True)
    start = time.time()

    try:
        skill_md = load_skill(substance)
    except FileNotFoundError as e:
        print(f"SKIP ({e})")
        return None

    messages = build_messages(substance, skill_md, intensity_level, intensity_desc, prompt)

    if dry_run:
        response = dry_run_stub(substance, prompt)
        tokens_in = tokens_out = 0
    else:
        try:
            response, tokens_in, tokens_out = invoke_model(
                messages, model=model, temperature=temperature, base_url=base_url, substance=substance
            )
        except Exception as e:
            elapsed = time.time() - start
            print(f"FAILED ({e}) [{elapsed:.1f}s]")
            return None

    elapsed = time.time() - start
    print(f"OK [{elapsed:.1f}s, {tokens_in + tokens_out} tokens]")

    return {
        "substance": substance,
        "intensity": f"{intensity_level} ({intensity_desc})",
        "response": response,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "elapsed": elapsed,
    }


def main() -> int:
    args = parse_args()

    substances = select_substances(args.substance)
    if substances is None:
        return 1

    output_file = output_path_for(args.prompt, args.output, dry_run=args.dry_run)

    model, base_url = resolve_config(args.model)
    if args.base_url:
        base_url = args.base_url
        model = llm_provider.model_for(base_url, model)

    print(f'  Prompt: "{args.prompt}"')
    print(f"  Model: {model}")
    print(f"  Endpoint: {llm_provider.provider_for(base_url).name} ({urlparse(base_url).hostname})")
    print(f"  Substances: {len(substances)}")
    print(f"  Output: {output_file}")
    print(f"  Dry-run: {args.dry_run}")
    print()

    total_start = time.time()
    results = [
        result
        for result in (
            run_substance(s, args.prompt, model, args.temperature, args.dry_run, base_url) for s in substances
        )
        if result is not None
    ]

    total_elapsed = time.time() - total_start
    print()
    print(f"  Done: {len(results)}/{len(substances)} succeeded in {total_elapsed:.1f}s")

    if results:
        compile_markdown(args.prompt, results, output_file, model)

    return 0 if len(results) == len(substances) else 1


if __name__ == "__main__":
    sys.exit(main())

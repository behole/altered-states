#!/usr/bin/env python3
"""
Extract interesting insights and patterns from temporal journals.
"""

import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from characters import resolve_base_path

# A journal needs at least this many entries before patterns are meaningful.
MIN_ENTRIES = 2
# Emotional stability buckets, measured as distinct emotions per character.
FOCUSED_EMOTION_COUNT = 1
NARROW_EMOTION_COUNT = 2
# Only characters with this many cycles get a development observation.
MIN_CYCLES_FOR_OBSERVATION = 3
# How many of the most common emotions to report.
TOP_EMOTIONS = 3


def collect_insights(journals_path: Path) -> list[dict[str, Any]]:
    """Compute one insight record per character with enough journal history."""
    insights: list[dict[str, Any]] = []

    # A directory lists its files in no fixed order, and it differs between
    # machines. A report read next to yesterday's needs one.
    for journal_file in sorted(journals_path.glob("*_journal.json")):
        substance = journal_file.stem.replace("_journal", "")

        with open(journal_file) as f:
            journal: list[dict[str, Any]] = json.load(f)

        if len(journal) < MIN_ENTRIES:
            continue

        # A cycle the journal can speak about. The entry a character starts
        # with has no experience, and a silence is not a cycle but the
        # absence of one: the outage journals hold eleven thousand of those.
        cycles = [entry for entry in journal if isinstance(entry.get("experience"), dict) and not entry.get("error")]
        if not cycles:
            continue
        # A few cycles come back without their numbers. They are cycles, but
        # they cannot be ranked.
        measured = [entry for entry in cycles if _has_numbers(entry["experience"])]
        if not measured:
            continue

        # In the order they first appear, so the report reads the same on
        # every run.
        unique_emotions = list(dict.fromkeys(entry["emotional_state"] for entry in cycles))

        most_intense = max(measured, key=lambda x: x["experience"]["intensity"])
        most_novel = max(measured, key=lambda x: x["experience"]["novelty"])

        insights.append(
            {
                "substance": substance,
                "cycles": len(cycles),
                "emotional_range": unique_emotions,
                "emotional_stability": len(unique_emotions),
                "most_intense": most_intense["experience"]["description"],
                "intensity_score": most_intense["experience"]["intensity"],
                "most_novel": most_novel["experience"]["description"],
                "novelty_score": most_novel["experience"]["novelty"],
                "recent_state": cycles[-1]["emotional_state"],
            }
        )

    return insights


def _has_numbers(experience: dict[str, Any]) -> bool:
    """True when a cycle carries the intensity and novelty it is ranked by."""
    return all(
        isinstance(experience.get(key), (int, float)) and not isinstance(experience.get(key), bool)
        for key in ("intensity", "novelty")
    )


def character_lines(insights: list[dict[str, Any]]) -> list[str]:
    """Render the per-character section."""
    lines = ["Character Insights", "-" * 30]
    for insight in insights:
        lines.extend(
            [
                "",
                f"  {str(insight['substance']).title()}:",
                f"   Cycles: {insight['cycles']}",
                f"   Emotional Range: {', '.join(insight['emotional_range'])}",
                f"   Stability: {insight['emotional_stability']}/5 emotions",
                f"   Most Intense: '{insight['most_intense']}' ({insight['intensity_score']:.2f})",
                f"   Most Novel: '{insight['most_novel']}' ({insight['novelty_score']:.2f})",
                f"   Current State: {insight['recent_state']}",
            ]
        )
    return lines


def trend_for(stability: int) -> str:
    """Describe an emotional-stability count as an observation."""
    if stability == FOCUSED_EMOTION_COUNT:
        return "Highly focused evolution"
    if stability <= NARROW_EMOTION_COUNT:
        return "Exploring different emotional states"
    return "Broad emotional exploration"


def cross_character_lines(insights: list[dict[str, Any]]) -> list[str]:
    """Render cross-character patterns and development observations."""
    lines = ["", "Cross-Character Patterns", "-" * 30]

    # Each character's range holds each of its states once, so a count here
    # is the number of characters that know the state, not how often it came.
    # Ties break on the name, so the order is not the order of the list.
    characters_per_state = Counter(state for insight in insights for state in insight["emotional_range"])
    ranked = sorted(characters_per_state.items(), key=lambda item: (-item[1], item[0]))

    lines.append("Most Common Emotional States:")
    for emotion, count in ranked[:TOP_EMOTIONS]:
        lines.append(f"   {emotion}: {count} characters")

    lines.extend(["", "Development Observations:"])
    for insight in insights:
        if insight["cycles"] < MIN_CYCLES_FOR_OBSERVATION:
            continue
        lines.append(f"   {insight['substance']}: {trend_for(insight['emotional_stability'])}")

    return lines


def analyze_patterns() -> None:
    """Analyze emotional patterns and insights across characters."""
    base_path = resolve_base_path()
    journals_path = base_path / "journals"

    lines = [
        "Temporal Insights & Patterns",
        "=" * 50,
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]

    insights = collect_insights(journals_path)
    if insights:
        lines.extend(character_lines(insights))
        lines.extend(cross_character_lines(insights))

    for line in lines:
        print(line)

    # Persist plain text report
    report_file = base_path / "insights_report.txt"
    report_file.write_text("\n".join(lines) + "\n")
    print()
    print(f"Report saved to {report_file}")


if __name__ == "__main__":
    analyze_patterns()

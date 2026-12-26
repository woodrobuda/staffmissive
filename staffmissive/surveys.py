"""Scoring profiles for validated instruments: severity bands, minimal important difference, self-harm item.

Bands and MID values are the commonly published ones; trend output is labeled "not a diagnosis". Nothing here
interprets scores for patients.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    name: str
    items: tuple[str, ...]
    min_value: int
    max_value: int
    bands: tuple[tuple[int, int, str], ...]
    mid: int
    self_harm_item: str | None = None


PROFILES: dict[str, Profile] = {
    "phq9": Profile(
        name="PHQ-9",
        items=tuple(f"q{i}" for i in range(1, 10)),
        min_value=0,
        max_value=3,
        bands=(
            (0, 4, "minimal"),
            (5, 9, "mild"),
            (10, 14, "moderate"),
            (15, 19, "moderately severe"),
            (20, 27, "severe"),
        ),
        mid=5,
        self_harm_item="q9",
    ),
    "gad7": Profile(
        name="GAD-7",
        items=tuple(f"q{i}" for i in range(1, 8)),
        min_value=0,
        max_value=3,
        bands=((0, 4, "minimal"), (5, 9, "mild"), (10, 14, "moderate"), (15, 21, "severe")),
        mid=4,
    ),
}

TREND_LABEL = "Not a diagnosis. Published severity bands shown for clinician reference only."

CRISIS_RESPONSE = {
    "show": True,
    "message": "If you are thinking about hurting yourself, call or text 988 now (Suicide & Crisis Lifeline). "
    "If you are in immediate danger, call 911.",
    "resources": [{"name": "988 Suicide & Crisis Lifeline", "contact": "988"}, {"name": "Emergency", "contact": "911"}],
    "care_team_notified": True,
}

REMINDER_TEXT = "You have a check-in waiting in your care app."  # PHI-free by design
INCOMPLETE_NOTE = "Started, not completed"  # neutral; no inferred reason


def band(profile: Profile, score: int) -> str:
    for lo, hi, label in profile.bands:
        if lo <= score <= hi:
            return label
    return "out of range"


def self_harm_positive(profile: Profile | None, answers: dict[str, int]) -> bool:
    """Any answer above 'not at all' (0) on the self-harm item."""
    if profile is None or profile.self_harm_item is None:
        return False
    return answers.get(profile.self_harm_item, 0) > 0


def validate_question_keys(profile: Profile, keys: set[str]) -> bool:
    return keys == set(profile.items)

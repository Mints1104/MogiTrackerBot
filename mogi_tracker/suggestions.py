"""Suggestions ("Did you mean ...?") for course names that don't resolve to a track."""

from __future__ import annotations

import difflib
import re
from typing import Final

from mogi_tracker.database import TRACK_ALIASES, TRACK_SEED

# Typed chat messages only get a suggestion at or above STRONG_MATCH, so ordinary chat like
# "gg 2" stays unanswered. Slash commands (clearly meant as entries) go down to WEAK_MATCH.
STRONG_MATCH: Final[float] = 0.8
WEAK_MATCH: Final[float] = 0.6
# Text this short is compared with abbreviations only, so "gg" isn't scored against a full
# name like "Great ? Block Ruins".
SHORT_INPUT_LENGTH: Final[int] = 4
MAX_SUGGESTIONS: Final[int] = 3


def _key(value: str) -> str:
    # Same normalisation as the track_aliases table.
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def _build_keys() -> tuple[dict[str, str], dict[str, str]]:
    abbr_keys: dict[str, str] = {}
    name_keys: dict[str, str] = {}
    for abbr, full_name in TRACK_SEED:
        abbr_keys.setdefault(_key(abbr), abbr)
        name_keys.setdefault(_key(full_name), abbr)
    for alias, abbr in TRACK_ALIASES.items():
        abbr_keys.setdefault(_key(alias), abbr)
    return abbr_keys, name_keys


_ABBR_KEYS, _NAME_KEYS = _build_keys()


def suggest_tracks(raw: str, strong_only: bool = False) -> list[str]:
    """Track abbreviations the text probably meant, best first (at most MAX_SUGGESTIONS)."""
    key = _key(raw)
    if not key:
        return []

    # Retro tracks start with "r" (rSGB), which is easy to leave off. It can't simply be
    # accepted without asking, because WS and rWS are different tracks.
    prefixed = _ABBR_KEYS.get("R" + key)
    if prefixed is not None:
        return [prefixed]

    candidates = dict(_ABBR_KEYS)
    if len(key) > SHORT_INPUT_LENGTH:
        candidates.update(_NAME_KEYS)

    cutoff = STRONG_MATCH if strong_only else WEAK_MATCH
    best: dict[str, float] = {}
    for candidate, abbr in candidates.items():
        ratio = difflib.SequenceMatcher(None, key, candidate).ratio()
        if ratio >= cutoff and ratio > best.get(abbr, 0.0):
            best[abbr] = ratio

    # sorted() is stable, so equal scores keep TRACK_SEED order.
    ranked = sorted(best, key=lambda abbr: -best[abbr])
    return ranked[:MAX_SUGGESTIONS]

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
# Shortest text (and abbreviation) checked for a one-letter abbreviation typo.
MIN_ABBR_TYPO_LENGTH: Final[int] = 3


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


def _within_one_edit(a: str, b: str) -> bool:
    """Whether a and b differ by at most one substituted, inserted, deleted or swapped letter."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diffs = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diffs) == 1:
            return True
        # Two neighbouring letters swapped: sgb / sbg.
        return (
            len(diffs) == 2
            and diffs[1] == diffs[0] + 1
            and a[diffs[0]] == b[diffs[1]]
            and a[diffs[1]] == b[diffs[0]]
        )
    shorter, longer = (a, b) if len(a) < len(b) else (b, a)
    for i in range(len(longer)):
        if longer[:i] + longer[i + 1 :] == shorter:
            return True
    return False


def _digits(value: str) -> str:
    return re.sub(r"[^0-9]", "", value)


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

    # One wrong, missing, extra or swapped letter in an abbreviation (sgd, sdb, rsgd for rSGB).
    # Similarity ratios score these too low, because the abbreviations are so short. Two-letter
    # text and abbreviations are skipped: too much chat is one letter away from them (dc: DD, CC,
    # BC; nah: AH; sup: SP).
    # The numbers must match exactly: the typo has to be in the letters, or chat like "afk" would
    # be one letter from rAF2 and "ktbb" would suggest rKTB2 ahead of rKTB.
    near: list[str] = []
    if len(key) >= MIN_ABBR_TYPO_LENGTH:
        for candidate, abbr in _ABBR_KEYS.items():
            if len(candidate) < MIN_ABBR_TYPO_LENGTH or _digits(candidate) != _digits(key):
                continue
            # With the "r" added back, only a wrong or swapped letter counts (sgd -> rsgd ~ rSGB);
            # a missing or extra one on top would also catch chat like "was" (rwas ~ rWS).
            r_key = "R" + key
            if abbr not in near and (
                _within_one_edit(key, candidate)
                or (len(r_key) == len(candidate) and _within_one_edit(r_key, candidate))
            ):
                near.append(abbr)
    if near:
        return near[:MAX_SUGGESTIONS]

    # Short text is covered by the checks above for typed messages: similarity ratios between
    # such short strings are too generous (nah vs AH scores 0.8).
    if strong_only and len(key) <= SHORT_INPUT_LENGTH:
        return []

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

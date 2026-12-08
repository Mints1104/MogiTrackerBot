from __future__ import annotations

import pytest

from mogi_tracker.database import TRACK_SEED
from mogi_tracker.suggestions import suggest_tracks


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("sgb", "rSGB"),
        ("dkp", "rDKP"),
        ("WSh", "rWSh"),
        ("faraway oassis", "FO"),
        ("shy guy bazar", "rSGB"),
        ("choco mountian", "rCM"),
        ("rainbow rd", "RR"),
        ("dry bone burnout", "DBB"),
        ("dkss", "DKS"),
        ("wario stadum", "rWS"),
        # Version 1.9.0 sub-courses.
        ("dh2", "rDH2"),
        ("ktb2", "rKTB2"),
        ("sgd2", "rSGB2"),
        ("desert hils 2", "rDH2"),
        # One wrong, swapped, missing or extra letter in an abbreviation, with or without the r.
        ("sdb", "rSGB"),
        ("sgd", "rSGB"),
        ("rsgd", "rSGB"),
        ("sbg", "rSGB"),
        ("dsk", "DKS"),
        ("gbt", "GBR"),
        ("rktbb", "rKTB"),
        ("dbd", "DBB"),
    ],
)
def test_typos_and_missing_r_prefix_get_a_strong_suggestion(raw: str, expected: str) -> None:
    assert suggest_tracks(raw, strong_only=True)[0] == expected


@pytest.mark.parametrize(
    "chat",
    ["gg", "lol", "ok", "nice", "ty", "wp", "rip", "bruh", "omg", "idk", "pog", "same", "lag", "dc",
     "i got", "went home", "race", "close", "last", "nah", "sup", "was", "afk", "yes", "bad", "brb",
     "btw", "ugh", ""],
)
def test_chat_gets_no_strong_suggestion(chat: str) -> None:
    assert suggest_tracks(chat, strong_only=True) == []


def test_loose_suggestions_list_several_close_tracks_best_first() -> None:
    assert suggest_tracks("wario stadum") == ["rWS", "rWS2", "rWSh"]
    assert suggest_tracks("mario circut")[0] == "rMC"
    assert len(suggest_tracks("mario circut")) == 3


def test_suggestions_are_real_tracks() -> None:
    known = {abbr for abbr, _ in TRACK_SEED}
    for raw in ("sgb", "ghost valey", "choco iland 1", "peach stadum", "ktbb"):
        suggestions = suggest_tracks(raw)
        assert suggestions, raw
        assert set(suggestions) <= known

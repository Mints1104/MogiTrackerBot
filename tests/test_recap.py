from __future__ import annotations

from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from mogi_tracker.database import MAX_MOGI_RACES, Database, RaceEntry
from mogi_tracker.recap import BAD, GOOD, MUTED, Recap, build_recap, comparison, printable_name, render_recap_card

USER = 42


def play(db: Database, placement: int, races: int = MAX_MOGI_RACES, gamemode: int = 12, user: int = USER) -> int:
    mogi_id, _ = db.create_mogi_or_get_active(0, user, gamemode)
    for _ in range(races):
        db.add_race_entry(mogi_id, "FO", placement)
    db.stop_mogi(mogi_id)
    return mogi_id


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = Database(str(tmp_path / "recap.db"))
    database.initialize()
    return database


def test_recap_compares_with_the_users_other_mogis_in_that_gamemode(db: Database) -> None:
    first = play(db, 1)
    assert build_recap(db, USER, first).usual_points is None
    play(db, 12)
    play(db, 1, gamemode=24)
    play(db, 3, user=99)
    latest = play(db, 2)

    recap = build_recap(db, USER, latest)

    assert recap.points == 144
    assert recap.usual_points == (180 + 12) / 2
    assert comparison(recap) == ("▲ 48 above your average", GOOD)


def test_recap_is_only_for_the_users_completed_mogis(db: Database) -> None:
    assert build_recap(db, USER, play(db, 1, races=5)) is None
    assert build_recap(db, USER, play(db, 1, user=99)) is None
    assert build_recap(db, USER, 12345) is None


def test_recap_date_uses_the_users_timezone(db: Database) -> None:
    mogi_id = play(db, 1)
    conn = db.connect()
    with conn:
        conn.execute("UPDATE mogis SET created_at = '2026-12-20T23:30:00+00:00'")
    conn.close()

    assert build_recap(db, USER, mogi_id).date == "20 Dec 2026"
    assert build_recap(db, USER, mogi_id, ZoneInfo("Europe/Paris")).date == "21 Dec 2026"


def test_comparison_below_and_level() -> None:
    races = tuple(RaceEntry(n, "FO", "Faraway Oasis", 1) for n in range(1, 13))
    assert comparison(Recap(12, "", races, 190.0)) == ("▼ 10 below your average", BAD)
    assert comparison(Recap(12, "", races, 180.2)) == ("Level with your average", MUTED)
    assert comparison(Recap(12, "", races, None)) is None


def test_printable_name_skips_what_the_font_cannot_draw() -> None:
    assert printable_name(["🔥 Zoé 🔥", "zoe"]) == "Zoé"
    assert printable_name(["マリオ", "mario_fan"]) == "mario_fan"
    assert printable_name(["マリオ"]) == "Player"
    assert len(printable_name(["x" * 32])) == 28


def test_render_recap_card_handles_formula_names_and_routes() -> None:
    races = tuple(RaceEntry(n, "WS→rKTB", "", 24) for n in range(1, 13))
    png = render_recap_card(Recap(24, "21 Dec 2026", races, None), ["$x^$"])
    assert png.startswith(b"\x89PNG")

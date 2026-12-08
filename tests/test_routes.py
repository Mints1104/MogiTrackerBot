from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from bot import CourseError, resolve_course
from mogi_tracker.database import (
    MAX_MOGI_RACES,
    ROUTE_KIND,
    TRACK_SEED,
    Database,
)
from mogi_tracker.routes import (
    ROUTES,
    ROUTES_BY_DESTINATION,
    destinations_from,
    is_valid_route,
    split_route,
)

# Figures published on mariowiki.com/Route; they guard the hand-transcribed table.
WIKI_ROUTES_PER_DESTINATION = {
    "MBC": 8, "CC": 10, "WS": 5, "DKS": 3, "rDH": 5, "rSGB": 5, "rWS": 8, "rAF": 5,
    "rDKP": 7, "SP": 7, "rSHS": 4, "rWSh": 6, "rKTB": 8, "FO": 8, "PS": 9, "rPB": 5,
    "SSS": 8, "rDDJ": 5, "GBR": 4, "CCF": 10, "DD": 9, "BCi": 5, "DBB": 8, "rMMM": 9,
    "rCM": 10, "rTF": 11, "BC": 6, "AH": 5, "rMC": 8, "RR": 1,
}
WIKI_ONE_WAY_ROUTES = {
    ("rMC", "PS"), ("PS", "RR"), ("rSHS", "CCF"), ("rSHS", "SSS"), ("DKS", "PS"),
    ("DKS", "rDH"), ("DKS", "MBC"), ("rDH", "rKTB"), ("WS", "rKTB"), ("GBR", "rKTB"),
}


def build_db(tmp_path: Path) -> Database:
    db = Database(str(tmp_path / "routes.db"))
    db.initialize()
    return db


def test_route_table_matches_wiki_totals() -> None:
    assert len(ROUTES) == 202
    assert len(set(ROUTES)) == 202
    assert {dest: len(origins) for dest, origins in ROUTES_BY_DESTINATION.items()} == (
        WIKI_ROUTES_PER_DESTINATION
    )


def test_route_table_one_way_routes_match_wiki() -> None:
    route_set = set(ROUTES)
    one_way = {(a, b) for a, b in route_set if (b, a) not in route_set}

    assert one_way == WIKI_ONE_WAY_ROUTES


def test_routes_only_use_known_non_snes_tracks() -> None:
    snes = {abbr for abbr, name in TRACK_SEED if re.search(r" \d$", name)}
    known = {abbr for abbr, _ in TRACK_SEED} - snes

    for origin, destination in ROUTES:
        assert origin in known and destination in known
        assert origin != destination


def test_rainbow_road_only_reachable_from_peach_stadium() -> None:
    assert destinations_from("RR") == []
    assert ROUTES_BY_DESTINATION["RR"] == ("PS",)
    assert is_valid_route("PS", "RR")


@pytest.mark.parametrize(
    "raw",
    ["WS -> KTB", "WS->KTB", "WS to KTB", "ws TO ktb", "WS > KTB", "WS → rKTB", "WS=>rKTB"],
)
def test_split_route_accepts_all_separators(raw: str) -> None:
    start, end = split_route(raw)

    assert start.upper() == "WS"
    assert end.upper() in ("KTB", "RKTB")


@pytest.mark.parametrize("raw", ["Toad's Factory", "WS ->", "-> KTB", "Sky-High Sundae"])
def test_split_route_ignores_non_routes(raw: str) -> None:
    assert split_route(raw) is None


@pytest.mark.parametrize(
    "raw",
    ["WS -> rKTB", "WS to rKTB", "Whistlestop Summit to Koopa Troopa Beach", "ws>rktb", "WS→rKTB"],
)
def test_resolve_course_resolves_route_spellings(tmp_path: Path, raw: str) -> None:
    db = build_db(tmp_path)

    assert resolve_course(db, raw) == ("WS→rKTB", "Whistlestop Summit → Koopa Troopa Beach")


def test_resolve_course_still_resolves_plain_tracks(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    assert resolve_course(db, "faraway oasis") == ("FO", "Faraway Oasis")


def test_resolve_course_rejects_reverse_of_one_way_route(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    with pytest.raises(CourseError) as error:
        resolve_course(db, "rKTB -> WS")

    message = str(error.value)
    assert message.startswith("rKTB → WS isn't a route in Mario Kart World.")
    assert "From rKTB you can go to: " in message
    assert "rDDJ" in message


def test_resolve_course_rejects_routes_from_snes_tracks(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    with pytest.raises(CourseError, match="rMC1 has no routes leading out of it."):
        resolve_course(db, "rMC1 -> FO")


def test_resolve_course_reports_unknown_track_in_route(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    with pytest.raises(CourseError, match="Unknown track 'Nowhere'"):
        resolve_course(db, "Nowhere -> FO")


def test_all_routes_are_seeded_as_route_kind(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    with db.connect() as conn:
        count = conn.execute(
            "SELECT COUNT(*) AS total FROM tracks WHERE kind = ?", (ROUTE_KIND,)
        ).fetchone()["total"]
        ws_ktb = conn.execute(
            "SELECT full_name, kind FROM tracks WHERE abbr = ?", ("WS→rKTB",)
        ).fetchone()

    assert count == 202
    assert tuple(ws_ktb) == ("Whistlestop Summit → Koopa Troopa Beach", ROUTE_KIND)


def test_track_stats_keep_routes_and_tracks_separate(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    mogi_id, _ = db.create_mogi_or_get_active(1, 90, 12)
    db.add_race_entry(mogi_id, "WS→rKTB", 2)
    db.add_race_entry(mogi_id, "WS→rKTB", 4)
    for _ in range(MAX_MOGI_RACES - 2):
        db.add_race_entry(mogi_id, "rKTB", 9)
    db.stop_mogi(mogi_id)

    track_stats = db.get_track_stats_for_user(1, 90, 12)
    route_stats = db.get_track_stats_for_user(1, 90, 12, ROUTE_KIND)
    month = db.get_track_stats_months_for_user(1, 90, 12)[0]
    monthly_routes = db.get_track_stats_for_user(1, 90, 12, ROUTE_KIND, month=month)

    assert [(row.track_abbr, row.races) for row in track_stats] == [("rKTB", 10)]
    assert [(row.track_abbr, row.races, row.average_placement) for row in route_stats] == [
        ("WS→rKTB", 2, 3.0)
    ]
    assert [row.track_abbr for row in monthly_routes] == ["WS→rKTB"]


def test_initialize_adds_kind_column_to_existing_database(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE tracks (abbr TEXT PRIMARY KEY, full_name TEXT NOT NULL)")
        conn.execute("INSERT INTO tracks VALUES ('FO', 'Faraway Oasis')")
    conn.close()

    db = Database(str(db_path))
    db.initialize()

    with db.connect() as conn:
        fo_kind = conn.execute("SELECT kind FROM tracks WHERE abbr = 'FO'").fetchone()["kind"]
        routes = conn.execute(
            "SELECT COUNT(*) AS total FROM tracks WHERE kind = 'route'"
        ).fetchone()["total"]

    assert fo_kind == "track"
    assert routes == 202

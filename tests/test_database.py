from __future__ import annotations

from pathlib import Path

from mogi_tracker.database import Database, MAX_MOGI_RACES


def build_db(tmp_path: Path, name: str = "test.db") -> Database:
    db = Database(str(tmp_path / name))
    db.initialize()
    return db


def test_create_mogi_or_get_active_is_idempotent(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    first_id, created_first = db.create_mogi_or_get_active(1, 99, 12)
    second_id, created_second = db.create_mogi_or_get_active(1, 99, 12)

    assert created_first is True
    assert created_second is False
    assert second_id == first_id


def test_race_cap_is_enforced_at_12(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(1, 10, 24)

    for _ in range(MAX_MOGI_RACES):
        result = db.add_race_entry(mogi_id, "BC", 1)
        assert result.entry is not None

    extra = db.add_race_entry(mogi_id, "BC", 1)
    assert extra.entry is None
    assert extra.reason == "limit"


def test_stop_marks_completed_or_cancelled_based_on_12_races(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    completed_id, _ = db.create_mogi_or_get_active(1, 20, 12)
    for _ in range(MAX_MOGI_RACES):
        db.add_race_entry(completed_id, "rMC", 1)
    completed = db.stop_mogi(completed_id)

    cancelled_id, _ = db.create_mogi_or_get_active(1, 20, 12)
    for _ in range(5):
        db.add_race_entry(cancelled_id, "rMC", 1)
    cancelled = db.stop_mogi(cancelled_id)

    assert completed is not None
    assert completed.status == "COMPLETED"
    assert cancelled is not None
    assert cancelled.status == "CANCELLED"


def test_delete_race_entry_renumbers_following_races(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(1, 30, 12)

    db.add_race_entry(mogi_id, "rMC", 3)
    db.add_race_entry(mogi_id, "PS", 5)
    db.add_race_entry(mogi_id, "BC", 2)

    deleted = db.delete_race_entry(mogi_id, 2)
    entries = db.list_entries(mogi_id)

    assert deleted is True
    assert [(e.race_number, e.track_abbr) for e in entries] == [(1, "rMC"), (2, "BC")]


def test_track_stats_uses_completed_mogis_only(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    # Completed mogi contributes to stats.
    done_id, _ = db.create_mogi_or_get_active(1, 40, 24)
    db.add_race_entry(done_id, "rMC", 2)
    db.add_race_entry(done_id, "rMC", 6)
    for _ in range(MAX_MOGI_RACES - 2):
        db.add_race_entry(done_id, "BC", 5)
    db.stop_mogi(done_id)

    # Cancelled mogi should not contribute.
    cancelled_id, _ = db.create_mogi_or_get_active(1, 40, 24)
    db.add_race_entry(cancelled_id, "rMC", 12)
    db.stop_mogi(cancelled_id)

    stats = db.get_track_stats_for_user(1, 40, 24)
    rmc = next(item for item in stats if item.track_abbr == "rMC")

    assert rmc.races == 2
    assert round(rmc.average_placement, 2) == 4.00
    assert rmc.best_placement == 2
    assert rmc.worst_placement == 6


def test_track_stats_ordered_by_lowest_average(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    done_id, _ = db.create_mogi_or_get_active(2, 50, 24)
    db.add_race_entry(done_id, "FO", 2)
    db.add_race_entry(done_id, "FO", 4)
    db.add_race_entry(done_id, "BC", 8)
    db.add_race_entry(done_id, "BC", 10)
    for _ in range(MAX_MOGI_RACES - 4):
        db.add_race_entry(done_id, "PS", 6)
    db.stop_mogi(done_id)

    stats = db.get_track_stats_for_user(2, 50, 24)
    assert [item.track_abbr for item in stats][:3] == ["FO", "PS", "BC"]


def test_mogi_stats_uses_completed_mogis_only(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    completed_id, _ = db.create_mogi_or_get_active(3, 60, 24)
    db.add_race_entry(completed_id, "rMC", 2)
    db.add_race_entry(completed_id, "rMC", 6)
    for _ in range(MAX_MOGI_RACES - 2):
        db.add_race_entry(completed_id, "BC", 5)
    db.stop_mogi(completed_id)

    cancelled_id, _ = db.create_mogi_or_get_active(3, 60, 24)
    db.add_race_entry(cancelled_id, "rMC", 12)
    db.stop_mogi(cancelled_id)

    completed_12p_id, _ = db.create_mogi_or_get_active(3, 60, 12)
    for _ in range(MAX_MOGI_RACES):
        db.add_race_entry(completed_12p_id, "FO", 1)
    db.stop_mogi(completed_12p_id)

    stats = db.get_mogi_stats_for_user(3, 60, 24)

    assert len(stats) == 1
    assert stats[0].mogi_id == completed_id
    assert stats[0].races == MAX_MOGI_RACES
    assert round(stats[0].average_placement, 2) == 4.83
    assert stats[0].best_placement == 2
    assert stats[0].worst_placement == 6


def test_initialize_migrates_legacy_wario_shipyard_abbreviation(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO tracks (abbr, full_name) VALUES (?, ?)",
            ("rWsh", "Wario Shipyard"),
        )
        cursor = conn.execute(
            """
            INSERT INTO mogis (guild_id, user_id, gamemode, status, created_at)
            VALUES (?, ?, ?, 'ACTIVE', ?)
            """,
            ("1", "999", 12, "2026-03-24T00:00:00+00:00"),
        )
        mogi_id = int(cursor.lastrowid)
        conn.execute(
            """
            INSERT INTO race_entries (mogi_id, race_number, track_abbr, placement, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (mogi_id, 1, "rWsh", 2, "2026-03-24T00:01:00+00:00"),
        )

    db.initialize()

    migrated_entries = db.list_entries(mogi_id)
    assert migrated_entries[0].track_abbr == "rWSh"

    with db.connect() as conn:
        legacy_track = conn.execute(
            "SELECT 1 FROM tracks WHERE abbr = ?",
            ("rWsh",),
        ).fetchone()
    assert legacy_track is None


def test_initialize_migrates_legacy_koopa_troopa_beach_abbreviation(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO tracks (abbr, full_name) VALUES (?, ?)",
            ("KTB", "Koopa Troopa Beach"),
        )
        cursor = conn.execute(
            """
            INSERT INTO mogis (guild_id, user_id, gamemode, status, created_at)
            VALUES (?, ?, ?, 'ACTIVE', ?)
            """,
            ("1", "888", 12, "2026-03-24T00:00:00+00:00"),
        )
        mogi_id = int(cursor.lastrowid)
        conn.execute(
            """
            INSERT INTO race_entries (mogi_id, race_number, track_abbr, placement, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (mogi_id, 1, "KTB", 3, "2026-03-24T00:01:00+00:00"),
        )

    db.initialize()

    migrated_entries = db.list_entries(mogi_id)
    assert migrated_entries[0].track_abbr == "rKTB"

    with db.connect() as conn:
        legacy_track = conn.execute(
            "SELECT 1 FROM tracks WHERE abbr = ?",
            ("KTB",),
        ).fetchone()
    assert legacy_track is None


def test_resolve_track_accepts_legacy_ktb_alias(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    resolved = db.resolve_track("KTB")

    assert resolved is not None
    assert resolved[0] == "rKTB"


def test_active_mogi_is_global_per_user_across_guilds(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    first_id, created_first = db.create_mogi_or_get_active(100, 777, 12)
    second_id, created_second = db.create_mogi_or_get_active(200, 777, 12)

    assert created_first is True
    assert created_second is False
    assert second_id == first_id


def test_stats_are_global_per_user_across_guilds(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    done_id, _ = db.create_mogi_or_get_active(10, 501, 24)
    for _ in range(MAX_MOGI_RACES):
        db.add_race_entry(done_id, "rMC", 4)
    db.stop_mogi(done_id)

    track_stats = db.get_track_stats_for_user(99, 501, 24)
    mogi_stats = db.get_mogi_stats_for_user(99, 501, 24)

    assert len(track_stats) == 1
    assert track_stats[0].track_abbr == "rMC"
    assert len(mogi_stats) == 1
    assert mogi_stats[0].mogi_id == done_id

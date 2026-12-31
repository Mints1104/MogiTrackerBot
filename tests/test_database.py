from __future__ import annotations

from pathlib import Path
from zoneinfo import ZoneInfo

from mogi_tracker.database import (
    MAX_MOGI_RACES,
    TRACK_SEED,
    Database,
    generated_aliases,
    normalize_key,
)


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


def test_stop_marks_completed_partial_or_cancelled_by_race_count(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    completed_id, _ = db.create_mogi_or_get_active(1, 20, 12)
    for _ in range(MAX_MOGI_RACES):
        db.add_race_entry(completed_id, "rMC", 1)
    completed = db.stop_mogi(completed_id)

    partial_id, _ = db.create_mogi_or_get_active(1, 20, 12)
    for _ in range(5):
        db.add_race_entry(partial_id, "rMC", 1)
    partial = db.stop_mogi(partial_id)

    empty_id, _ = db.create_mogi_or_get_active(1, 20, 12)
    cancelled = db.stop_mogi(empty_id)

    assert completed is not None
    assert completed.status == "COMPLETED"
    assert partial is not None
    assert partial.status == "PARTIAL"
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


def test_delete_race_entry_reports_a_missing_race_and_changes_nothing(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(1, 31, 12)
    db.add_race_entry(mogi_id, "rMC", 3)
    db.add_race_entry(mogi_id, "PS", 5)

    assert db.delete_race_entry(mogi_id, 3) is False
    assert [(e.race_number, e.track_abbr) for e in db.list_entries(mogi_id)] == [
        (1, "rMC"),
        (2, "PS"),
    ]


def test_track_seed_keys_never_point_at_two_tracks() -> None:
    """Each normalised abbreviation and full name must name one track, or an alias would
    silently resolve to whichever track came first in TRACK_SEED."""
    abbrs = [abbr for abbr, _ in TRACK_SEED]
    # The same abbreviation listed twice would quietly keep only the last full name.
    assert len(abbrs) == len(set(abbrs))
    owners: dict[str, set[str]] = {}
    for abbr, full_name in TRACK_SEED:
        for key in {normalize_key(abbr), normalize_key(full_name)}:
            if key:  # generated_aliases() skips empty keys too
                owners.setdefault(key, set()).add(abbr)
    assert {key: owner for key, owner in owners.items() if len(owner) > 1} == {}
    assert set(generated_aliases()) == set(owners)


def test_track_stats_count_completed_and_partial_mogis(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    # Completed mogi contributes to stats.
    done_id, _ = db.create_mogi_or_get_active(1, 40, 24)
    db.add_race_entry(done_id, "rMC", 2)
    db.add_race_entry(done_id, "rMC", 6)
    for _ in range(MAX_MOGI_RACES - 2):
        db.add_race_entry(done_id, "BC", 5)
    db.stop_mogi(done_id)

    # So does one stopped early.
    partial_id, _ = db.create_mogi_or_get_active(1, 40, 24)
    db.add_race_entry(partial_id, "rMC", 10)
    db.stop_mogi(partial_id)

    # Cancelled mogi should not contribute.
    cancelled_id, _ = db.create_mogi_or_get_active(1, 40, 24)
    db.add_race_entry(cancelled_id, "rMC", 12)
    db.stop_mogi(cancelled_id)
    # Stopped before PARTIAL existed.
    with db.connect() as conn:
        conn.execute("UPDATE mogis SET status = 'CANCELLED' WHERE id = ?", (cancelled_id,))

    stats = db.get_track_stats_for_user(1, 40, 24)
    rmc = next(item for item in stats if item.track_abbr == "rMC")

    assert rmc.races == 3
    assert round(rmc.average_placement, 2) == 6.00
    assert rmc.best_placement == 2
    assert rmc.worst_placement == 10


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


def test_track_stats_months_and_by_month_skip_cancelled_mogis(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    march_id, _ = db.create_mogi_or_get_active(1, 55, 24)
    db.add_race_entry(march_id, "rMC", 2)
    db.add_race_entry(march_id, "rMC", 4)
    for _ in range(MAX_MOGI_RACES - 2):
        db.add_race_entry(march_id, "BC", 6)
    with db.connect() as conn:
        conn.execute(
            "UPDATE mogis SET created_at = ? WHERE id = ?",
            ("2026-03-15T10:00:00+00:00", march_id),
        )
    db.stop_mogi(march_id)

    april_id, _ = db.create_mogi_or_get_active(1, 55, 24)
    db.add_race_entry(april_id, "rMC", 8)
    db.add_race_entry(april_id, "rMC", 10)
    for _ in range(MAX_MOGI_RACES - 2):
        db.add_race_entry(april_id, "FO", 3)
    with db.connect() as conn:
        conn.execute(
            "UPDATE mogis SET created_at = ? WHERE id = ?",
            ("2026-04-02T10:00:00+00:00", april_id),
        )
    db.stop_mogi(april_id)

    cancelled_id, _ = db.create_mogi_or_get_active(1, 55, 24)
    db.add_race_entry(cancelled_id, "rMC", 1)
    with db.connect() as conn:
        conn.execute(
            "UPDATE mogis SET created_at = ? WHERE id = ?",
            ("2026-04-03T10:00:00+00:00", cancelled_id),
        )
    db.stop_mogi(cancelled_id)
    # Stopped before PARTIAL existed.
    with db.connect() as conn:
        conn.execute("UPDATE mogis SET status = 'CANCELLED' WHERE id = ?", (cancelled_id,))

    partial_id, _ = db.create_mogi_or_get_active(1, 55, 24)
    db.add_race_entry(partial_id, "PS", 1)
    with db.connect() as conn:
        conn.execute(
            "UPDATE mogis SET created_at = ? WHERE id = ?",
            ("2026-05-03T10:00:00+00:00", partial_id),
        )
    db.stop_mogi(partial_id)

    months = db.get_track_stats_months_for_user(1, 55, 24)
    assert months == ["2026-03", "2026-04", "2026-05"]

    march_stats = db.get_track_stats_for_user(1, 55, 24, month="2026-03")
    march_rmc = next(item for item in march_stats if item.track_abbr == "rMC")
    assert march_rmc.races == 2
    assert round(march_rmc.average_placement, 2) == 3.00

    april_stats = db.get_track_stats_for_user(1, 55, 24, month="2026-04")
    april_rmc = next(item for item in april_stats if item.track_abbr == "rMC")
    assert april_rmc.races == 2
    assert round(april_rmc.average_placement, 2) == 9.00


def test_mogi_stats_uses_completed_mogis_only(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    completed_id, _ = db.create_mogi_or_get_active(3, 60, 24)
    db.add_race_entry(completed_id, "rMC", 2)
    db.add_race_entry(completed_id, "rMC", 6)
    for _ in range(MAX_MOGI_RACES - 2):
        db.add_race_entry(completed_id, "BC", 5)
    db.stop_mogi(completed_id)

    partial_id, _ = db.create_mogi_or_get_active(3, 60, 24)
    db.add_race_entry(partial_id, "rMC", 12)
    db.stop_mogi(partial_id)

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
    # 24p points: 2nd = 12, 6th = 8, ten 5ths = 9 each
    assert stats[0].total_points == 12 + 8 + 10 * 9


def test_mogi_stats_are_ordered_oldest_first(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    mogi_ids = []
    for _ in range(3):
        mogi_id, _ = db.create_mogi_or_get_active(3, 61, 12)
        for _ in range(MAX_MOGI_RACES):
            db.add_race_entry(mogi_id, "FO", 1)
        db.stop_mogi(mogi_id)
        mogi_ids.append(mogi_id)

    stats = db.get_mogi_stats_for_user(3, 61, 12)

    assert [item.mogi_id for item in stats] == mogi_ids


def test_track_history_returns_counted_races_on_one_track_in_order(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    first_id, _ = db.create_mogi_or_get_active(4, 62, 12)
    db.add_race_entry(first_id, "rMC1", 7)
    db.add_race_entry(first_id, "FO", 1)
    db.add_race_entry(first_id, "rMC1", 5)
    for _ in range(MAX_MOGI_RACES - 3):
        db.add_race_entry(first_id, "BC", 6)
    db.stop_mogi(first_id)

    second_id, _ = db.create_mogi_or_get_active(4, 62, 12)
    db.add_race_entry(second_id, "rMC1", 2)
    for _ in range(MAX_MOGI_RACES - 1):
        db.add_race_entry(second_id, "BC", 6)
    db.stop_mogi(second_id)

    cancelled_id, _ = db.create_mogi_or_get_active(4, 62, 12)
    db.add_race_entry(cancelled_id, "rMC1", 12)
    db.stop_mogi(cancelled_id)
    # Stopped before PARTIAL existed.
    with db.connect() as conn:
        conn.execute("UPDATE mogis SET status = 'CANCELLED' WHERE id = ?", (cancelled_id,))

    partial_id, _ = db.create_mogi_or_get_active(4, 62, 12)
    db.add_race_entry(partial_id, "rMC1", 4)
    db.stop_mogi(partial_id)

    other_mode_id, _ = db.create_mogi_or_get_active(4, 62, 24)
    for _ in range(MAX_MOGI_RACES):
        db.add_race_entry(other_mode_id, "rMC1", 20)
    db.stop_mogi(other_mode_id)

    history = db.get_track_history_for_user(4, 62, 12, "rMC1")

    assert [(point.mogi_id, point.race_number, point.placement) for point in history] == [
        (first_id, 1, 7),
        (first_id, 3, 5),
        (second_id, 1, 2),
        (partial_id, 1, 4),
    ]
    assert history[0].played_at


def test_resolve_track_requires_the_r_prefix(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    assert db.resolve_track("KTB") is None
    assert db.resolve_track("rKTB") is not None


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


def test_resolve_track_accepts_new_retro_tracks_by_abbr_and_full_name(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    expected = [
        ("rVL1", "Vanilla Lake 1"),
        ("rGV1", "Ghost Valley 1"),
        ("rGV2", "Ghost Valley 2"),
        ("rGV3", "Ghost Valley 3"),
        ("rCI1", "Choco Island 1"),
        ("rCI2", "Choco Island 2"),
        ("rMC1", "Mario Circuit 1"),
        ("rMC2", "Mario Circuit 2"),
        ("rMC3", "Mario Circuit 3"),
        ("rKB1", "Koopa Beach 1"),
        ("MBC2", "Mario Bros Circuit 2"),
        ("rDH2", "Desert Hills 2"),
        ("rSGB2", "Shy Guy Bazaar 2"),
        ("rWS2", "Wario Stadium 2"),
        ("rAF2", "Airship Fortress 2"),
        ("rDKP2", "DK Pass 2"),
        ("rKTB2", "Koopa Troopa Beach 2"),
        ("SSS2", "Salty Salty Speedway 2"),
    ]

    for abbr, full_name in expected:
        by_abbr = db.resolve_track(abbr)
        by_name = db.resolve_track(full_name)

        assert by_abbr == (abbr, full_name)
        assert by_name == (abbr, full_name)


def test_reopen_stopped_mogi_only_reopens_the_users_stopped_mogi(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(1, 700, 12)
    db.add_race_entry(mogi_id, "FO", 1)
    db.stop_mogi(mogi_id)

    assert not db.reopen_stopped_mogi(800, mogi_id)
    assert db.reopen_stopped_mogi(700, mogi_id)
    active = db.get_active_mogi(1, 700)
    assert active is not None and active.mogi_id == mogi_id
    # Already active again, so a second Undo does nothing.
    assert not db.reopen_stopped_mogi(700, mogi_id)


def test_reset_user_data_deletes_only_that_users_mogis_and_races(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    target_id, _ = db.create_mogi_or_get_active(1, 700, 12)
    db.add_race_entry(target_id, "rMC", 1)
    db.add_race_entry(target_id, "BC", 2)
    db.stop_mogi(target_id)

    other_active_id, _ = db.create_mogi_or_get_active(1, 700, 24)
    db.add_race_entry(other_active_id, "FO", 3)

    other_user_id, _ = db.create_mogi_or_get_active(1, 800, 12)
    db.add_race_entry(other_user_id, "PS", 1)

    teams = [{"tag": "A", "points": 40, "own": True}]
    for user_id, mogi_id in ((700, target_id), (700, other_active_id), (800, other_user_id)):
        assert db.set_team_scores(user_id, mogi_id, 1, teams)

    assert db.count_user_data(700) == (2, 3)

    result = db.reset_user_data(700)

    assert db.count_user_data(700) == (0, 0)
    assert result.mogis_deleted == 2
    assert result.races_deleted == 3
    assert db.get_active_mogi(1, 700) is None
    assert db.get_mogi_for_user(1, 700, target_id) is None
    assert db.get_team_scores(target_id) is None and db.get_team_scores(other_active_id) is None
    assert db.get_team_scores(other_user_id) == (1, teams)

    remaining = db.get_mogi_for_user(1, 800, other_user_id)
    assert remaining is not None
    remaining_entries = db.list_entries(other_user_id)
    assert len(remaining_entries) == 1
    assert remaining_entries[0].track_abbr == "PS"


def completed_mogi_at(db: Database, user_id: int, created_at: str, track: str = "FO") -> int:
    mogi_id, _ = db.create_mogi_or_get_active(1, user_id, 12)
    for _ in range(MAX_MOGI_RACES):
        db.add_race_entry(mogi_id, track, 1)
    with db.connect() as conn:
        conn.execute("UPDATE mogis SET created_at = ? WHERE id = ?", (created_at, mogi_id))
    db.stop_mogi(mogi_id)
    return mogi_id


def test_track_stats_months_follow_the_users_timezone(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    london = ZoneInfo("Europe/London")
    # 23:30 UTC on 30 September is 00:30 on 1 October in London (BST, UTC+1).
    completed_mogi_at(db, 55, "2026-09-30T23:30:00.250000+00:00", track="FO")
    # Exactly midnight London time on 1 September (23:00 UTC on 31 August) starts September.
    completed_mogi_at(db, 55, "2026-08-31T23:00:00+00:00", track="BC")

    assert db.get_track_stats_months_for_user(1, 55, 12) == ["2026-08", "2026-09"]
    assert db.get_track_stats_months_for_user(1, 55, 12, tz=london) == ["2026-09", "2026-10"]

    october = db.get_track_stats_for_user(1, 55, 12, month="2026-10", tz=london)
    assert [item.track_abbr for item in october] == ["FO"]
    september = db.get_track_stats_for_user(1, 55, 12, month="2026-09", tz=london)
    assert [item.track_abbr for item in september] == ["BC"]
    assert db.get_track_stats_for_user(1, 55, 12, month="2026-10") == []


def test_track_stats_december_runs_into_the_new_year(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    completed_mogi_at(db, 55, "2026-12-31T23:59:59+00:00")

    assert db.get_track_stats_months_for_user(1, 55, 12) == ["2026-12"]
    assert len(db.get_track_stats_for_user(1, 55, 12, month="2026-12")) == 1
    assert db.get_track_stats_for_user(1, 55, 12, month="2027-01") == []


def test_user_timezone_defaults_to_none_and_can_change(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    assert db.get_user_timezone(55) is None

    db.set_user_timezone(55, "Europe/London")
    db.set_user_timezone(55, "Asia/Tokyo")
    assert db.get_user_timezone(55) == "Asia/Tokyo"
    assert db.get_user_timezone(56) is None


def test_status_counts_completed_mogis_and_every_user(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    assert db.get_status_counts() == (0, 0)

    for user_id in (1, 2):
        mogi_id, _ = db.create_mogi_or_get_active(0, user_id, 12)
        for _ in range(MAX_MOGI_RACES):
            db.add_race_entry(mogi_id, "FO", 1)
        db.stop_mogi(mogi_id)
    # Cancelled and active mogis don't count, but their users do.
    cancelled, _ = db.create_mogi_or_get_active(0, 1, 12)
    db.stop_mogi(cancelled)
    db.create_mogi_or_get_active(0, 3, 24)

    assert db.get_status_counts() == (2, 3)


def test_initialize_drops_obsolete_indexes_and_rescopes_active_index(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    # Recreate the indexes an older database would still have.
    with db.connect() as conn:
        conn.execute("DROP INDEX idx_one_active_mogi_per_user")
        conn.execute(
            "CREATE UNIQUE INDEX idx_one_active_mogi_per_user ON mogis(guild_id, user_id) "
            "WHERE status = 'ACTIVE'"
        )
        conn.execute("CREATE INDEX idx_mogis_user_status ON mogis(guild_id, user_id, status)")
        conn.execute("CREATE INDEX idx_race_entries_mogi ON race_entries(mogi_id, race_number)")

    db.initialize()

    with db.connect() as conn:
        indexes = {row["name"] for row in conn.execute("PRAGMA index_list(mogis)")}
        indexes |= {row["name"] for row in conn.execute("PRAGMA index_list(race_entries)")}
        active_columns = [
            row["name"] for row in conn.execute("PRAGMA index_info(idx_one_active_mogi_per_user)")
        ]
    assert "idx_mogis_user_status" not in indexes
    assert "idx_race_entries_mogi" not in indexes
    assert active_columns == ["user_id"]

    # Still one active mogi per user, across guilds.
    first_id, _ = db.create_mogi_or_get_active(1, 5, 12)
    second_id, created = db.create_mogi_or_get_active(2, 5, 12)
    assert (second_id, created) == (first_id, False)


def test_mogi_summaries_leave_out_cancelled_and_deleted_mogis_newest_first(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    completed, _ = db.create_mogi_or_get_active(0, 1, 12)
    for placement in [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]:
        db.add_race_entry(completed, "FO", placement)
    db.stop_mogi(completed)
    partial, _ = db.create_mogi_or_get_active(0, 1, 24)
    db.add_race_entry(partial, "FO", 20)
    db.stop_mogi(partial)
    cancelled, _ = db.create_mogi_or_get_active(0, 1, 24)
    db.stop_mogi(cancelled)
    deleted, _ = db.create_mogi_or_get_active(0, 1, 12)
    db.stop_mogi(deleted)
    db.soft_delete_mogi_for_user(0, 1, deleted)
    active, _ = db.create_mogi_or_get_active(0, 1, 12)
    other_user, _ = db.create_mogi_or_get_active(0, 2, 12)

    summaries = db.list_mogi_summaries_for_user(1)

    assert [item.mogi_id for item in summaries] == [active, partial, completed]
    assert [item.status for item in summaries] == ["ACTIVE", "PARTIAL", "COMPLETED"]
    assert summaries[0].races == 0 and summaries[0].average_placement is None
    assert summaries[2].placements == tuple(range(1, 13))
    assert summaries[2].total_points == 82
    assert summaries[2].average_placement == 6.5
    assert other_user not in [item.mogi_id for item in summaries]


def test_command_usage_is_recorded_and_old_rows_pruned_on_startup(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    db.record_command_use("profile", 700)
    db.record_command_use("race", 700, ok=False)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO command_usage (command, user_id, used_at) VALUES ('help', '700', ?)",
            ("2020-01-01T00:00:00+00:00",),
        )

    db.initialize()

    with db.connect() as conn:
        rows = [tuple(row) for row in conn.execute("SELECT command, user_id, ok FROM command_usage ORDER BY id")]
    assert rows == [("profile", "700", 1), ("race", "700", 0)]

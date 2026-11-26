from __future__ import annotations

from pathlib import Path

from bot import DM_GUILD_ID, NEW_COURSES_NOTICE, new_courses_notice
from mogi_tracker.database import Database

USER = 42


def make_db(tmp_path: Path) -> Database:
    db = Database(str(tmp_path / "notice.db"))
    db.initialize()
    return db


def start_and_cancel(db: Database) -> int:
    mogi_id, created = db.create_mogi_or_get_active(DM_GUILD_ID, USER, 12)
    assert created
    db.stop_mogi(mogi_id)
    return mogi_id


def test_notice_shows_on_first_mogi_only(tmp_path: Path) -> None:
    db = make_db(tmp_path)

    start_and_cancel(db)
    assert new_courses_notice(db, USER) == NEW_COURSES_NOTICE

    start_and_cancel(db)
    assert new_courses_notice(db, USER) is None


def test_mogis_before_the_cutoff_do_not_count(tmp_path: Path) -> None:
    db = make_db(tmp_path)
    old_id = start_and_cancel(db)
    with db.connect() as conn:
        conn.execute(
            "UPDATE mogis SET created_at = '2026-11-26T15:59:59+00:00' WHERE id = ?",
            (old_id,),
        )

    start_and_cancel(db)
    assert new_courses_notice(db, USER) == NEW_COURSES_NOTICE


def test_notice_is_per_user(tmp_path: Path) -> None:
    db = make_db(tmp_path)
    start_and_cancel(db)
    start_and_cancel(db)

    db.create_mogi_or_get_active(DM_GUILD_ID, USER + 1, 24)
    assert new_courses_notice(db, USER + 1) == NEW_COURSES_NOTICE

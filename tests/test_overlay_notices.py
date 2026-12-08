from __future__ import annotations

from pathlib import Path

from bot import (
    DM_GUILD_ID,
    OVERLAY_CUSTOMISE_NOTICE,
    OVERLAY_MOVED_NOTICE,
    MogiTrackerBot,
    overlay_customise_notice,
)
from mogi_tracker.config import OverlaySettings
from mogi_tracker.database import Database

USER = 42
BEFORE = "2026-12-08T12:46:34.000000+00:00"
AFTER = "2026-12-08T12:46:36.000000+00:00"


def make_db(tmp_path: Path, linked_at: str | None = BEFORE) -> Database:
    db = Database(str(tmp_path / "notice.db"))
    db.initialize()
    if linked_at is not None:
        db.get_overlay_token(USER)
        with db.connect() as conn:
            conn.execute("UPDATE overlay_tokens SET created_at = ?", (linked_at,))
    return db


def start_mogi(db: Database, created_at: str) -> None:
    mogi_id, created = db.create_mogi_or_get_active(DM_GUILD_ID, USER, 12)
    assert created
    with db.connect() as conn:
        conn.execute("UPDATE mogis SET created_at = ? WHERE id = ?", (created_at, mogi_id))
    db.stop_mogi(mogi_id)


def make_bot(db: Database) -> MogiTrackerBot:
    return MogiTrackerBot(db, None, OverlaySettings("0.0.0.0", 8080, "https://overlay.example.com", "overlay_icons"))


def test_customise_notice_shows_once_after_the_cutoff(tmp_path: Path) -> None:
    db = make_db(tmp_path)

    start_mogi(db, "2026-12-08T10:00:00+00:00")
    assert overlay_customise_notice(db, USER) is None
    start_mogi(db, "2026-12-09T10:00:00+00:00")
    assert overlay_customise_notice(db, USER) == OVERLAY_CUSTOMISE_NOTICE
    start_mogi(db, "2026-12-09T11:00:00+00:00")
    assert overlay_customise_notice(db, USER) is None


def test_customise_notice_is_only_for_users_with_an_old_overlay_link(tmp_path: Path) -> None:
    for name, linked_at in (("none", None), ("new", AFTER)):
        folder = tmp_path / name
        folder.mkdir()
        db = make_db(folder, linked_at)
        start_mogi(db, "2026-12-09T10:00:00+00:00")
        assert overlay_customise_notice(db, USER) is None


def test_overlay_reply_tells_users_with_an_old_link_that_it_moved(tmp_path: Path) -> None:
    db = make_db(tmp_path)
    bot = make_bot(db)

    message = bot.overlay_link_message(USER, reset=False)
    assert OVERLAY_MOVED_NOTICE in message
    assert len(message) <= 2000

    # A reset kills the old link, so "still works" would be wrong from then on.
    assert OVERLAY_MOVED_NOTICE not in bot.overlay_link_message(USER, reset=True)
    assert OVERLAY_MOVED_NOTICE not in bot.overlay_link_message(USER, reset=False)


def test_overlay_reply_has_no_moved_notice_for_new_users(tmp_path: Path) -> None:
    db = make_db(tmp_path, linked_at=None)

    assert OVERLAY_MOVED_NOTICE not in make_bot(db).overlay_link_message(USER, reset=False)

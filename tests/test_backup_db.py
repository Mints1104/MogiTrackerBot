from __future__ import annotations

import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from backup_db import backup_database, prune_backups  # noqa: E402
from mogi_tracker.database import Database  # noqa: E402


def build_db(tmp_path: Path) -> Path:
    path = tmp_path / "mogi.db"
    db = Database(str(path))
    db.initialize()
    db.create_mogi_or_get_active(0, 7, 12)
    return path


def test_backup_copies_the_live_database(tmp_path: Path) -> None:
    db_path = build_db(tmp_path)
    # Hold a connection open mid-transaction, as the running bot might.
    live = sqlite3.connect(db_path)
    live.execute("BEGIN IMMEDIATE")
    live.execute("UPDATE mogis SET gamemode = 24")
    try:
        target = backup_database(db_path, tmp_path / "backups", date(2026, 10, 29))
    finally:
        live.rollback()
        live.close()

    assert target == tmp_path / "backups" / "mogi-2026-10-29.db"
    copy = sqlite3.connect(target)
    try:
        # The uncommitted change isn't in the snapshot.
        assert copy.execute("SELECT user_id, gamemode FROM mogis").fetchall() == [("7", 12)]
    finally:
        copy.close()


def test_backup_refuses_a_missing_database(tmp_path: Path) -> None:
    with pytest.raises(sqlite3.OperationalError):
        backup_database(tmp_path / "missing.db", tmp_path / "backups", date(2026, 10, 29))
    assert not (tmp_path / "missing.db").exists()


def test_prune_keeps_the_newest_backups(tmp_path: Path) -> None:
    db_path = tmp_path / "mogi.db"
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    for day in ("2026-10-01", "2026-10-02", "2026-10-03", "2026-10-04"):
        (backup_dir / f"mogi-{day}.db").write_bytes(b"")
    unrelated = backup_dir / "notes.txt"
    unrelated.write_text("keep me")

    removed = prune_backups(db_path, backup_dir, keep=2)

    assert [path.name for path in removed] == ["mogi-2026-10-01.db", "mogi-2026-10-02.db"]
    assert sorted(path.name for path in backup_dir.iterdir()) == [
        "mogi-2026-10-03.db",
        "mogi-2026-10-04.db",
        "notes.txt",
    ]

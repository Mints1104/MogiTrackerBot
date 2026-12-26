"""Back up the bot's SQLite database safely while the bot is running.

A plain `cp` of a live SQLite file can catch it halfway through a write and save a corrupt copy;
SQLite's backup API takes a consistent snapshot instead. Run from the project root:

    python scripts/backup_db.py [backup_dir] [--db PATH] [--keep N]

Writes <backup_dir>/<db name>-YYYY-MM-DD.db (default backup_dir: ~/backups; default --db:
DATABASE_PATH or data/mogi.db), checks the copy's integrity, then deletes all but the newest
--keep backups (default 14). Re-running on the same day replaces that day's backup.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from datetime import date
from pathlib import Path


def backup_database(db_path: Path, backup_dir: Path, today: date) -> Path:
    """Save a copy named after today's date, replacing any from earlier today. Returns its path."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"{db_path.stem}-{today.isoformat()}.db"
    # Open read-only so a mistyped path fails instead of creating an empty database.
    source = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        destination = sqlite3.connect(target)
        try:
            source.backup(destination)
            result = destination.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            destination.close()
    finally:
        source.close()
    if result != "ok":
        raise RuntimeError(f"Backup {target} failed its integrity check: {result}")
    return target


def prune_backups(db_path: Path, backup_dir: Path, keep: int) -> list[Path]:
    """Delete all but the newest `keep` backups. Returns the deleted ones."""
    # ISO dates in the names sort oldest first.
    backups = sorted(backup_dir.glob(f"{db_path.stem}-????-??-??.db"))
    stale = backups[:-keep] if keep > 0 else backups
    for path in stale:
        path.unlink()
    return stale


def main() -> int:
    """Make today's backup, then delete the oldest ones."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("backup_dir", nargs="?", default=str(Path.home() / "backups"))
    parser.add_argument("--db", default=os.getenv("DATABASE_PATH", "data/mogi.db"))
    parser.add_argument("--keep", type=int, default=14, help="how many daily backups to keep")
    args = parser.parse_args()

    if args.keep < 1:
        parser.error("--keep must be at least 1")
    db_path = Path(args.db)
    if not db_path.is_file():
        print(f"Database not found: {db_path}", file=sys.stderr)
        return 1

    backup_dir = Path(args.backup_dir)
    target = backup_database(db_path, backup_dir, date.today())
    print(f"saved {target}")
    for path in prune_backups(db_path, backup_dir, args.keep):
        print(f"removed {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

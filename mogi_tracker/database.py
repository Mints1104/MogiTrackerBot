from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone, tzinfo
from pathlib import Path
import logging
import re
import secrets

from mogi_tracker.points import total_points
from mogi_tracker.routes import ROUTES, route_abbr

MAX_MOGI_RACES = 12
TRACK_KIND = "track"
ROUTE_KIND = "route"
LEGACY_TRACK_ABBR_MIGRATIONS = [
    ("rWsh", "rWSh"),
    ("KTB", "rKTB"),
]


TRACK_SEED = [
    ("FO", "Faraway Oasis"),
    ("rMC", "Mario Circuit"),
    ("CC", "Crown City"),
    ("rWSh", "Wario Shipyard"),
    ("rDKP", "DK Pass"),
    ("RR", "Rainbow Road"),
    ("BC", "Bowser's Castle"),
    ("WS", "Whistlestop Summit"),
    ("DKS", "DK Spaceport"),
    ("rDH", "Desert Hills"),
    ("rSGB", "Shy Guy Bazaar"),
    ("rWS", "Wario Stadium"),
    ("rAF", "Airship Fortress"),
    ("SP", "Starview Peak"),
    ("rSHS", "Sky-High Sundae"),
    ("rKTB", "Koopa Troopa Beach"),
    ("PS", "Peach Stadium"),
    ("rPB", "Peach Beach"),
    ("rDDJ", "Dino Dino Jungle"),
    ("SSS", "Salty Salty Speedway"),
    ("GBR", "Great ? Block Ruins"),
    ("CCF", "Cheep Cheep Falls"),
    ("DD", "Dandelion Depths"),
    ("BCi", "Boo Cinema"),
    ("DBB", "Dry Bones Burnout"),
    ("rMMM", "Moo Moo Meadows"),
    ("rCM", "Choco Mountain"),
    ("rTF", "Toad's Factory"),
    ("AH", "Acorn Heights"),
    ("MBC", "Mario Bros Circuit"),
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
]

TRACK_ALIASES: dict[str, str] = {
    "KTB": "rKTB",
}


@dataclass(frozen=True)
class ActiveMogi:
    mogi_id: int
    gamemode: int


@dataclass(frozen=True)
class RaceEntry:
    race_number: int
    track_abbr: str
    track_name: str
    placement: int


@dataclass(frozen=True)
class MogiRecord:
    mogi_id: int
    gamemode: int
    status: str
    created_at: str
    stopped_at: str | None
    deleted_at: str | None


@dataclass(frozen=True)
class RaceEditResult:
    race_number: int
    track_abbr: str
    track_name: str
    placement: int


@dataclass(frozen=True)
class StopMogiResult:
    mogi_id: int
    gamemode: int
    race_count: int
    status: str


@dataclass(frozen=True)
class AddRaceResult:
    entry: RaceEntry | None
    reason: str


@dataclass(frozen=True)
class TrackStatsRow:
    track_abbr: str
    track_name: str
    races: int
    average_placement: float
    best_placement: int
    worst_placement: int


@dataclass(frozen=True)
class TrackHistoryPoint:
    mogi_id: int
    race_number: int
    placement: int
    played_at: str


@dataclass(frozen=True)
class ResetUserDataResult:
    mogis_deleted: int
    races_deleted: int


@dataclass(frozen=True)
class MogiStatsRow:
    mogi_id: int
    races: int
    average_placement: float
    best_placement: int
    worst_placement: int
    created_at: str
    stopped_at: str | None
    total_points: int = 0


class Database:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tracks (
                    abbr TEXT PRIMARY KEY,
                    full_name TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'track'
                );

                CREATE TABLE IF NOT EXISTS track_aliases (
                    alias TEXT PRIMARY KEY,
                    abbr TEXT NOT NULL,
                    FOREIGN KEY (abbr) REFERENCES tracks(abbr)
                );

                CREATE TABLE IF NOT EXISTS mogis (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    gamemode INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    stopped_at TEXT,
                    deleted_at TEXT
                );

                CREATE TABLE IF NOT EXISTS race_entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    mogi_id INTEGER NOT NULL,
                    race_number INTEGER NOT NULL,
                    track_abbr TEXT NOT NULL,
                    placement INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (mogi_id) REFERENCES mogis(id),
                    FOREIGN KEY (track_abbr) REFERENCES tracks(abbr)
                );

                CREATE INDEX IF NOT EXISTS idx_mogis_user_status
                    ON mogis(guild_id, user_id, status);

                CREATE INDEX IF NOT EXISTS idx_mogis_user_status_global
                    ON mogis(user_id, status);

                CREATE INDEX IF NOT EXISTS idx_race_entries_mogi
                    ON race_entries(mogi_id, race_number);

                CREATE UNIQUE INDEX IF NOT EXISTS idx_race_entries_mogi_race_unique
                    ON race_entries(mogi_id, race_number);

                CREATE TABLE IF NOT EXISTS overlay_tokens (
                    user_id TEXT PRIMARY KEY,
                    token TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_settings (
                    user_id TEXT PRIMARY KEY,
                    timezone TEXT
                );
                """
            )
            self._migrate_legacy_statuses(conn)
            self._migrate_global_user_scope(conn)
            self._migrate_track_kind(conn)
            self._seed_tracks(conn)

    def _migrate_track_kind(self, conn: sqlite3.Connection) -> None:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(tracks)")}
        if "kind" not in columns:
            conn.execute("ALTER TABLE tracks ADD COLUMN kind TEXT NOT NULL DEFAULT 'track'")

    def _migrate_global_user_scope(self, conn: sqlite3.Connection) -> None:
        # Keep only the newest ACTIVE mogi per user when moving from guild-scoped to global scope.
        conn.execute(
            """
            UPDATE mogis
            SET status = 'CANCELLED',
                stopped_at = COALESCE(stopped_at, ?)
            WHERE status = 'ACTIVE'
              AND id NOT IN (
                  SELECT MAX(id)
                  FROM mogis
                  WHERE status = 'ACTIVE'
                  GROUP BY user_id
              )
            """,
            (_utc_now(),),
        )

        conn.execute("DROP INDEX IF EXISTS idx_one_active_mogi_per_user")
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_mogi_per_user
                ON mogis(user_id)
                WHERE status = 'ACTIVE'
            """
        )

    def _migrate_legacy_statuses(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            UPDATE mogis
            SET status = CASE
                WHEN (
                    SELECT COUNT(*)
                    FROM race_entries
                    WHERE race_entries.mogi_id = mogis.id
                ) >= ? THEN 'COMPLETED'
                ELSE 'CANCELLED'
            END
            WHERE status = 'STOPPED'
            """,
            (MAX_MOGI_RACES,),
        )

    def _seed_tracks(self, conn: sqlite3.Connection) -> None:
        self._warn_on_problematic_seeds()

        track_names = dict(TRACK_SEED)
        route_rows = [
            (
                route_abbr(origin, destination),
                f"{track_names[origin]} → {track_names[destination]}",
                ROUTE_KIND,
            )
            for origin, destination in ROUTES
        ]
        conn.executemany(
            """
            INSERT INTO tracks (abbr, full_name, kind)
            VALUES (?, ?, ?)
            ON CONFLICT(abbr) DO UPDATE SET full_name = excluded.full_name, kind = excluded.kind
            """,
            [(abbr, name, TRACK_KIND) for abbr, name in TRACK_SEED] + route_rows,
        )

        for old_abbr, new_abbr in LEGACY_TRACK_ABBR_MIGRATIONS:
            self._migrate_track_abbreviation(conn, old_abbr, new_abbr)

        generated_aliases = self._build_generated_aliases()
        merged_aliases = dict(generated_aliases)
        merged_aliases.update(TRACK_ALIASES)

        conn.execute("DELETE FROM track_aliases")

        conn.executemany(
            "INSERT INTO track_aliases (alias, abbr) VALUES (?, ?)",
            [(alias, abbr) for alias, abbr in merged_aliases.items()],
        )

    def _migrate_track_abbreviation(
        self,
        conn: sqlite3.Connection,
        old_abbr: str,
        new_abbr: str,
    ) -> None:
        if old_abbr == new_abbr:
            return

        old_track = conn.execute(
            "SELECT full_name FROM tracks WHERE abbr = ?",
            (old_abbr,),
        ).fetchone()
        if old_track is None:
            return

        conn.execute(
            """
            INSERT INTO tracks (abbr, full_name)
            VALUES (?, ?)
            ON CONFLICT(abbr) DO NOTHING
            """,
            (new_abbr, old_track["full_name"]),
        )

        conn.execute(
            "UPDATE race_entries SET track_abbr = ? WHERE track_abbr = ?",
            (new_abbr, old_abbr),
        )
        conn.execute(
            "UPDATE track_aliases SET abbr = ? WHERE abbr = ?",
            (new_abbr, old_abbr),
        )
        conn.execute("DELETE FROM tracks WHERE abbr = ?", (old_abbr,))

    def _build_generated_aliases(self) -> dict[str, str]:
        aliases: dict[str, str] = {}
        for abbr, full_name in TRACK_SEED:
            canonical_abbr = _normalize_key(abbr)
            if canonical_abbr:
                aliases.setdefault(canonical_abbr, abbr)

            canonical_name = _normalize_key(full_name)
            if canonical_name:
                aliases.setdefault(canonical_name, abbr)
        return aliases

    def _warn_on_problematic_seeds(self) -> None:
        seen_abbr: set[str] = set()
        duplicate_abbr: set[str] = set()

        for abbr, _ in TRACK_SEED:
            key = _normalize_key(abbr)
            if key in seen_abbr:
                duplicate_abbr.add(key)
                continue
            seen_abbr.add(key)

        if duplicate_abbr:
            logging.warning(
                "Duplicate normalized track abbreviations detected in TRACK_SEED: %s",
                ", ".join(sorted(duplicate_abbr)),
            )

    def get_active_mogi(self, guild_id: int, user_id: int) -> ActiveMogi | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT id, gamemode
                FROM mogis
                                WHERE user_id = ?
                  AND status = 'ACTIVE'
                ORDER BY id DESC
                LIMIT 1
                """,
                                (str(user_id),),
            ).fetchone()
        if row is None:
            return None
        return ActiveMogi(mogi_id=row["id"], gamemode=row["gamemode"])

    def get_overlay_mogi(self, user_id: int) -> MogiRecord | None:
        """The mogi the stream overlay shows: the active one, else the latest completed one."""
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT id, gamemode, status, created_at, stopped_at, deleted_at
                FROM mogis
                WHERE user_id = ?
                  AND status IN ('ACTIVE', 'COMPLETED')
                ORDER BY (status = 'ACTIVE') DESC, id DESC
                LIMIT 1
                """,
                (str(user_id),),
            ).fetchone()
        if row is None:
            return None
        return MogiRecord(
            mogi_id=row["id"],
            gamemode=row["gamemode"],
            status=row["status"],
            created_at=row["created_at"],
            stopped_at=row["stopped_at"],
            deleted_at=row["deleted_at"],
        )

    def get_overlay_token(self, user_id: int, rotate: bool = False) -> str:
        """Return the user's secret overlay token, creating (or replacing, if rotate) it."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT token FROM overlay_tokens WHERE user_id = ?",
                (str(user_id),),
            ).fetchone()
            if row is not None and not rotate:
                return str(row["token"])

            token = secrets.token_urlsafe(18)
            conn.execute(
                """
                INSERT INTO overlay_tokens (user_id, token, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET token = excluded.token, created_at = excluded.created_at
                """,
                (str(user_id), token, _utc_now()),
            )
            return token

    def get_overlay_user(self, token: str) -> int | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT user_id FROM overlay_tokens WHERE token = ?",
                (token,),
            ).fetchone()
        return None if row is None else int(row["user_id"])

    def get_user_timezone(self, user_id: int) -> str | None:
        """The IANA timezone name the user picked with /timezone, or None for UTC."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT timezone FROM user_settings WHERE user_id = ?",
                (str(user_id),),
            ).fetchone()
        return None if row is None else row["timezone"]

    def set_user_timezone(self, user_id: int, timezone_name: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO user_settings (user_id, timezone)
                VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET timezone = excluded.timezone
                """,
                (str(user_id), timezone_name),
            )

    def create_mogi(self, guild_id: int, user_id: int, gamemode: int) -> int:
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO mogis (guild_id, user_id, gamemode, status, created_at)
                VALUES (?, ?, ?, 'ACTIVE', ?)
                """,
                (str(guild_id), str(user_id), gamemode, _utc_now()),
            )
            return int(cursor.lastrowid)

    def create_mogi_or_get_active(
        self,
        guild_id: int,
        user_id: int,
        gamemode: int,
    ) -> tuple[int, bool]:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            active = conn.execute(
                """
                SELECT id
                FROM mogis
                                WHERE user_id = ?
                  AND status = 'ACTIVE'
                ORDER BY id DESC
                LIMIT 1
                """,
                                (str(user_id),),
            ).fetchone()

            if active is not None:
                return int(active["id"]), False

            cursor = conn.execute(
                """
                INSERT INTO mogis (guild_id, user_id, gamemode, status, created_at)
                VALUES (?, ?, ?, 'ACTIVE', ?)
                """,
                (str(guild_id), str(user_id), gamemode, _utc_now()),
            )
            return int(cursor.lastrowid), True

    def stop_mogi(self, mogi_id: int) -> StopMogiResult | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT gamemode
                FROM mogis
                WHERE id = ? AND status = 'ACTIVE'
                LIMIT 1
                """,
                (mogi_id,),
            ).fetchone()
            if row is None:
                return None

            race_count = conn.execute(
                "SELECT COUNT(*) AS total FROM race_entries WHERE mogi_id = ?",
                (mogi_id,),
            ).fetchone()["total"]
            gamemode = int(row["gamemode"])
            next_status = "COMPLETED" if int(race_count) >= MAX_MOGI_RACES else "CANCELLED"

            conn.execute(
                """
                UPDATE mogis
                SET status = ?, stopped_at = ?
                WHERE id = ? AND status = 'ACTIVE'
                """,
                (next_status, _utc_now(), mogi_id),
            )

        return StopMogiResult(
            mogi_id=mogi_id,
            gamemode=gamemode,
            race_count=int(race_count),
            status=next_status,
        )

    def resolve_track(self, raw_abbr: str) -> tuple[str, str] | None:
        token = raw_abbr.strip()
        alias_key = _normalize_key(raw_abbr)

        with self.connect() as conn:
            row = conn.execute(
                "SELECT abbr, full_name FROM tracks WHERE UPPER(abbr) = UPPER(?)", (token,)
            ).fetchone()
            if row is None:
                alias_row = conn.execute(
                    "SELECT abbr FROM track_aliases WHERE alias = ?", (alias_key,)
                ).fetchone()
                if alias_row is None:
                    return None
                row = conn.execute(
                    "SELECT abbr, full_name FROM tracks WHERE abbr = ?",
                    (alias_row["abbr"],),
                ).fetchone()
                if row is None:
                    return None
        return row["abbr"], row["full_name"]

    def add_race_entry(
        self,
        mogi_id: int,
        track_abbr: str,
        placement: int,
    ) -> AddRaceResult:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            mogi_row = conn.execute(
                """
                SELECT status
                FROM mogis
                WHERE id = ?
                LIMIT 1
                """,
                (mogi_id,),
            ).fetchone()
            if mogi_row is None:
                return AddRaceResult(entry=None, reason="missing")
            if mogi_row["status"] != "ACTIVE":
                return AddRaceResult(entry=None, reason="closed")

            race_max = conn.execute(
                "SELECT COALESCE(MAX(race_number), 0) AS max_race FROM race_entries WHERE mogi_id = ?",
                (mogi_id,),
            ).fetchone()["max_race"]
            if int(race_max) >= MAX_MOGI_RACES:
                return AddRaceResult(entry=None, reason="limit")

            race_number = int(race_max) + 1
            conn.execute(
                """
                INSERT INTO race_entries (mogi_id, race_number, track_abbr, placement, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (mogi_id, race_number, track_abbr, placement, _utc_now()),
            )
            row = conn.execute(
                "SELECT full_name FROM tracks WHERE abbr = ?", (track_abbr,)
            ).fetchone()

        return AddRaceResult(
            entry=RaceEntry(
                race_number=race_number,
                track_abbr=track_abbr,
                track_name=row["full_name"],
                placement=placement,
            ),
            reason="ok",
        )

    def list_entries(self, mogi_id: int) -> list[RaceEntry]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT race_number, track_abbr, placement, tracks.full_name AS track_name
                FROM race_entries
                JOIN tracks ON tracks.abbr = race_entries.track_abbr
                WHERE mogi_id = ?
                ORDER BY race_number ASC
                """,
                (mogi_id,),
            ).fetchall()

        return [
            RaceEntry(
                race_number=row["race_number"],
                track_abbr=row["track_abbr"],
                track_name=row["track_name"],
                placement=row["placement"],
            )
            for row in rows
        ]

    def get_mogi_for_user(
        self,
        guild_id: int,
        user_id: int,
        mogi_id: int,
    ) -> MogiRecord | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT id, gamemode, status, created_at, stopped_at, deleted_at
                FROM mogis
                WHERE id = ?
                  AND user_id = ?
                LIMIT 1
                """,
                                (mogi_id, str(user_id)),
            ).fetchone()

        if row is None:
            return None

        return MogiRecord(
            mogi_id=row["id"],
            gamemode=row["gamemode"],
            status=row["status"],
            created_at=row["created_at"],
            stopped_at=row["stopped_at"],
            deleted_at=row["deleted_at"],
        )

    def soft_delete_mogi_for_user(self, guild_id: int, user_id: int, mogi_id: int) -> bool:
        with self.connect() as conn:
            result = conn.execute(
                """
                UPDATE mogis
                SET status = 'DELETED', deleted_at = ?
                WHERE id = ?
                  AND user_id = ?
                  AND status != 'DELETED'
                """,
                                (_utc_now(), mogi_id, str(user_id)),
            )
            return result.rowcount > 0

    def reset_user_data(self, user_id: int) -> ResetUserDataResult:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            races_deleted = conn.execute(
                """
                DELETE FROM race_entries
                WHERE mogi_id IN (SELECT id FROM mogis WHERE user_id = ?)
                """,
                (str(user_id),),
            ).rowcount
            mogis_deleted = conn.execute(
                "DELETE FROM mogis WHERE user_id = ?",
                (str(user_id),),
            ).rowcount

        return ResetUserDataResult(
            mogis_deleted=int(mogis_deleted),
            races_deleted=int(races_deleted),
        )

    def get_race_entry_for_mogi(self, mogi_id: int, race_number: int) -> RaceEntry | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT race_entries.race_number, race_entries.track_abbr, race_entries.placement,
                       tracks.full_name AS track_name
                FROM race_entries
                JOIN tracks ON tracks.abbr = race_entries.track_abbr
                WHERE race_entries.mogi_id = ?
                  AND race_entries.race_number = ?
                LIMIT 1
                """,
                (mogi_id, race_number),
            ).fetchone()

        if row is None:
            return None

        return RaceEntry(
            race_number=row["race_number"],
            track_abbr=row["track_abbr"],
            track_name=row["track_name"],
            placement=row["placement"],
        )

    def delete_race_entry(self, mogi_id: int, race_number: int) -> bool:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                """
                SELECT id
                FROM race_entries
                WHERE mogi_id = ?
                  AND race_number = ?
                LIMIT 1
                """,
                (mogi_id, race_number),
            ).fetchone()
            if existing is None:
                return False

            conn.execute(
                """
                DELETE FROM race_entries
                WHERE mogi_id = ?
                  AND race_number = ?
                """,
                (mogi_id, race_number),
            )
            conn.execute(
                """
                UPDATE race_entries
                SET race_number = race_number - 1
                WHERE mogi_id = ?
                  AND race_number > ?
                """,
                (mogi_id, race_number),
            )
            return True

    def update_race_entry(
        self,
        mogi_id: int,
        race_number: int,
        placement: int,
        track_abbr: str | None = None,
    ) -> RaceEditResult | None:
        with self.connect() as conn:
            current = conn.execute(
                """
                SELECT track_abbr
                FROM race_entries
                WHERE mogi_id = ?
                  AND race_number = ?
                LIMIT 1
                """,
                (mogi_id, race_number),
            ).fetchone()
            if current is None:
                return None

            resolved_track = track_abbr if track_abbr is not None else current["track_abbr"]
            conn.execute(
                """
                UPDATE race_entries
                SET placement = ?, track_abbr = ?
                WHERE mogi_id = ?
                  AND race_number = ?
                """,
                (placement, resolved_track, mogi_id, race_number),
            )

            row = conn.execute(
                """
                SELECT race_entries.race_number, race_entries.track_abbr, race_entries.placement,
                       tracks.full_name AS track_name
                FROM race_entries
                JOIN tracks ON tracks.abbr = race_entries.track_abbr
                WHERE race_entries.mogi_id = ?
                  AND race_entries.race_number = ?
                LIMIT 1
                """,
                (mogi_id, race_number),
            ).fetchone()

        if row is None:
            return None

        return RaceEditResult(
            race_number=row["race_number"],
            track_abbr=row["track_abbr"],
            track_name=row["track_name"],
            placement=row["placement"],
        )

    def get_track_stats_for_user(
        self,
        guild_id: int,
        user_id: int,
        gamemode: int,
        kind: str = TRACK_KIND,
    ) -> list[TrackStatsRow]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    race_entries.track_abbr AS track_abbr,
                    tracks.full_name AS track_name,
                    COUNT(*) AS races,
                    AVG(race_entries.placement) AS avg_placement,
                    MIN(race_entries.placement) AS best_placement,
                    MAX(race_entries.placement) AS worst_placement
                FROM race_entries
                JOIN tracks ON tracks.abbr = race_entries.track_abbr
                JOIN mogis ON mogis.id = race_entries.mogi_id
                WHERE mogis.user_id = ?
                  AND mogis.status = 'COMPLETED'
                  AND mogis.gamemode = ?
                  AND tracks.kind = ?
                GROUP BY race_entries.track_abbr, tracks.full_name
                ORDER BY avg_placement ASC, races DESC, race_entries.track_abbr ASC
                """,
                (str(user_id), gamemode, kind),
            ).fetchall()

        return [
            TrackStatsRow(
                track_abbr=row["track_abbr"],
                track_name=row["track_name"],
                races=int(row["races"]),
                average_placement=float(row["avg_placement"]),
                best_placement=int(row["best_placement"]),
                worst_placement=int(row["worst_placement"]),
            )
            for row in rows
        ]

    def get_track_stats_months_for_user(
        self,
        guild_id: int,
        user_id: int,
        gamemode: int,
        tz: tzinfo = timezone.utc,
    ) -> list[str]:
        """The YYYY-MM months, in the user's timezone, that have completed mogis."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT created_at
                FROM mogis
                WHERE user_id = ?
                  AND status = 'COMPLETED'
                  AND gamemode = ?
                """,
                (str(user_id), gamemode),
            ).fetchall()

        return sorted({_local_month(row["created_at"], tz) for row in rows})

    def get_track_stats_for_user_by_month(
        self,
        guild_id: int,
        user_id: int,
        gamemode: int,
        month: str,
        kind: str = TRACK_KIND,
        tz: tzinfo = timezone.utc,
    ) -> list[TrackStatsRow]:
        month_start, month_end = _month_bounds_utc(month, tz)
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    race_entries.track_abbr AS track_abbr,
                    tracks.full_name AS track_name,
                    COUNT(*) AS races,
                    AVG(race_entries.placement) AS avg_placement,
                    MIN(race_entries.placement) AS best_placement,
                    MAX(race_entries.placement) AS worst_placement
                FROM race_entries
                JOIN tracks ON tracks.abbr = race_entries.track_abbr
                JOIN mogis ON mogis.id = race_entries.mogi_id
                WHERE mogis.user_id = ?
                  AND mogis.status = 'COMPLETED'
                  AND mogis.gamemode = ?
                  AND julianday(mogis.created_at) >= julianday(?)
                  AND julianday(mogis.created_at) < julianday(?)
                  AND tracks.kind = ?
                GROUP BY race_entries.track_abbr, tracks.full_name
                ORDER BY avg_placement ASC, races DESC, race_entries.track_abbr ASC
                """,
                (str(user_id), gamemode, month_start, month_end, kind),
            ).fetchall()

        return [
            TrackStatsRow(
                track_abbr=row["track_abbr"],
                track_name=row["track_name"],
                races=int(row["races"]),
                average_placement=float(row["avg_placement"]),
                best_placement=int(row["best_placement"]),
                worst_placement=int(row["worst_placement"]),
            )
            for row in rows
        ]

    def get_track_history_for_user(
        self,
        guild_id: int,
        user_id: int,
        gamemode: int,
        track_abbr: str,
    ) -> list[TrackHistoryPoint]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    race_entries.mogi_id AS mogi_id,
                    race_entries.race_number AS race_number,
                    race_entries.placement AS placement,
                    race_entries.created_at AS played_at
                FROM race_entries
                JOIN mogis ON mogis.id = race_entries.mogi_id
                WHERE mogis.user_id = ?
                  AND mogis.status = 'COMPLETED'
                  AND mogis.gamemode = ?
                  AND race_entries.track_abbr = ?
                ORDER BY race_entries.mogi_id ASC, race_entries.race_number ASC
                """,
                (str(user_id), gamemode, track_abbr),
            ).fetchall()

        return [
            TrackHistoryPoint(
                mogi_id=int(row["mogi_id"]),
                race_number=int(row["race_number"]),
                placement=int(row["placement"]),
                played_at=row["played_at"],
            )
            for row in rows
        ]

    def get_mogi_stats_for_user(
        self,
        guild_id: int,
        user_id: int,
        gamemode: int,
    ) -> list[MogiStatsRow]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    mogis.id AS mogi_id,
                    mogis.created_at AS created_at,
                    mogis.stopped_at AS stopped_at,
                    COUNT(race_entries.id) AS races,
                    AVG(race_entries.placement) AS avg_placement,
                    MIN(race_entries.placement) AS best_placement,
                    MAX(race_entries.placement) AS worst_placement,
                    GROUP_CONCAT(race_entries.placement) AS placements
                FROM mogis
                JOIN race_entries ON race_entries.mogi_id = mogis.id
                                WHERE mogis.user_id = ?
                  AND mogis.status = 'COMPLETED'
                                    AND mogis.gamemode = ?
                GROUP BY mogis.id, mogis.created_at, mogis.stopped_at
                ORDER BY mogis.id ASC
                """,
                                                                (str(user_id), gamemode),
            ).fetchall()

        return [
            MogiStatsRow(
                mogi_id=int(row["mogi_id"]),
                races=int(row["races"]),
                average_placement=float(row["avg_placement"]),
                best_placement=int(row["best_placement"]),
                worst_placement=int(row["worst_placement"]),
                created_at=row["created_at"],
                stopped_at=row["stopped_at"],
                total_points=total_points(
                    gamemode, [int(value) for value in row["placements"].split(",")]
                ),
            )
            for row in rows
        ]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _local_month(utc_timestamp: str, tz: tzinfo) -> str:
    return datetime.fromisoformat(utc_timestamp).astimezone(tz).strftime("%Y-%m")


def _month_bounds_utc(month: str, tz: tzinfo) -> tuple[str, str]:
    """The UTC instants where a YYYY-MM month starts and ends in the given timezone."""
    year, month_number = (int(part) for part in month.split("-"))
    start = datetime(year, month_number, 1, tzinfo=tz)
    end = datetime(year + month_number // 12, month_number % 12 + 1, 1, tzinfo=tz)
    return (
        start.astimezone(timezone.utc).isoformat(),
        end.astimezone(timezone.utc).isoformat(),
    )


def _normalize_key(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.upper())

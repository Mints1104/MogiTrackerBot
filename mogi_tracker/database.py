"""Everything the bot saves, in one SQLite file. No other module writes SQL.

The small classes at the top are what the queries give back. `Database` has the queries, and its `initialize` creates and
updates the tables every time the bot starts."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
import re
import secrets
from typing import Any

from mogi_tracker.points import placement_points, total_points
from mogi_tracker.routes import ROUTES, route_abbr

MAX_MOGI_RACES = 12
TRACK_KIND = "track"
ROUTE_KIND = "route"

# Mogi statuses. SQL queries spell them out as literals. COMPLETED mogis count toward every stat. PARTIAL
# ones (stopped early with some races) count toward track stats only, since their score isn't comparable.
# CANCELLED (stopped with no races, or before PARTIAL existed) and DELETED count toward nothing.
STATUS_ACTIVE = "ACTIVE"
STATUS_COMPLETED = "COMPLETED"
STATUS_PARTIAL = "PARTIAL"
STATUS_CANCELLED = "CANCELLED"
STATUS_DELETED = "DELETED"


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
    # Sub-courses added in version 1.8.0.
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
    # Sub-courses added in version 1.9.0.
    ("MBC2", "Mario Bros Circuit 2"),
    ("rDH2", "Desert Hills 2"),
    ("rSGB2", "Shy Guy Bazaar 2"),
    ("rWS2", "Wario Stadium 2"),
    ("rAF2", "Airship Fortress 2"),
    ("rDKP2", "DK Pass 2"),
    ("rKTB2", "Koopa Troopa Beach 2"),
    ("SSS2", "Salty Salty Speedway 2"),
]

TRACK_NAMES: dict[str, str] = dict(TRACK_SEED)

# Command usage rows are deleted after this long (on startup), so the table doesn't grow forever.
COMMAND_USAGE_KEEP_DAYS = 365
ERROR_KEEP_DAYS = 30
# Something failing over and over must not fill the disk.
MAX_SAVED_ERRORS = 500
MAX_AUTO_REPORTS = 100
MAX_DAILY_REPORTS = 20
# Per user. A mogi has 12 races, and hardly any of their routes are unclear.
MAX_DAILY_UNCLEAR_ROUTES = 20
UNCLEAR_ROUTE_SOURCE = "auto mode: route start"
ERRORS_SHOWN = 50
# How long a web dashboard login lasts.
WEB_SESSION_DAYS = 30
# Indexes from earlier versions that no query needs any more: idx_race_entries_mogi duplicated
# the unique (mogi_id, race_number) index, and idx_mogis_user_status led with guild_id.
OBSOLETE_INDEXES = ("idx_race_entries_mogi", "idx_mogis_user_status")

# How long after auto mode adds a race that typing its track still means that race.
SAME_RACE_TIME = timedelta(minutes=10)

_RACE_ENTRY_SELECT = """
    SELECT race_entries.id, race_entries.race_number, race_entries.track_abbr, race_entries.placement,
           tracks.full_name AS track_name
    FROM race_entries
    JOIN tracks ON tracks.abbr = race_entries.track_abbr
    WHERE race_entries.mogi_id = ?
"""

_MOGI_RECORD_SELECT = "SELECT id, gamemode, status, created_at, stopped_at FROM mogis"


def route_full_name(origin: str, destination: str) -> str:
    return f"{TRACK_NAMES[origin]} → {TRACK_NAMES[destination]}"


@dataclass(frozen=True)
class ActiveMogi:
    """The mogi a user is playing now."""

    mogi_id: int
    gamemode: int


@dataclass(frozen=True)
class RaceEntry:
    """One race in a mogi."""

    race_number: int
    track_abbr: str
    track_name: str
    placement: int
    entry_id: int = field(default=0, compare=False)  # unlike the number, stays the same when another race is deleted


@dataclass(frozen=True)
class RaceChange:
    """A corrected race. `track_abbr` is None to keep its track."""

    race_number: int
    placement: int
    track_abbr: str | None = None


@dataclass(frozen=True)
class MogiRecord:
    """One mogi, without its races."""

    mogi_id: int
    gamemode: int
    status: str
    created_at: str
    stopped_at: str | None


@dataclass(frozen=True)
class StopMogiResult:
    """How a mogi ended. `status` is COMPLETED, PARTIAL or CANCELLED."""

    race_count: int
    status: str


@dataclass(frozen=True)
class AddRaceResult:
    """`entry` is the new race, or None if it wasn't added. `reason` is "ok", "missing", "closed" or "limit"."""

    entry: RaceEntry | None
    reason: str


@dataclass(frozen=True)
class AutoRaceResult:
    """What happened to a race from auto mode. `status` is one of:
    "saved"; "repeat" (this same race was saved by an earlier try, or by another tab); "typed" (the player already typed it, as `entry`);
    "no_mogi"; "wrong_gamemode"; "too_old" (it finished before the current mogi started); or "full" (the mogi has all its
    races but is still running, because the bot stopped before it could end it)."""

    status: str
    mogi: ActiveMogi | None = None
    entry: RaceEntry | None = None


@dataclass(frozen=True)
class TrackStatsRow:
    """One user's stats on a track or route."""

    track_abbr: str
    track_name: str
    races: int
    average_placement: float
    best_placement: int
    worst_placement: int


@dataclass(frozen=True)
class TrackPlacement:
    """One race's result on a track."""

    track_abbr: str
    track_name: str
    placement: int


@dataclass(frozen=True)
class TrackHistoryPoint:
    """One race on a track, for its history chart."""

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
    """One completed mogi's stats."""

    mogi_id: int
    races: int
    average_placement: float
    best_placement: int
    worst_placement: int
    created_at: str
    stopped_at: str | None
    total_points: int


@dataclass(frozen=True)
class OverlayLook:
    """How a user's stream overlay looks, as saved on the customise page."""

    style: str = "classic"
    # 0-100, or None for the style's own default.
    opacity: int | None = None
    show_points: bool = True
    # Team scores: "off", "compact" or "row" (above the bar), or "full" or "full_compact" (their own browser source).
    teams: str = "off"


@dataclass(frozen=True)
class WebSession:
    """A user logged in to the web dashboard, with their Discord name and avatar hash at login."""

    user_id: int
    name: str
    avatar: str | None


@dataclass(frozen=True)
class MogiSummary:
    """One mogi in the /view_mogi picker (active, completed or stopped early), with its placements in race order."""

    mogi_id: int
    gamemode: int
    status: str
    created_at: str
    placements: tuple[int, ...]

    @property
    def races(self) -> int:
        return len(self.placements)

    @property
    def total_points(self) -> int:
        return total_points(self.gamemode, list(self.placements))

    @property
    def average_placement(self) -> float | None:
        if not self.placements:
            return None
        return sum(self.placements) / len(self.placements)


class Database:
    """Every query. Each method opens its own connection, so they can be called from any thread.

    `with self.connect() as conn` saves the changes at the end, or undoes them all if something fails. `BEGIN IMMEDIATE`
    is for methods that check something and then change it: nothing else can write in between."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        """Open the database. Rows can be read by column name, like row["placement"]."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    # --- Setup ---

    def initialize(self) -> None:
        """Create missing tables, update old ones, and delete old errors and logins. Runs on every start, so it all has
        to be safe to repeat."""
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

                CREATE INDEX IF NOT EXISTS idx_mogis_user_status_global
                    ON mogis(user_id, status);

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

                CREATE TABLE IF NOT EXISTS overlay_settings (
                    user_id TEXT PRIMARY KEY,
                    style TEXT NOT NULL,
                    opacity INTEGER,
                    show_points INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS command_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    command TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    used_at TEXT NOT NULL,
                    ok INTEGER NOT NULL DEFAULT 1
                );

                CREATE INDEX IF NOT EXISTS idx_command_usage_used_at
                    ON command_usage(used_at);

                CREATE TABLE IF NOT EXISTS web_sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    avatar TEXT,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS seen_notices (
                    user_id TEXT NOT NULL,
                    notice TEXT NOT NULL,
                    seen_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, notice)
                );

                CREATE TABLE IF NOT EXISTS error_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    message TEXT NOT NULL,
                    details TEXT NOT NULL,
                    user_id TEXT,
                    times INTEGER NOT NULL DEFAULT 1,
                    last_at TEXT NOT NULL
                );

                -- "Report a problem" on the Auto mode page. The pictures are JPEGs.
                CREATE TABLE IF NOT EXISTS auto_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    problem TEXT NOT NULL,
                    note TEXT NOT NULL,
                    race INTEGER,
                    details TEXT NOT NULL,
                    map_picture BLOB,
                    result_picture BLOB,
                    created_at TEXT NOT NULL
                );

                -- Every team's tag and points in a team mogi, from auto mode. `teams` is JSON.
                CREATE TABLE IF NOT EXISTS team_scores (
                    mogi_id INTEGER PRIMARY KEY,
                    races INTEGER NOT NULL,
                    teams TEXT NOT NULL,
                    FOREIGN KEY (mogi_id) REFERENCES mogis(id)
                );

                CREATE TABLE IF NOT EXISTS leaderboard_members (
                    guild_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    joined_at TEXT NOT NULL,
                    name TEXT,
                    PRIMARY KEY (guild_id, user_id)
                );
                """
            )
            self._migrate_legacy_statuses(conn)
            self._migrate_global_user_scope(conn)
            self._migrate_track_kind(conn)
            self._migrate_leaderboard_names(conn)
            self._migrate_auto_mode(conn)
            self._migrate_overlay_teams(conn)
            self._drop_obsolete_indexes(conn)
            self._seed_tracks(conn)
            self._prune_command_usage(conn)
            self._prune_errors(conn)
            self._prune_auto_reports(conn)
            self._prune_web_sessions(conn)

    # --- Errors, problem reports, dashboard logins and command counts ---

    def _prune_command_usage(self, conn: sqlite3.Connection) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=COMMAND_USAGE_KEEP_DAYS)
        conn.execute("DELETE FROM command_usage WHERE used_at < ?", (cutoff.isoformat(),))

    def _prune_web_sessions(self, conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM web_sessions WHERE expires_at < ?", (_utc_now(),))

    def _prune_errors(self, conn: sqlite3.Connection) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=ERROR_KEEP_DAYS)
        conn.execute("DELETE FROM error_log WHERE last_at < ?", (cutoff.isoformat(),))
        conn.execute(
            "DELETE FROM error_log WHERE id NOT IN (SELECT id FROM error_log ORDER BY last_at DESC, id DESC LIMIT ?)",
            (MAX_SAVED_ERRORS,),
        )

    def record_error(self, source: str, message: str, details: str, user_id: int | None = None) -> None:
        """Save an error for the admin page. The same one again for the same user counts up instead."""
        user = None if user_id is None else str(user_id)
        with self.connect() as conn:
            repeated = conn.execute(
                """
                UPDATE error_log
                SET times = times + 1, last_at = ?, details = ?
                WHERE source = ? AND message = ? AND user_id IS ?
                """,
                (_utc_now(), details, source, message, user),
            ).rowcount
            if repeated == 0:
                conn.execute(
                    "INSERT INTO error_log (source, message, details, user_id, last_at) VALUES (?, ?, ?, ?, ?)",
                    (source, message, details, user, _utc_now()),
                )
                self._prune_errors(conn)

    def add_unclear_route(self, user_id: int, finish: str, x: int, y: int) -> bool:
        """Keep where a route's name was with the errors, so its start can be fixed. False if the user has sent too many
        today. The same spot again only counts up on its row, so it doesn't use up more of them."""
        day_ago = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        with self.connect() as conn:
            sent = conn.execute(
                "SELECT COUNT(*) FROM error_log WHERE source = ? AND user_id = ? AND last_at >= ?",
                (UNCLEAR_ROUTE_SOURCE, str(user_id), day_ago),
            ).fetchone()[0]
        if sent >= MAX_DAILY_UNCLEAR_ROUTES:
            return False
        self.record_error(UNCLEAR_ROUTE_SOURCE, f"Route to {finish}, name at {x}, {y}", "", user_id)
        return True

    def _prune_auto_reports(self, conn: sqlite3.Connection) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=ERROR_KEEP_DAYS)
        conn.execute("DELETE FROM auto_reports WHERE created_at < ?", (cutoff.isoformat(),))
        conn.execute(
            "DELETE FROM auto_reports WHERE id NOT IN (SELECT id FROM auto_reports ORDER BY id DESC LIMIT ?)",
            (MAX_AUTO_REPORTS,),
        )

    def add_auto_report(
        self, user_id: int, problem: str, note: str, race: int | None, details: str,
        map_picture: bytes | None, result_picture: bytes | None,
    ) -> bool:
        """Save a "Report a problem" for the admin page. False if the user has sent too many today."""
        day_ago = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        with self.connect() as conn:
            sent = conn.execute(
                "SELECT COUNT(*) FROM auto_reports WHERE user_id = ? AND created_at >= ?", (str(user_id), day_ago)
            ).fetchone()[0]
            if sent >= MAX_DAILY_REPORTS:
                return False
            conn.execute(
                """
                INSERT INTO auto_reports (user_id, problem, note, race, details, map_picture, result_picture, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (str(user_id), problem, note, race, details, map_picture, result_picture, _utc_now()),
            )
            self._prune_auto_reports(conn)
        return True

    def get_all_auto_reports(self) -> list[dict[str, Any]]:
        """Everyone's reports for the admin page, newest first. `map` and `result` say if there's a picture."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, user_id AS user, problem, note, race, details, created_at AS at,
                       map_picture IS NOT NULL AS map, result_picture IS NOT NULL AS result
                FROM auto_reports ORDER BY id DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def get_auto_report_picture(self, report_id: int, kind: str) -> bytes | None:
        column = {"map": "map_picture", "result": "result_picture"}[kind]
        with self.connect() as conn:
            row = conn.execute(f"SELECT {column} FROM auto_reports WHERE id = ?", (report_id,)).fetchone()
        return row[0] if row else None

    def create_web_session(self, user_id: int, name: str, avatar: str | None) -> str:
        """Log a user in to the web dashboard. Returns the session token for their cookie; only its
        hash is stored, so a copy of the database can't be used to log in."""
        token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        with self.connect() as conn:
            self._prune_web_sessions(conn)
            conn.execute(
                """
                INSERT INTO web_sessions (token_hash, user_id, name, avatar, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    _token_hash(token),
                    str(user_id),
                    name,
                    avatar,
                    now.isoformat(),
                    (now + timedelta(days=WEB_SESSION_DAYS)).isoformat(),
                ),
            )
        return token

    def get_web_session(self, token: str) -> WebSession | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT user_id, name, avatar FROM web_sessions WHERE token_hash = ? AND expires_at > ?",
                (_token_hash(token), _utc_now()),
            ).fetchone()
        if row is None:
            return None
        return WebSession(int(row["user_id"]), row["name"], row["avatar"])

    def delete_web_session(self, token: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM web_sessions WHERE token_hash = ?", (_token_hash(token),))

    def record_command_use(self, command: str, user_id: int, ok: bool = True) -> None:
        """Count one use of a command for the admin page. Stores only
        the command's name, who ran it and when: never its options."""
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO command_usage (command, user_id, used_at, ok) VALUES (?, ?, ?, ?)",
                (command, str(user_id), _utc_now(), int(ok)),
            )

    def count_command_uses_since(self, command: str, user_id: int, since_utc: str) -> int:
        """How many times the user used one command at or after `since_utc` (ISO, UTC)."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM command_usage WHERE command = ? AND user_id = ? AND used_at >= ?",
                (command, str(user_id), since_utc),
            ).fetchone()
        return int(row["n"])

    # --- Updating databases made by older versions ---

    def _drop_obsolete_indexes(self, conn: sqlite3.Connection) -> None:
        for name in OBSOLETE_INDEXES:
            conn.execute(f"DROP INDEX IF EXISTS {name}")

    def _migrate_track_kind(self, conn: sqlite3.Connection) -> None:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(tracks)")}
        if "kind" not in columns:
            conn.execute("ALTER TABLE tracks ADD COLUMN kind TEXT NOT NULL DEFAULT 'track'")

    def _migrate_leaderboard_names(self, conn: sqlite3.Connection) -> None:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(leaderboard_members)")}
        if "name" not in columns:
            conn.execute("ALTER TABLE leaderboard_members ADD COLUMN name TEXT")

    def _migrate_auto_mode(self, conn: sqlite3.Connection) -> None:
        """Where each mogi was started, and which races auto mode added (its ID for the race; NULL if typed) and when they
        finished."""
        if "channel_id" not in {row["name"] for row in conn.execute("PRAGMA table_info(mogis)")}:
            conn.execute("ALTER TABLE mogis ADD COLUMN channel_id TEXT")
        if "auto_id" not in {row["name"] for row in conn.execute("PRAGMA table_info(race_entries)")}:
            conn.execute("ALTER TABLE race_entries ADD COLUMN auto_id TEXT")
        if "finished_at" not in {row["name"] for row in conn.execute("PRAGMA table_info(race_entries)")}:
            conn.execute("ALTER TABLE race_entries ADD COLUMN finished_at TEXT")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_race_entries_auto_id ON race_entries(auto_id) WHERE auto_id IS NOT NULL"
        )

    def _migrate_overlay_teams(self, conn: sqlite3.Connection) -> None:
        if "teams" not in {row["name"] for row in conn.execute("PRAGMA table_info(overlay_settings)")}:
            conn.execute("ALTER TABLE overlay_settings ADD COLUMN teams TEXT NOT NULL DEFAULT 'off'")

    def _migrate_global_user_scope(self, conn: sqlite3.Connection) -> None:
        """Mogis used to be per server. Now each user has one active mogi everywhere."""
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

        # Older versions had this index per guild; replace it only if it isn't on user_id alone,
        # so it isn't rebuilt on every startup.
        columns = [
            row["name"]
            for row in conn.execute("PRAGMA index_info(idx_one_active_mogi_per_user)")
        ]
        if columns and columns != ["user_id"]:
            conn.execute("DROP INDEX idx_one_active_mogi_per_user")
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_mogi_per_user
                ON mogis(user_id)
                WHERE status = 'ACTIVE'
            """
        )

    def _migrate_legacy_statuses(self, conn: sqlite3.Connection) -> None:
        """Older versions had one STOPPED status. Split it into COMPLETED and CANCELLED."""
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
        """Fill the tracks table from TRACK_SEED and ROUTES, and make the spellings each track can be typed as."""
        route_rows = [
            (route_abbr(origin, destination), route_full_name(origin, destination), ROUTE_KIND)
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

        conn.execute("DELETE FROM track_aliases")
        conn.executemany(
            "INSERT INTO track_aliases (alias, abbr) VALUES (?, ?)",
            list(generated_aliases().items()),
        )

    # --- The current mogi, the overlay and settings ---

    def get_active_mogi(self, guild_id: int, user_id: int) -> ActiveMogi | None:
        with self.connect() as conn:
            row = _active_mogi_row(conn, user_id)
        if row is None:
            return None
        return ActiveMogi(mogi_id=row["id"], gamemode=row["gamemode"])

    def get_overlay_mogi(self, user_id: int) -> MogiRecord | None:
        """The mogi the stream overlay shows: the active one, else the latest completed or partial one."""
        with self.connect() as conn:
            row = conn.execute(
                f"""
                {_MOGI_RECORD_SELECT}
                WHERE user_id = ?
                  AND status IN ('ACTIVE', 'COMPLETED', 'PARTIAL')
                ORDER BY (status = 'ACTIVE') DESC, id DESC
                LIMIT 1
                """,
                (str(user_id),),
            ).fetchone()
        return _mogi_record(row)

    def get_mogi_place(self, mogi_id: int) -> tuple[int, int | None]:
        """The server (DM_GUILD_ID in DMs) and channel a mogi was started in. Mogis from before channels were saved
        have None."""
        with self.connect() as conn:
            row = conn.execute("SELECT guild_id, channel_id FROM mogis WHERE id = ?", (mogi_id,)).fetchone()
        return int(row["guild_id"]), None if row["channel_id"] is None else int(row["channel_id"])

    def get_last_mogi_place(self, user_id: int) -> tuple[int, int | None]:
        """Where the user started their latest mogi, like `get_mogi_place`. 0 (DMs) and None if they never have."""
        with self.connect() as conn:
            row = conn.execute("SELECT id FROM mogis WHERE user_id = ? ORDER BY id DESC LIMIT 1", (str(user_id),)).fetchone()
        return (0, None) if row is None else self.get_mogi_place(row["id"])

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

    def had_overlay_link_before(self, user_id: int, before_utc: str) -> bool:
        """Whether the user's current overlay link dates from before `before_utc` (ISO, UTC)."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM overlay_tokens WHERE user_id = ? AND created_at < ?",
                (str(user_id), before_utc),
            ).fetchone()
        return row is not None

    def get_overlay_look(self, user_id: int) -> OverlayLook:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT style, opacity, show_points, teams FROM overlay_settings WHERE user_id = ?",
                (str(user_id),),
            ).fetchone()
        if row is None:
            return OverlayLook()
        return OverlayLook(row["style"], row["opacity"], bool(row["show_points"]), row["teams"])

    def set_overlay_look(self, user_id: int, look: OverlayLook) -> None:
        """Save the user's choices from the customise page."""
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO overlay_settings (user_id, style, opacity, show_points, teams)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    style = excluded.style, opacity = excluded.opacity, show_points = excluded.show_points,
                    teams = excluded.teams
                """,
                (str(user_id), look.style, look.opacity, int(look.show_points), look.teams),
            )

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

    # --- Mogis and races ---

    def create_mogi_or_get_active(
        self,
        guild_id: int,
        user_id: int,
        gamemode: int,
        channel_id: int | None = None,
    ) -> tuple[int, bool]:
        """Start a mogi. Returns its ID and True, or the ID of the one already running and False."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            active = _active_mogi_row(conn, user_id)
            if active is not None:
                return int(active["id"]), False

            cursor = conn.execute(
                """
                INSERT INTO mogis (guild_id, user_id, gamemode, status, created_at, channel_id)
                VALUES (?, ?, ?, 'ACTIVE', ?, ?)
                """,
                (
                    str(guild_id),
                    str(user_id),
                    gamemode,
                    _utc_now(),
                    None if channel_id is None else str(channel_id),
                ),
            )
            return int(cursor.lastrowid), True

    def count_mogis_started_since(self, user_id: int, since_utc: str) -> int:
        """How many mogis (any status) the user started at or after `since_utc` (ISO, UTC)."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM mogis WHERE user_id = ? AND created_at >= ?",
                (str(user_id), since_utc),
            ).fetchone()
        return int(row["n"])

    def stop_mogi(self, mogi_id: int) -> StopMogiResult | None:
        """End a mogi. Its new status depends on how many races it has. None if it wasn't active."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM mogis WHERE id = ? AND status = 'ACTIVE' LIMIT 1",
                (mogi_id,),
            ).fetchone()
            if row is None:
                return None

            race_count = conn.execute(
                "SELECT COUNT(*) AS total FROM race_entries WHERE mogi_id = ?",
                (mogi_id,),
            ).fetchone()["total"]
            if int(race_count) >= MAX_MOGI_RACES:
                next_status = STATUS_COMPLETED
            elif int(race_count) > 0:
                next_status = STATUS_PARTIAL
            else:
                next_status = STATUS_CANCELLED

            conn.execute(
                """
                UPDATE mogis
                SET status = ?, stopped_at = ?
                WHERE id = ? AND status = 'ACTIVE'
                """,
                (next_status, _utc_now(), mogi_id),
            )

        return StopMogiResult(race_count=int(race_count), status=next_status)

    def cancel_empty_mogi(self, user_id: int, mogi_id: int) -> bool:
        """Cancel the user's active mogi if it has no races yet. Returns whether it did."""
        with self.connect() as conn:
            cursor = conn.execute(
                """
                UPDATE mogis
                SET status = ?, stopped_at = ?
                WHERE id = ? AND user_id = ? AND status = 'ACTIVE'
                  AND NOT EXISTS (SELECT 1 FROM race_entries WHERE mogi_id = mogis.id)
                """,
                (STATUS_CANCELLED, _utc_now(), mogi_id, str(user_id)),
            )
        return cursor.rowcount == 1

    def reopen_stopped_mogi(self, user_id: int, mogi_id: int) -> bool:
        """Undo /mogi_stop: make a mogi stopped early active again. False if the user has started
        another mogi since (one active mogi per user) or it has been deleted or resumed."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if _active_mogi_row(conn, user_id) is not None:
                return False
            updated = conn.execute(
                """
                UPDATE mogis
                SET status = 'ACTIVE', stopped_at = NULL
                WHERE id = ? AND user_id = ? AND status IN ('PARTIAL', 'CANCELLED')
                """,
                (mogi_id, str(user_id)),
            ).rowcount
        return updated == 1

    def resolve_track(self, raw_abbr: str) -> tuple[str, str] | None:
        """A typed track's (abbreviation, full name), or None. Accepts either, ignoring capitals and punctuation."""
        token = raw_abbr.strip()
        alias_key = normalize_key(raw_abbr)

        with self.connect() as conn:
            row = conn.execute(
                "SELECT abbr, full_name FROM tracks WHERE UPPER(abbr) = UPPER(?)", (token,)
            ).fetchone()
            if row is None:
                row = conn.execute(
                    """
                    SELECT tracks.abbr, tracks.full_name
                    FROM track_aliases
                    JOIN tracks ON tracks.abbr = track_aliases.abbr
                    WHERE track_aliases.alias = ?
                    """,
                    (alias_key,),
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
        """Add the next race to a mogi that's still running."""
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
            if mogi_row["status"] != STATUS_ACTIVE:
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

    def add_auto_race(
        self,
        user_id: int,
        gamemode: int,
        auto_id: str,
        track_abbr: str,
        placement: int,
        started_ago: float,
        finished_ago: float,
    ) -> AutoRaceResult:
        """Add a race from auto mode to the user's active mogi, unless it's already there."""
        now = datetime.now(timezone.utc)
        started, finished = now - timedelta(seconds=started_ago), now - timedelta(seconds=finished_ago)
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            # Checked first, because an earlier try may have finished the mogi.
            sent = conn.execute(
                """
                SELECT race_entries.mogi_id, race_entries.race_number, mogis.gamemode
                FROM race_entries
                JOIN mogis ON mogis.id = race_entries.mogi_id
                WHERE race_entries.auto_id = ? AND mogis.user_id = ?
                """,
                (auto_id, str(user_id)),
            ).fetchone()
            if sent is not None:
                mogi = ActiveMogi(sent["mogi_id"], sent["gamemode"])
                return AutoRaceResult("repeat", mogi, _entry_at(conn, mogi.mogi_id, sent["race_number"]))

            # The page can be open twice, and each one makes its own ID. A race on the same track that finished after this
            # one's map came up is this one. Checked before the active mogi, because race 12 finishes it.
            copy = conn.execute(
                """
                SELECT race_entries.mogi_id, race_entries.race_number, mogis.gamemode
                FROM race_entries
                JOIN mogis ON mogis.id = race_entries.mogi_id
                WHERE mogis.user_id = ?
                  AND mogis.status IN ('ACTIVE', 'COMPLETED')
                  AND race_entries.track_abbr = ?
                  AND julianday(race_entries.finished_at) > julianday(?)
                ORDER BY race_entries.id DESC
                LIMIT 1
                """,
                (str(user_id), track_abbr, started.isoformat()),
            ).fetchone()
            if copy is not None:
                mogi = ActiveMogi(copy["mogi_id"], copy["gamemode"])
                return AutoRaceResult("repeat", mogi, _entry_at(conn, mogi.mogi_id, copy["race_number"]))

            active = _active_mogi_row(conn, user_id)
            if active is None:
                return AutoRaceResult("no_mogi")
            mogi = ActiveMogi(active["id"], active["gamemode"])
            if mogi.gamemode != gamemode:
                return AutoRaceResult("wrong_gamemode", mogi)
            created = conn.execute("SELECT created_at FROM mogis WHERE id = ?", (mogi.mogi_id,)).fetchone()
            if datetime.fromisoformat(created["created_at"]) > finished:
                return AutoRaceResult("too_old", mogi)

            rows = conn.execute(
                "SELECT race_number, track_abbr, auto_id, created_at FROM race_entries WHERE mogi_id = ?",
                (mogi.mogi_id,),
            ).fetchall()
            for row in rows:
                typed_since_map = row["auto_id"] is None and datetime.fromisoformat(row["created_at"]) >= started
                if typed_since_map and row["track_abbr"] == track_abbr:
                    return AutoRaceResult("typed", mogi, _entry_at(conn, mogi.mogi_id, row["race_number"]))

            race_number = max((row["race_number"] for row in rows), default=0) + 1
            if race_number > MAX_MOGI_RACES:
                return AutoRaceResult("full", mogi)
            conn.execute(
                """
                INSERT INTO race_entries (mogi_id, race_number, track_abbr, placement, created_at, auto_id, finished_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (mogi.mogi_id, race_number, track_abbr, placement, now.isoformat(), auto_id, finished.isoformat()),
            )
            return AutoRaceResult("saved", mogi, _entry_at(conn, mogi.mogi_id, race_number))

    def find_auto_race_to_replace(self, mogi_id: int, track_abbr: str) -> RaceEntry | None:
        """The mogi's latest race, if auto mode added it recently and it's on this track. Someone typing that track
        now means the same race."""
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT race_number, track_abbr, auto_id, created_at
                FROM race_entries
                WHERE mogi_id = ?
                ORDER BY race_number DESC
                LIMIT 1
                """,
                (mogi_id,),
            ).fetchone()
            if row is None or row["auto_id"] is None or row["track_abbr"] != track_abbr:
                return None
            age = datetime.now(timezone.utc) - datetime.fromisoformat(row["created_at"])
            return _entry_at(conn, mogi_id, row["race_number"]) if age <= SAME_RACE_TIME else None

    def set_team_scores(self, user_id: int, mogi_id: int, races: int, teams: list[dict[str, Any]] | None) -> bool:
        """Save every team's points after `races` races, or None to forget them. False if it isn't the user's mogi."""
        with self.connect() as conn:
            found = conn.execute(
                "SELECT 1 FROM mogis WHERE id = ? AND user_id = ? AND status IN ('ACTIVE', 'COMPLETED', 'PARTIAL')",
                (mogi_id, str(user_id)),
            ).fetchone()
            if found is None:
                return False
            conn.execute("DELETE FROM team_scores WHERE mogi_id = ?", (mogi_id,))
            if teams is not None:
                conn.execute(
                    "INSERT INTO team_scores (mogi_id, races, teams) VALUES (?, ?, ?)", (mogi_id, races, json.dumps(teams))
                )
        return True

    def get_team_scores(self, mogi_id: int) -> tuple[int, list[dict[str, Any]]] | None:
        """How many races the team scores cover, and the teams."""
        with self.connect() as conn:
            row = conn.execute("SELECT races, teams FROM team_scores WHERE mogi_id = ?", (mogi_id,)).fetchone()
        return None if row is None else (row["races"], json.loads(row["teams"]))

    def get_auto_race_numbers(self, mogi_id: int) -> set[int]:
        """The mogi's races that auto mode added."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT race_number FROM race_entries WHERE mogi_id = ? AND auto_id IS NOT NULL", (mogi_id,)
            ).fetchall()
        return {row["race_number"] for row in rows}

    def list_entries(self, mogi_id: int) -> list[RaceEntry]:
        """A mogi's races, in order."""
        with self.connect() as conn:
            rows = conn.execute(
                _RACE_ENTRY_SELECT + "ORDER BY race_entries.race_number ASC",
                (mogi_id,),
            ).fetchall()

        return [_race_entry(row) for row in rows]

    def get_mogi_for_user(
        self,
        guild_id: int,
        user_id: int,
        mogi_id: int,
    ) -> MogiRecord | None:
        """A mogi by its ID, or None if it isn't this user's."""
        with self.connect() as conn:
            row = conn.execute(
                f"""
                {_MOGI_RECORD_SELECT}
                WHERE id = ?
                  AND user_id = ?
                LIMIT 1
                """,
                (mogi_id, str(user_id)),
            ).fetchone()
        return _mogi_record(row)

    def soft_delete_mogi_for_user(self, guild_id: int, user_id: int, mogi_id: int) -> bool:
        """Hide a mogi everywhere, but keep its rows in the database. False if there's nothing to delete."""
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

    def edit_mogi(self, user_id: int, mogi_id: int, changes: list[RaceChange]) -> bool:
        """Change some races in one of the user's mogis: all of them, or none if the mogi isn't theirs, was
        deleted or cancelled, or lacks one of the races."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            owned = conn.execute(
                "SELECT 1 FROM mogis WHERE id = ? AND user_id = ? AND status IN ('ACTIVE', 'COMPLETED', 'PARTIAL')",
                (mogi_id, str(user_id)),
            ).fetchone()
            if owned is None:
                return False
            for change in changes:
                updated = conn.execute(
                    """
                    UPDATE race_entries
                    SET placement = ?, track_abbr = COALESCE(?, track_abbr)
                    WHERE mogi_id = ?
                      AND race_number = ?
                    """,
                    (change.placement, change.track_abbr, mogi_id, change.race_number),
                ).rowcount
                if updated == 0:
                    conn.rollback()
                    return False
        return True

    # --- One-time messages and the leaderboard ---

    def has_used_auto_mode(self, user_id: int) -> bool:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT 1 FROM race_entries
                JOIN mogis ON mogis.id = race_entries.mogi_id
                WHERE mogis.user_id = ? AND race_entries.auto_id IS NOT NULL
                LIMIT 1
                """,
                (str(user_id),),
            ).fetchone() is not None

    def has_seen_notice(self, user_id: int, notice: str) -> bool:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM seen_notices WHERE user_id = ? AND notice = ?", (str(user_id), notice)
            ).fetchone()
        return row is not None

    def mark_notice_seen(self, user_id: int, notice: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO seen_notices (user_id, notice, seen_at) VALUES (?, ?, ?)",
                (str(user_id), notice, _utc_now()),
            )

    # Leaderboards are per server. guild_id 0 is the global one, used in DMs.

    def join_leaderboard(self, guild_id: int, user_id: int, name: str) -> None:
        """Opt in to a leaderboard and its /compare, or update the name shown there."""
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO leaderboard_members (guild_id, user_id, joined_at, name)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(guild_id, user_id) DO UPDATE SET name = excluded.name
                """,
                (str(guild_id), str(user_id), _utc_now(), name),
            )

    def refresh_leaderboard_name(self, guild_id: int, user_id: int, name: str) -> None:
        """Update the name shown for someone on this leaderboard. Does nothing if they aren't on it."""
        with self.connect() as conn:
            conn.execute(
                "UPDATE leaderboard_members SET name = ? WHERE guild_id = ? AND user_id = ? AND name IS NOT ?",
                (name, str(guild_id), str(user_id), name),
            )

    def get_leaderboard_names(self, guild_id: int) -> dict[int, str]:
        """The saved name of everyone on this leaderboard."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT user_id, name FROM leaderboard_members WHERE guild_id = ? AND name IS NOT NULL",
                (str(guild_id),),
            ).fetchall()
        return {int(row["user_id"]): row["name"] for row in rows}

    def leave_leaderboard(self, guild_id: int, user_id: int) -> bool:
        """False if they weren't on it."""
        with self.connect() as conn:
            removed = conn.execute(
                "DELETE FROM leaderboard_members WHERE guild_id = ? AND user_id = ?",
                (str(guild_id), str(user_id)),
            ).rowcount
        return removed == 1

    def is_on_leaderboard(self, guild_id: int, user_id: int) -> bool:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM leaderboard_members WHERE guild_id = ? AND user_id = ?",
                (str(guild_id), str(user_id)),
            ).fetchone()
        return row is not None

    def get_leaderboard_scores(self, guild_id: int, gamemode: int, since_utc: str) -> dict[int, list[int]]:
        """The points of each completed mogi started since then, by user, for people who joined this
        leaderboard. Their mogis count wherever they were tracked."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT mogis.user_id AS user_id, GROUP_CONCAT(race_entries.placement) AS placements
                FROM leaderboard_members
                JOIN mogis ON mogis.user_id = leaderboard_members.user_id
                JOIN race_entries ON race_entries.mogi_id = mogis.id
                WHERE leaderboard_members.guild_id = ?
                  AND mogis.status = 'COMPLETED'
                  AND mogis.gamemode = ?
                  AND julianday(mogis.created_at) >= julianday(?)
                GROUP BY mogis.id, mogis.user_id
                """,
                (str(guild_id), gamemode, since_utc),
            ).fetchall()
        scores: dict[int, list[int]] = {}
        for row in rows:
            placements = [int(value) for value in row["placements"].split(",")]
            scores.setdefault(int(row["user_id"]), []).append(total_points(gamemode, placements))
        return scores

    # --- Deleting and changing ---

    def count_user_data(self, user_id: int) -> tuple[int, int]:
        """How many mogis and races reset_user_data would delete."""
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(DISTINCT m.id), COUNT(re.id)
                FROM mogis m
                LEFT JOIN race_entries re ON re.mogi_id = m.id
                WHERE m.user_id = ?
                """,
                (str(user_id),),
            ).fetchone()
        return int(row[0]), int(row[1])

    def reset_user_data(self, user_id: int) -> ResetUserDataResult:
        """Permanently delete all of a user's mogis and races, for /delete_all_mogis."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            races_deleted = conn.execute(
                """
                DELETE FROM race_entries
                WHERE mogi_id IN (SELECT id FROM mogis WHERE user_id = ?)
                """,
                (str(user_id),),
            ).rowcount
            # Before the mogis, which these point at.
            conn.execute(
                "DELETE FROM team_scores WHERE mogi_id IN (SELECT id FROM mogis WHERE user_id = ?)",
                (str(user_id),),
            )
            mogis_deleted = conn.execute(
                "DELETE FROM mogis WHERE user_id = ?",
                (str(user_id),),
            ).rowcount

        return ResetUserDataResult(
            mogis_deleted=int(mogis_deleted),
            races_deleted=int(races_deleted),
        )

    def delete_race_entry(self, mogi_id: int, race_number: int) -> bool:
        """Delete a race by its number. The races after it move up."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            return _delete_race(conn, mogi_id, race_number)

    def delete_active_race(self, user_id: int, entry_id: int) -> bool:
        """Delete a race by its ID. False if it isn't in the user's active mogi."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """
                SELECT race_entries.mogi_id, race_entries.race_number
                FROM race_entries
                JOIN mogis ON mogis.id = race_entries.mogi_id
                WHERE race_entries.id = ? AND mogis.user_id = ? AND mogis.status = 'ACTIVE'
                """,
                (entry_id, str(user_id)),
            ).fetchone()
            return row is not None and _delete_race(conn, row["mogi_id"], row["race_number"])

    def update_race_entry(
        self,
        mogi_id: int,
        race_number: int,
        placement: int,
        track_abbr: str | None = None,
    ) -> RaceEntry | None:
        """Change a race's placement, and its track if `track_abbr` is given. None if there's no such race."""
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
                _RACE_ENTRY_SELECT + "AND race_entries.race_number = ?",
                (mogi_id, race_number),
            ).fetchone()

        return None if row is None else _race_entry(row)

    # --- One user's stats ---

    def get_track_stats_for_user(
        self,
        guild_id: int,
        user_id: int,
        gamemode: int,
        kind: str = TRACK_KIND,
        month: str | None = None,
        tz: tzinfo = timezone.utc,
    ) -> list[TrackStatsRow]:
        """Per-course stats over all completed and partial mogis, or only those started in `month`
        (YYYY-MM, in `tz`)."""
        month_filter = ""
        params: list[object] = [str(user_id), gamemode, kind]
        if month is not None:
            month_filter = """
                  AND julianday(mogis.created_at) >= julianday(?)
                  AND julianday(mogis.created_at) < julianday(?)"""
            params.extend(_month_bounds_utc(month, tz))

        with self.connect() as conn:
            rows = conn.execute(
                f"""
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
                  AND mogis.status IN ('COMPLETED', 'PARTIAL')
                  AND mogis.gamemode = ?
                  AND tracks.kind = ?{month_filter}
                GROUP BY race_entries.track_abbr, tracks.full_name
                ORDER BY avg_placement ASC, races DESC, race_entries.track_abbr ASC
                """,
                params,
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

    def get_track_placements_for_user(
        self,
        user_id: int,
        gamemode: int,
        month: str | None = None,
        tz: tzinfo = timezone.utc,
        since_utc: str | None = None,
    ) -> list[TrackPlacement]:
        """Every race on a track (routes left out) in completed and partial mogis, or only those started
        in `month` (YYYY-MM, in `tz`) or from `since_utc` on."""
        date_filter = ""
        params: list[object] = [str(user_id), gamemode, TRACK_KIND]
        if month is not None:
            date_filter = """
                  AND julianday(mogis.created_at) >= julianday(?)
                  AND julianday(mogis.created_at) < julianday(?)"""
            params.extend(_month_bounds_utc(month, tz))
        if since_utc is not None:
            date_filter += """
                  AND julianday(mogis.created_at) >= julianday(?)"""
            params.append(since_utc)

        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT race_entries.track_abbr AS track_abbr, tracks.full_name AS track_name,
                       race_entries.placement AS placement
                FROM race_entries
                JOIN tracks ON tracks.abbr = race_entries.track_abbr
                JOIN mogis ON mogis.id = race_entries.mogi_id
                WHERE mogis.user_id = ?
                  AND mogis.status IN ('COMPLETED', 'PARTIAL')
                  AND mogis.gamemode = ?
                  AND tracks.kind = ?{date_filter}
                """,
                params,
            ).fetchall()

        return [TrackPlacement(row["track_abbr"], row["track_name"], int(row["placement"])) for row in rows]

    def get_track_stats_months_for_user(
        self,
        guild_id: int,
        user_id: int,
        gamemode: int,
        tz: tzinfo = timezone.utc,
    ) -> list[str]:
        """The YYYY-MM months, in the user's timezone, that have completed or partial mogis."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT created_at
                FROM mogis
                WHERE user_id = ?
                  AND status IN ('COMPLETED', 'PARTIAL')
                  AND gamemode = ?
                """,
                (str(user_id), gamemode),
            ).fetchall()

        return sorted({_local_month(row["created_at"], tz) for row in rows})

    def get_track_history_for_user(
        self,
        guild_id: int,
        user_id: int,
        gamemode: int,
        track_abbr: str,
        month: str | None = None,
        tz: tzinfo = timezone.utc,
    ) -> list[TrackHistoryPoint]:
        """Placements on one course over all completed and partial mogis, or only those started in
        `month` (YYYY-MM, in `tz`), as /track_stats counts them."""
        month_filter = ""
        params: list[object] = [str(user_id), gamemode, track_abbr]
        if month is not None:
            month_filter = """
                  AND julianday(mogis.created_at) >= julianday(?)
                  AND julianday(mogis.created_at) < julianday(?)"""
            params.extend(_month_bounds_utc(month, tz))

        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    race_entries.mogi_id AS mogi_id,
                    race_entries.race_number AS race_number,
                    race_entries.placement AS placement,
                    race_entries.created_at AS played_at
                FROM race_entries
                JOIN mogis ON mogis.id = race_entries.mogi_id
                WHERE mogis.user_id = ?
                  AND mogis.status IN ('COMPLETED', 'PARTIAL')
                  AND mogis.gamemode = ?
                  AND race_entries.track_abbr = ?{month_filter}
                ORDER BY race_entries.mogi_id ASC, race_entries.race_number ASC
                """,
                params,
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
        """Stats for each completed mogi, oldest first."""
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

    def list_mogi_summaries_for_user(self, user_id: int) -> list[MogiSummary]:
        """The user's active, completed and partial mogis, newest first. Cancelled ones are left out."""
        with self.connect() as conn:
            mogis = conn.execute(
                f"""
                {_MOGI_RECORD_SELECT}
                WHERE user_id = ?
                  AND status IN ('ACTIVE', 'COMPLETED', 'PARTIAL')
                ORDER BY id DESC
                """,
                (str(user_id),),
            ).fetchall()
            placements: dict[int, list[int]] = {}
            for row in conn.execute(
                """
                SELECT race_entries.mogi_id AS mogi_id, race_entries.placement AS placement
                FROM race_entries
                JOIN mogis ON mogis.id = race_entries.mogi_id
                WHERE mogis.user_id = ?
                  AND mogis.status IN ('ACTIVE', 'COMPLETED', 'PARTIAL')
                ORDER BY race_entries.mogi_id, race_entries.race_number
                """,
                (str(user_id),),
            ):
                placements.setdefault(int(row["mogi_id"]), []).append(int(row["placement"]))

        return [
            MogiSummary(
                mogi_id=int(row["id"]),
                gamemode=int(row["gamemode"]),
                status=row["status"],
                created_at=row["created_at"],
                placements=tuple(placements.get(int(row["id"]), [])),
            )
            for row in mogis
        ]

    # --- Everyone together. Only the admin page may use the get_all_... ones ---

    def get_status_counts(self) -> tuple[int, int]:
        """Completed mogis across all users, and how many users have tracked a mogi."""
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(CASE WHEN status = 'COMPLETED' THEN 1 END) AS mogis,
                    COUNT(DISTINCT user_id) AS users
                FROM mogis
                """
            ).fetchone()

        return int(row["mogis"]), int(row["users"])

    # The queries below cover every user. Only the admin page may use them.

    def get_all_users(self) -> list[dict[str, Any]]:
        """Everyone who has tracked a mogi: how many they completed, and when their first and last started."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT user_id AS id, SUM(status = 'COMPLETED') AS completed,
                       MIN(created_at) AS first, MAX(created_at) AS last
                FROM mogis
                GROUP BY user_id
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def get_all_mogi_starts(self) -> list[dict[str, Any]]:
        """When each completed mogi started, and who played it."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT created_at AS start, user_id AS user FROM mogis WHERE status = 'COMPLETED' ORDER BY created_at"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_command_usage(self) -> list[list[Any]]:
        """[UTC day, command, user, uses, failed, last used] for each day, command and user."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT substr(used_at, 1, 10), command, user_id, COUNT(*), SUM(ok = 0), MAX(used_at)
                FROM command_usage
                GROUP BY 1, 2, 3
                ORDER BY 1
                """
            ).fetchall()
        return [list(row) for row in rows]

    def get_all_errors(self) -> list[dict[str, Any]]:
        """The latest errors from the last ERROR_KEEP_DAYS, newest first."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=ERROR_KEEP_DAYS)
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT source, message, details, user_id AS user, times, last_at AS last
                FROM error_log
                WHERE last_at >= ?
                ORDER BY last_at DESC, id DESC
                LIMIT ?
                """,
                (cutoff.isoformat(), ERRORS_SHOWN),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_all_track_totals(self) -> dict[str, Any]:
        """Races in completed and partial mogis, as /track_stats counts them, but for everyone.

        rows: [UTC month the mogi started, gamemode, abbr, user, races, placement total, points total, wins]
        courses: {abbr: [full name, kind]}
        """
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT substr(mogis.created_at, 1, 7), mogis.gamemode, race_entries.track_abbr,
                       mogis.user_id, race_entries.placement, COUNT(*)
                FROM race_entries
                JOIN mogis ON mogis.id = race_entries.mogi_id
                WHERE mogis.status IN ('COMPLETED', 'PARTIAL')
                GROUP BY 1, 2, 3, 4, 5
                """
            ).fetchall()
            courses = {
                row["abbr"]: [row["full_name"], row["kind"]]
                for row in conn.execute("SELECT abbr, full_name, kind FROM tracks")
            }
        totals: dict[tuple[Any, ...], list[int]] = {}
        for month, gamemode, abbr, user, placement, count in rows:
            entry = totals.setdefault((month, gamemode, abbr, user), [0, 0, 0, 0])
            entry[0] += count
            entry[1] += placement * count
            entry[2] += placement_points(gamemode, placement) * count
            entry[3] += count if placement == 1 else 0
        return {"rows": [[*key, *entry] for key, entry in sorted(totals.items())], "courses": courses}


# --- Helpers ---

def _delete_race(conn: sqlite3.Connection, mogi_id: int, race_number: int) -> bool:
    """Delete a race and move the ones after it up. The team scores still have its points, so they go too: the Auto mode
    page sends new ones."""
    deleted = conn.execute(
        "DELETE FROM race_entries WHERE mogi_id = ? AND race_number = ?", (mogi_id, race_number)
    ).rowcount
    if deleted == 0:
        return False
    conn.execute(
        "UPDATE race_entries SET race_number = race_number - 1 WHERE mogi_id = ? AND race_number > ?", (mogi_id, race_number)
    )
    conn.execute("DELETE FROM team_scores WHERE mogi_id = ?", (mogi_id,))
    return True


def _race_entry(row: sqlite3.Row) -> RaceEntry:
    return RaceEntry(
        race_number=row["race_number"],
        track_abbr=row["track_abbr"],
        track_name=row["track_name"],
        placement=row["placement"],
        entry_id=row["id"],
    )


def _mogi_record(row: sqlite3.Row | None) -> MogiRecord | None:
    if row is None:
        return None
    return MogiRecord(
        mogi_id=row["id"],
        gamemode=row["gamemode"],
        status=row["status"],
        created_at=row["created_at"],
        stopped_at=row["stopped_at"],
    )


def _entry_at(conn: sqlite3.Connection, mogi_id: int, race_number: int) -> RaceEntry:
    return _race_entry(
        conn.execute(_RACE_ENTRY_SELECT + "AND race_entries.race_number = ?", (mogi_id, race_number)).fetchone()
    )


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode(errors="replace")).hexdigest()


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


def _active_mogi_row(conn: sqlite3.Connection, user_id: int) -> sqlite3.Row | None:
    """The user's active mogi (id, gamemode), if any. There is at most one per user."""
    return conn.execute(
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


def generated_aliases() -> dict[str, str]:
    """Every track's abbreviation and full name, normalised, mapped to its abbreviation.
    tests/test_database.py checks that no two tracks share a key."""
    aliases: dict[str, str] = {}
    for abbr, full_name in TRACK_SEED:
        for key in (normalize_key(abbr), normalize_key(full_name)):
            if key:
                aliases.setdefault(key, abbr)
    return aliases


def normalize_key(value: str) -> str:
    """Uppercase letters and digits only, the form stored in track_aliases ("rMC1" -> "RMC1")."""
    return re.sub(r"[^A-Z0-9]", "", value.upper())

from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from bot import MogiTrackerBot
from mogi_tracker.dashboard import build_overview
from mogi_tracker.database import Database, TrackPlacement
from mogi_tracker.practice import find_practice_tracks

USER = 42


def races(track: str, placement: int, count: int) -> list[TrackPlacement]:
    return [TrackPlacement(track, track, placement)] * count


def test_tracks_raced_often_can_outrank_worse_ones() -> None:
    # 20 x 15 + 20 x 7 + 3 x 1 points over 43 races: 10.3 on average.
    found = find_practice_tracks(races("CC", 1, 20) + races("RR", 6, 20) + races("BC", 12, 3), 12, 5)

    average = (20 * 15 + 20 * 7 + 3 * 1) / 43
    assert found.average_points == average
    assert [track.track_abbr for track in found.tracks] == ["RR", "BC"]
    assert abs(found.tracks[0].points_lost - 20 * (average - 7)) < 1e-9
    assert found.tracks[0].average_placement == 6


def test_leaves_out_rarely_raced_tracks_and_respects_the_limit() -> None:
    results = races("CC", 1, 20) + races("RR", 12, 2) + races("BC", 10, 3) + races("AH", 11, 3)

    assert [track.track_abbr for track in find_practice_tracks(results, 12, 5).tracks] == ["AH", "BC"]
    assert [track.track_abbr for track in find_practice_tracks(results, 12, 1).tracks] == ["AH"]
    assert find_practice_tracks([], 12, 5).tracks == []
    assert find_practice_tracks(races("CC", 4, 9), 12, 5).tracks == []


def build_db(tmp_path: Path) -> Database:
    db = Database(str(tmp_path / "practice.db"))
    db.initialize()
    return db


def play(db: Database, results: list[tuple[str, int]], user: int = USER) -> None:
    mogi_id, _ = db.create_mogi_or_get_active(0, user, 12)
    for track, placement in results:
        db.add_race_entry(mogi_id, track, placement)
    db.stop_mogi(mogi_id)


def test_dashboard_counts_partial_mogis_but_not_routes_or_other_users(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    play(db, [("FO", 1)] * 6 + [("WS→rKTB", 12)] * 6)
    play(db, [("RR", 12)] * 3)
    play(db, [("BC", 12)] * 12, user=99)

    practice = build_overview(db, USER, 12, None)["practice"]

    assert practice["average_points"] == (6 * 15 + 3) / 9
    assert [(track["abbr"], track["races"], track["points"]) for track in practice["tracks"]] == [("RR", 3, 1)]
    assert practice["days"] == 60
    assert build_overview(db, USER, 12, "2020-01")["practice"] == {
        "days": None, "average_points": None, "tracks": []
    }


def test_practice_command(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    bot = MogiTrackerBot(db, None)
    bot.register_commands()
    command = bot.tree.get_command("practice")

    def reply() -> AsyncMock:
        interaction = MagicMock()
        interaction.user.id = USER
        interaction.response.send_message = AsyncMock()
        asyncio.run(command.callback(interaction, 12))
        return interaction.response.send_message

    empty = reply()
    assert empty.await_args.kwargs["ephemeral"] and "at least 3 races in the last 60 days" in empty.await_args.args[0]

    play(db, [("FO", 1)] * 9 + [("RR", 12)] * 3)
    # A bad track from longer ago no longer counts.
    play(db, [("BC", 12)] * 12)
    old = (datetime.now(timezone.utc) - timedelta(days=61)).isoformat()
    with sqlite3.connect(db.db_path) as conn:
        conn.execute("UPDATE mogis SET created_at = ? WHERE id = (SELECT MAX(id) FROM mogis)", (old,))
    embed = reply().await_args.kwargs["embed"]
    # 11.5 points per race on average, 1 per race on RR.
    assert embed.description == "**1. Rainbow Road** · 32 pts lost\n12.0 avg place · 3 races"
    assert embed.footer.text == "Last 60 days · points lost compared with your average of 11.5 per race"

"""Which tracks cost the user the most points, for /practice and the dashboard's "Practise these" panel."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from mogi_tracker.database import TrackPlacement
from mogi_tracker.points import placement_points

# A track raced once or twice says little.
MIN_PRACTICE_RACES = 3
# Older races would keep listing tracks the user has since got better at.
PRACTICE_DAYS = 60


@dataclass(frozen=True)
class PracticeTrack:
    """One track and how many points it's costing the user."""

    track_abbr: str
    track_name: str
    races: int
    average_placement: float
    average_points: float
    # Races x how far the points per race here fall below the user's average over all tracks.
    points_lost: float


@dataclass(frozen=True)
class Practice:
    """The tracks to practise, and the average they're compared with."""

    # Points per race over every track, None without any races.
    average_points: float | None
    # Most points lost first.
    tracks: list[PracticeTrack]


def practice_since() -> str:
    """The UTC timestamp PRACTICE_DAYS ago, for get_track_placements_for_user."""
    return (datetime.now(timezone.utc) - timedelta(days=PRACTICE_DAYS)).isoformat()


def find_practice_tracks(races: Sequence[TrackPlacement], gamemode: int, limit: int) -> Practice:
    """The `limit` tracks where the user loses the most points, compared with their own average."""
    if not races:
        return Practice(None, [])
    average = sum(placement_points(gamemode, race.placement) for race in races) / len(races)

    by_track: dict[tuple[str, str], list[int]] = {}
    for race in races:
        by_track.setdefault((race.track_abbr, race.track_name), []).append(race.placement)

    tracks = []
    for (abbr, name), placements in by_track.items():
        count = len(placements)
        track_average = sum(placement_points(gamemode, place) for place in placements) / count
        lost = count * (average - track_average)
        # Anything less would show as "0 pts lost".
        if count >= MIN_PRACTICE_RACES and round(lost) >= 1:
            tracks.append(PracticeTrack(abbr, name, count, sum(placements) / count, track_average, lost))
    tracks.sort(key=lambda track: (-track.points_lost, track.track_abbr))
    return Practice(average, tracks[:limit])

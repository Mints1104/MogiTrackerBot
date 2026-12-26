"""Rankings for /leaderboard, and the side-by-side numbers for /compare."""
from __future__ import annotations

from collections.abc import Container
from dataclasses import dataclass

from mogi_tracker.database import MogiStatsRow, TrackStatsRow

LEADERBOARD_DAYS = 30
MIN_LEADERBOARD_MOGIS = 5
MIN_COMPARE_RACES = 3


@dataclass(frozen=True)
class Standing:
    """One player's place on the leaderboard."""

    rank: int
    user_id: int
    average_points: float
    mogis: int


@dataclass(frozen=True)
class PlayerSummary:
    """One player's side of /compare."""

    average_points: float
    average_placement: float
    best_points: int
    mogis: int
    # Oldest first.
    recent_points: list[int]


@dataclass(frozen=True)
class TrackGap:
    """A track both players have raced, with each one's average placement."""

    track_abbr: str
    first_average: float
    second_average: float


def enough_mogis(scores: dict[int, list[int]]) -> list[int]:
    """The players with enough mogis to be ranked."""
    return [user_id for user_id, points in scores.items() if len(points) >= MIN_LEADERBOARD_MOGIS]


def rank_players(scores: dict[int, list[int]], present: Container[int]) -> list[Standing]:
    """Rank the players still in the server by average score. Equal averages go to whoever played more."""
    ranked = sorted(
        (-sum(scores[user_id]) / len(scores[user_id]), -len(scores[user_id]), user_id)
        for user_id in enough_mogis(scores)
        if user_id in present
    )
    return [
        Standing(rank, user_id, -average, -mogis)
        for rank, (average, mogis, user_id) in enumerate(ranked, start=1)
    ]


def summarise_player(mogis: list[MogiStatsRow], recent: int) -> PlayerSummary:
    """`mogis` is oldest first, and not empty."""
    points = [mogi.total_points for mogi in mogis]
    races = sum(mogi.races for mogi in mogis)
    return PlayerSummary(
        average_points=sum(points) / len(points),
        average_placement=sum(mogi.average_placement * mogi.races for mogi in mogis) / races,
        best_points=max(points),
        mogis=len(mogis),
        recent_points=points[-recent:],
    )


def compare_tracks(
    first: list[TrackStatsRow], second: list[TrackStatsRow], limit: int
) -> tuple[list[TrackGap], list[TrackGap]]:
    """The tracks where the first player is ahead, then where the second is, biggest gap first."""
    theirs = {track.track_abbr: track for track in second if track.races >= MIN_COMPARE_RACES}
    gaps = [
        TrackGap(track.track_abbr, track.average_placement, theirs[track.track_abbr].average_placement)
        for track in first
        if track.races >= MIN_COMPARE_RACES and track.track_abbr in theirs
    ]
    gaps.sort(key=lambda gap: (-abs(gap.first_average - gap.second_average), gap.track_abbr))
    first_ahead = [gap for gap in gaps if gap.first_average < gap.second_average]
    second_ahead = [gap for gap in gaps if gap.first_average > gap.second_average]
    return first_ahead[:limit], second_ahead[:limit]

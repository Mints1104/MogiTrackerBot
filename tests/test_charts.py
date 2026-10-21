from __future__ import annotations

from mogi_tracker.charts import (
    max_mogi_points,
    placement_ticks,
    render_mogi_history_chart,
    render_track_history_chart,
    rolling_average,
)


def test_rolling_average_uses_shorter_window_at_start() -> None:
    assert rolling_average([2, 4, 6, 8], window=3) == [2.0, 3.0, 4.0, 6.0]


def test_placement_ticks_are_every_place_for_12p_and_sparse_for_24p() -> None:
    assert placement_ticks(12) == list(range(1, 13))
    assert placement_ticks(24) == [1, 4, 8, 12, 16, 20, 24]


def test_render_track_history_chart_returns_png_bytes() -> None:
    png = render_track_history_chart([3, 7, 1, 12, 5, 2], "rMC1 — Mario Circuit 1 (12p)", 12)

    assert png.startswith(b"\x89PNG\r\n\x1a\n")


def test_render_track_history_chart_handles_single_race() -> None:
    png = render_track_history_chart([4], "FO — Faraway Oasis (24p)", 24)

    assert png.startswith(b"\x89PNG\r\n\x1a\n")


def test_max_mogi_points_is_twelve_first_places() -> None:
    assert max_mogi_points(12) == 180
    assert max_mogi_points(24) == 180


def test_render_mogi_history_chart_returns_png_bytes() -> None:
    png = render_mogi_history_chart([80, 95, 72, 110], "Mogi History (12p)", 12)

    assert png.startswith(b"\x89PNG\r\n\x1a\n")


def test_render_mogi_history_chart_handles_single_mogi() -> None:
    png = render_mogi_history_chart([64], "Mogi History (24p)", 24)

    assert png.startswith(b"\x89PNG\r\n\x1a\n")

from __future__ import annotations

import pytest

from mogi_tracker.points import POINTS_BY_GAMEMODE, placement_points, total_points


@pytest.mark.parametrize(("gamemode", "race_total"), [(12, 82), (24, 144)])
def test_points_tables_cover_every_placement(gamemode: int, race_total: int) -> None:
    table = POINTS_BY_GAMEMODE[gamemode]

    assert len(table) == gamemode
    assert sum(table) == race_total
    assert list(table) == sorted(table, reverse=True)


def test_placement_points_differs_by_gamemode() -> None:
    assert placement_points(12, 1) == 15
    assert placement_points(24, 1) == 15
    assert placement_points(12, 5) == 8
    assert placement_points(24, 5) == 9
    assert placement_points(12, 12) == 1
    assert placement_points(24, 12) == 6
    assert placement_points(24, 24) == 1


def test_total_points_sums_placements() -> None:
    assert total_points(12, [1] * 12) == 180
    assert total_points(24, [1, 2, 24]) == 28
    assert total_points(12, []) == 0


@pytest.mark.parametrize(("gamemode", "placement"), [(12, 0), (12, 13), (24, 25)])
def test_placement_points_rejects_out_of_range(gamemode: int, placement: int) -> None:
    with pytest.raises(ValueError):
        placement_points(gamemode, placement)

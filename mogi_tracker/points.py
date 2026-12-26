"""How many points each placement gives. Points are worked out from these tables every time, never saved."""
from __future__ import annotations

# Mario Kart World race points by finishing position, indexed by placement - 1.
# 24p is the in-game Grand Prix/VS table (mariowiki.com/Mario_Kart_World);
# 12p rooms use the classic 12-place table.
POINTS_BY_GAMEMODE: dict[int, tuple[int, ...]] = {
    12: (15, 12, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1),
    24: (15, 12, 10, 9, 9, 8, 8, 7, 7, 6, 6, 6, 5, 5, 5, 4, 4, 4, 3, 3, 3, 2, 2, 1),
}


def placement_points(gamemode: int, placement: int) -> int:
    """The points for one race."""
    table = POINTS_BY_GAMEMODE[gamemode]
    if placement < 1 or placement > len(table):
        raise ValueError(f"Placement {placement} is out of range for {gamemode}p.")
    return table[placement - 1]


def total_points(gamemode: int, placements: list[int]) -> int:
    """The points for several races together."""
    return sum(placement_points(gamemode, placement) for placement in placements)

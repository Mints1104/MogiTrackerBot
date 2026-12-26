"""Draws the /track_history and /mogi_history charts, as PNG images."""
from __future__ import annotations

import io
from collections.abc import Sequence

from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator

from mogi_tracker.database import MAX_MOGI_RACES
from mogi_tracker.points import POINTS_BY_GAMEMODE

ROLLING_WINDOW = 5

BACKGROUND = "#2b2d31"
FOREGROUND = "#dbdee1"
GRID = "#3f4147"
POINT = "#5865f2"
ROLLING_LINE = "#f0b232"
OVERALL_LINE = "#949ba4"


def rolling_average(values: Sequence[float], window: int) -> list[float]:
    """The average of each value and the ones just before it, up to `window` of them."""
    averages: list[float] = []
    for index in range(len(values)):
        chunk = values[max(0, index - window + 1) : index + 1]
        averages.append(sum(chunk) / len(chunk))
    return averages


def placement_ticks(gamemode: int) -> list[int]:
    if gamemode <= 12:
        return list(range(1, gamemode + 1))
    return [1, *range(4, gamemode + 1, 4)]


def max_mogi_points(gamemode: int) -> int:
    return POINTS_BY_GAMEMODE[gamemode][0] * MAX_MOGI_RACES


def render_track_history_chart(placements: list[int], title: str, gamemode: int) -> bytes:
    """Every placement on one track, oldest first. 1st is at the top."""
    fig = _new_figure(figsize=(8, 4.5))
    ax = fig.subplots()

    _plot_history(ax, placements, "Race", "race", "{:.2f}")
    _set_placement_axis(ax, gamemode)
    _style_axes(ax, "Placement")
    ax.set_title(title, color=FOREGROUND, fontsize=13, pad=12)
    ax.set_xlabel("Races played (oldest → newest)", color=FOREGROUND)

    return _to_png(fig)


def render_mogi_history_chart(points: list[int], title: str, gamemode: int) -> bytes:
    """The score of every mogi, oldest first."""
    fig = _new_figure(figsize=(8, 4.5))
    ax = fig.subplots()

    _plot_history(ax, points, "Mogi", "mogi", "{:.1f}")
    # Points: higher is better, so unlike placement the axis runs the normal way up.
    ax.set_ylim(0, max_mogi_points(gamemode) + 5)
    _style_axes(ax, "Points")
    ax.set_title(title, color=FOREGROUND, fontsize=13, pad=12)
    ax.set_xlabel("Mogis played (oldest → newest)", color=FOREGROUND)

    return _to_png(fig)


def _new_figure(figsize: tuple[float, float]) -> Figure:
    return Figure(figsize=figsize, dpi=120, facecolor=BACKGROUND)


def _plot_history(
    ax: Axes,
    values: Sequence[float],
    point_label: str,
    unit: str,
    value_format: str,
) -> None:
    """Draw what both charts share: a dot per value, the recent average and the overall average."""
    xs = list(range(1, len(values) + 1))
    overall = sum(values) / len(values)

    ax.scatter(xs, values, s=28, color=POINT, alpha=0.75, label=point_label, zorder=3)
    if len(values) >= 2:
        ax.plot(
            xs,
            rolling_average(values, ROLLING_WINDOW),
            color=ROLLING_LINE,
            linewidth=2.2,
            label=f"{ROLLING_WINDOW}-{unit} average",
            zorder=4,
        )
    ax.axhline(
        overall,
        color=OVERALL_LINE,
        linestyle="--",
        linewidth=1.2,
        label=f"Overall average ({value_format.format(overall)})",
        zorder=2,
    )
    ax.set_xlim(0.5, len(xs) + 0.5)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))


def _set_placement_axis(ax: Axes, gamemode: int) -> None:
    # Inverted so 1st place sits at the top of the chart.
    ax.set_ylim(gamemode + 0.5, 0.5)
    ax.set_yticks(placement_ticks(gamemode))


def _style_axes(ax: Axes, ylabel: str) -> None:
    ax.set_facecolor(BACKGROUND)
    ax.set_ylabel(ylabel, color=FOREGROUND)
    ax.tick_params(colors=FOREGROUND)
    ax.grid(color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for spine in ax.spines.values():
        spine.set_color(GRID)
    ax.legend(loc="best", facecolor=BACKGROUND, edgecolor=GRID, labelcolor=FOREGROUND)


def _to_png(fig: Figure) -> bytes:
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", facecolor=BACKGROUND, bbox_inches="tight")
    return buffer.getvalue()

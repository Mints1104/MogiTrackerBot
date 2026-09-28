from __future__ import annotations

import io

from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator

ROLLING_WINDOW = 5

BACKGROUND = "#2b2d31"
FOREGROUND = "#dbdee1"
GRID = "#3f4147"
POINT = "#5865f2"
ROLLING_LINE = "#f0b232"
OVERALL_LINE = "#949ba4"


def rolling_average(values: list[int], window: int) -> list[float]:
    averages: list[float] = []
    for index in range(len(values)):
        chunk = values[max(0, index - window + 1) : index + 1]
        averages.append(sum(chunk) / len(chunk))
    return averages


def placement_ticks(gamemode: int) -> list[int]:
    if gamemode <= 12:
        return list(range(1, gamemode + 1))
    return [1, *range(4, gamemode + 1, 4)]


def render_track_history_chart(placements: list[int], title: str, gamemode: int) -> bytes:
    races = list(range(1, len(placements) + 1))
    overall = sum(placements) / len(placements)

    fig = Figure(figsize=(8, 4.5), dpi=120, facecolor=BACKGROUND)
    ax = fig.subplots()
    ax.set_facecolor(BACKGROUND)

    ax.scatter(races, placements, s=28, color=POINT, alpha=0.75, label="Race", zorder=3)
    if len(placements) >= 2:
        ax.plot(
            races,
            rolling_average(placements, ROLLING_WINDOW),
            color=ROLLING_LINE,
            linewidth=2.2,
            label=f"{ROLLING_WINDOW}-race average",
            zorder=4,
        )
    ax.axhline(
        overall,
        color=OVERALL_LINE,
        linestyle="--",
        linewidth=1.2,
        label=f"Overall average ({overall:.2f})",
        zorder=2,
    )

    # Inverted so 1st place sits at the top of the chart.
    ax.set_ylim(gamemode + 0.5, 0.5)
    ax.set_yticks(placement_ticks(gamemode))
    ax.set_xlim(0.5, len(races) + 0.5)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))

    ax.set_title(title, color=FOREGROUND, fontsize=13, pad=12)
    ax.set_xlabel("Races played (oldest → newest)", color=FOREGROUND)
    ax.set_ylabel("Placement", color=FOREGROUND)
    ax.tick_params(colors=FOREGROUND)
    ax.grid(color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for spine in ax.spines.values():
        spine.set_color(GRID)

    ax.legend(loc="best", facecolor=BACKGROUND, edgecolor=GRID, labelcolor=FOREGROUND)

    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", facecolor=BACKGROUND, bbox_inches="tight")
    return buffer.getvalue()

"""The recap card: an image of one completed mogi, posted when it finishes and from /view_mogi."""
from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone, tzinfo

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties, findfont, get_font
from matplotlib.lines import Line2D

from mogi_tracker.database import STATUS_COMPLETED, Database, RaceEntry
from mogi_tracker.points import total_points

WIDTH, HEIGHT, DPI = 1200, 675, 150
# matplotlib's own font, so the card looks the same on every machine.
FONT = "DejaVu Sans"
MAX_NAME_LENGTH = 28
# Pixels, so a wide name stops short of the date.
MAX_NAME_WIDTH = 760
ROWS_PER_COLUMN = 6

BACKGROUND = "#1b1e25"
TEXT = "#eef0f4"
MUTED = "#a4abb8"
LINE = "#343944"
GOOD = "#4ade80"
BAD = "#f87171"
WIN = "#f5c542"


@dataclass(frozen=True)
class Recap:
    """Everything shown on a recap card."""

    gamemode: int
    date: str
    races: tuple[RaceEntry, ...]
    # The average score of the user's other completed mogis in this gamemode, None if there are none.
    usual_points: float | None

    @property
    def placements(self) -> list[int]:
        return [race.placement for race in self.races]

    @property
    def points(self) -> int:
        return total_points(self.gamemode, self.placements)


def build_recap(db: Database, user_id: int, mogi_id: int, tz: tzinfo = timezone.utc) -> Recap | None:
    """What the card shows, or None unless this is one of the user's completed mogis."""
    mogi = db.get_mogi_for_user(0, user_id, mogi_id)
    if mogi is None or mogi.status != STATUS_COMPLETED:
        return None
    others = [
        item.total_points
        for item in db.get_mogi_stats_for_user(0, user_id, mogi.gamemode)
        if item.mogi_id != mogi_id
    ]
    started = datetime.fromisoformat(mogi.created_at).astimezone(tz)
    return Recap(
        gamemode=mogi.gamemode,
        date=f"{started.day} {started:%b %Y}",
        races=tuple(db.list_entries(mogi_id)),
        usual_points=sum(others) / len(others) if others else None,
    )


def comparison(recap: Recap) -> tuple[str, str] | None:
    """How the score compares with the user's usual one, as (text, colour)."""
    if recap.usual_points is None:
        return None
    difference = round(recap.points - recap.usual_points)
    if difference > 0:
        return f"▲ {difference} above your average", GOOD
    if difference < 0:
        return f"▼ {-difference} below your average", BAD
    return "Level with your average", MUTED


def printable_name(names: Sequence[str]) -> str:
    """The first name with anything the card's font can draw, without the characters it can't (emoji,
    Japanese...), which would show as empty boxes."""
    font = get_font(findfont(FontProperties(family=FONT)))
    for name in names:
        drawn = "".join(char for char in name if char.isprintable() and font.get_char_index(ord(char)))
        drawn = " ".join(drawn.split())
        if any(char.isalnum() for char in drawn):
            return drawn if len(drawn) <= MAX_NAME_LENGTH else drawn[: MAX_NAME_LENGTH - 1] + "…"
    return "Player"


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return str(n) + {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def render_recap_card(recap: Recap, names: Sequence[str]) -> bytes:
    """The card as a PNG. `names` are the player's names in order of preference."""
    fig = Figure(figsize=(WIDTH / DPI, HEIGHT / DPI), dpi=DPI, facecolor=BACKGROUND)
    renderer = FigureCanvasAgg(fig).get_renderer()

    def text(x: float, y: float, value: str, size: float, color: str = TEXT, bold: bool = False, right: bool = False):
        """Writes `value` with its baseline at y pixels from the top; `size` is in pixels too."""
        return fig.text(
            x / WIDTH, 1 - y / HEIGHT, value,
            fontsize=size * 72 / DPI, color=color, family=FONT, weight="bold" if bold else "normal",
            ha="right" if right else "left", va="baseline",
            # Otherwise a name with two $ signs would be drawn as a formula.
            parse_math=False,
        )

    def width(drawn) -> float:
        return drawn.get_window_extent(renderer).width

    name = text(50, 82, printable_name(names), 36, bold=True)
    if width(name) > MAX_NAME_WIDTH:
        name.set_fontsize(name.get_fontsize() * MAX_NAME_WIDTH / width(name))
    text(1150, 82, f"{recap.gamemode}p mogi · {recap.date}", 24, MUTED, right=True)

    score = text(44, 270, str(recap.points), 150, bold=True)
    text(44 + width(score) + 28, 270, "pts", 40, MUTED)
    compared = comparison(recap)
    if compared is not None:
        text(50, 335, compared[0], 25, compared[1])

    placements = recap.placements
    wins = placements.count(1)
    podiums = sum(1 for place in placements if place <= 3)
    facts = [
        (50, f"{sum(placements) / len(placements):.2f}", "avg place"),
        (215, str(wins), "win" if wins == 1 else "wins"),
        (325, str(podiums), "top 3" if podiums == 1 else "top 3s"),
    ]
    for x, value, label in facts:
        text(x, 430, value, 40, bold=True)
        text(x, 465, label, 21, MUTED)

    for index, race in enumerate(recap.races):
        column, row = divmod(index, ROWS_PER_COLUMN)
        left, y = 510 + column * 345, 170 + row * 66
        won = race.placement == 1
        text(left, y, str(race.race_number), 24, MUTED)
        text(left + 45, y, race.track_abbr, 25, WIN if won else TEXT)
        text(left + 295, y, ordinal(race.placement), 25, WIN if won else TEXT, bold=True, right=True)
        line_y = 1 - (y + 22) / HEIGHT
        fig.add_artist(Line2D([left / WIDTH, (left + 295) / WIDTH], [line_y, line_y], color=LINE, linewidth=0.8))

    text(1150, 630, "mogitracker.com", 22, MUTED, right=True)

    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", facecolor=BACKGROUND)
    return buffer.getvalue()

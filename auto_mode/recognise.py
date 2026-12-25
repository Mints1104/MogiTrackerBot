"""Reads the track and the player's place from pictures of Mario Kart World (as 1280x720 RGB arrays)."""

from __future__ import annotations

import colorsys
import difflib
import re
from dataclasses import dataclass
from typing import Iterable

import numpy as np
from PIL import Image, ImageOps

FRAME_SIZE = (1280, 720)

# The results list: where its first row is, and the gap between rows.
FIRST_ROW_Y = 52
ROW_HEIGHT = 51.4
# A strip across the list that's right of every name and left of the "+N" points.
ROW_STRIP = (slice(20, 700), slice(1090, 1150))
# How far, in rows, the yellow bar may be from a row's exact spot. Anything further is the list still moving, or
# something else that's yellow, such as the big place number shown while racing.
ROW_TOLERANCE = 0.12

# In team events every row has its team's colour, so yellow can be a whole team. The player's row is the only one with
# its name and total in white. These are where the names, the plain part of each row and the totals are.
NAME_COLUMNS = slice(850, 1006)
PLAIN_COLUMNS = slice(1050, 1084)
TOTAL_COLUMNS = slice(1172, 1214)
# The hues of the red, yellow, green and blue rows, in degrees. Red goes past 360 and starts again at 0.
TEAM_HUES = {"Red": (350, 374), "Yellow": (30, 52), "Green": (150, 175), "Blue": (208, 232)}
# The fewest rows that count as a team event's results. Players who left have no row.
TEAM_ROWS_NEEDED = 8
# The fewest rows with a white total around the player's yellow one. A handrail can be just as yellow in the same spot, but
# at most 3 rows have looked like that during a race. Results had 10 or more.
SCORES_NEEDED = 5

# Where the top of the map's label can be. It's higher for Rainbow Road, whose icon is very tall.
LABEL_TOPS = (236, 212)
LABEL_HEIGHT = 28

# The game writes "SNES" before these, which the bot's names leave out.
SNES_COURSES = ("Vanilla Lake", "Ghost Valley", "Choco Island", "Mario Circuit", "Koopa Beach")


def find_place(frame: np.ndarray, team_colours: bool = True) -> int | None:
    """The player's place on a results screen, or None if this isn't one. `team_colours` is whether this could be an
    event with the game's own teams."""
    return (_find_team_place(frame) if team_colours else None) or _find_yellow_place(frame)


def _find_team_place(frame: np.ndarray) -> int | None:
    """The place of the only row with white text, when the rows have team colours. Without teams everyone's text is
    white, so this finds nothing."""
    own = []
    colours = []
    named = 0
    for place in range(1, 13):
        middle = round(FIRST_ROW_Y + ROW_HEIGHT * (place - 1))
        row = frame[middle - 10 : middle + 11]
        colour = _team_colour(row[:, PLAIN_COLUMNS])
        if colour is None:
            continue  # nobody in this row, or something bright behind it
        colours.append(colour)
        named += _has_dark_letters(row[:, NAME_COLUMNS])
        if _white_share(row[:, TOTAL_COLUMNS]) > 0.04 and _white_share(row[:, NAME_COLUMNS]) > 0.015:
            own.append(place)
    # A plain wall can look like rows of one colour, with the mini-map as the white text. It has no second team, and
    # no other names.
    if len(own) != 1 or len(colours) < TEAM_ROWS_NEEDED or len(set(colours)) < 2 or named < TEAM_ROWS_NEEDED - 2:
        return None
    return own[0]


def _has_dark_letters(area: np.ndarray) -> bool:
    brightness = area.astype(float).mean(axis=2)
    return 0.01 < float((brightness < np.median(brightness) * 0.8).mean()) < 0.6


def _team_colour(area: np.ndarray) -> str | None:
    """Which team's colour this is, if it's one flat colour. Colourful scenery during a race is rarely either."""
    if area.std(axis=(0, 1)).max() > 20:
        return None
    red, green, blue = np.median(area.reshape(-1, 3), axis=0) / 255
    hue, saturation, _ = colorsys.rgb_to_hsv(red, green, blue)
    if saturation <= 0.5:
        return None
    degrees = hue * 360
    for name, (low, high) in TEAM_HUES.items():
        if low <= degrees <= high or low <= degrees + 360 <= high:
            return name
    return None


def _white_share(area: np.ndarray) -> float:
    return float((area.min(axis=2) > 200).mean())


@dataclass(frozen=True)
class ResultsRow:
    # The name's letters, from 0 (background) to 1, in the same spot whatever the row's colours are.
    name: np.ndarray
    # The team's colour, or None if the row doesn't have one.
    colour: str | None


def read_rows(frame: np.ndarray) -> list[ResultsRow]:
    """The 12 rows of a results screen, from 1st to 12th. Rows without a player have whatever is behind them."""
    rows = []
    for place in range(1, 13):
        middle = round(FIRST_ROW_Y + ROW_HEIGHT * (place - 1))
        row = frame[middle - 16 : middle + 17]
        name = row[:, NAME_COLUMNS].astype(float)
        if _white_share(row[6:27, NAME_COLUMNS]) > 0.015:
            letters = (name.min(axis=2) - 150) / 80
        else:  # dark letters on a team's colour
            brightness = name.mean(axis=2)
            plain = max(float(np.median(brightness)), 1.0)
            letters = (plain - brightness) / (plain * 0.4) - 0.2
        rows.append(ResultsRow(np.clip(letters, 0, 1), _team_colour(row[6:27, PLAIN_COLUMNS])))
    return rows


def name_image(name: np.ndarray) -> Image.Image:
    """A name from `read_rows` as large black text on white."""
    text = Image.fromarray((255 - name * 255).astype(np.uint8))
    return ImageOps.expand(text.resize((text.width * 3, text.height * 3), Image.Resampling.BICUBIC), 40, 255)


def _find_yellow_place(frame: np.ndarray) -> int | None:
    """The place of the row highlighted in yellow, as it is without teams."""
    strip = frame[ROW_STRIP]
    yellow = (strip[..., 0] > 215) & (strip[..., 1] > 140) & (strip[..., 2] < 90)
    rows = np.where(yellow.mean(axis=1) > 0.8)[0]
    if not 28 <= len(rows) <= 60 or rows[-1] - rows[0] >= 60:
        return None
    centre = (int(rows[0]) + int(rows[-1])) / 2 + 20
    place = (centre - FIRST_ROW_Y) / ROW_HEIGHT + 1
    nearest = round(place)
    if not 1 <= nearest <= 12 or abs(place - nearest) >= ROW_TOLERANCE:
        return None
    return nearest if _scores_shown(frame) >= SCORES_NEEDED else None


def _scores_shown(frame: np.ndarray) -> int:
    """How many rows have a white total."""
    middles = [round(FIRST_ROW_Y + ROW_HEIGHT * row) for row in range(12)]
    return sum(0.03 < _white_share(frame[middle - 10 : middle + 11, TOTAL_COLUMNS]) < 0.5 for middle in middles)


def find_map_label(frame: np.ndarray) -> np.ndarray | None:
    """The part of the picture with the next track's name, if this looks like the map. A quick check, so it lets some
    other pictures through: reading the name settles it."""
    if frame[60:560, 20:690].mean() >= 80:  # the list of players is dark
        return None
    for top in LABEL_TOPS:
        middle = frame[top + 7 : top + 21, 965:1047].max(axis=2)
        if (middle < 60).mean() > 0.25 and 0.05 < (middle > 190).mean() < 0.6:
            return frame[top : top + LABEL_HEIGHT, 840:1172]
    return None


def label_image(label: np.ndarray) -> Image.Image:
    """The track's name as large black text on white, without the map around it, which is easiest to read."""
    brightness = label.max(axis=2)
    bar = (brightness < 60).mean(axis=0) > 0.3  # columns with the label's black background
    start = end = len(bar) // 2
    # Letters can hide the black for a few columns, so the bar only ends after a longer gap.
    while start > 0 and bar[max(0, start - 6) : start].any():
        start -= 1
    while end < len(bar) and bar[end : end + 6].any():
        end += 1
    if end - start > 40:
        brightness = brightness[:, start:end]
    text = Image.fromarray(np.clip((brightness.astype(float) - 90) * 2.3, 0, 255).astype(np.uint8))
    text = text.resize((text.width * 3, text.height * 3), Image.Resampling.BICUBIC)
    return ImageOps.expand(ImageOps.invert(text), 40, 255)


def match_track(text: str, names: Iterable[str]) -> str | None:
    """The track a label says, or None if it isn't clear. Letters may be misread ("Saley Saley Speedway"), but
    the number has to be right, since it's all that separates Ghost Valley 1 from Ghost Valley 3."""
    text = re.sub(r"(?<=\d)[ .!'|\])}-]+\w?$", "", text.strip().lower())  # specks read after the number
    snes = re.match(r"s\w?es\s", text)
    if snes:
        text = text[snes.end() :]
        text = re.sub(r"\s[filt|!]$", " 1", text)
    elif re.search(r"\s[^\d\s]$", text):
        return None  # a number that couldn't be read
    candidates = {
        name.lower(): name
        for name in names
        if _number(name) == _number(text) and (not snes or name.startswith(SNES_COURSES))
    }
    found = difflib.get_close_matches(text, candidates, 1, 0.7)
    return candidates[found[0]] if found else None


def _number(text: str) -> str:
    match = re.search(r"\d$", text)
    return match.group() if match else ""

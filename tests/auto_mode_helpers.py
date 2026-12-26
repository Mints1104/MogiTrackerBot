"""Made-up game pictures and names for the Auto mode page's tests, and running its scripts with Node.js."""
from __future__ import annotations

import base64
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from mogi_tracker.dashboard import AUTO_JS

NODE = shutil.which("node")
# Pictures cut from real mogis. They're Nintendo's and show players' names, so they're never committed.
SAMPLES = Path(__file__).parent / "samples"

PAIRS = ["Ann", "Abe", "Bob", "Bea", "Cat", "Cy", "Dan", "Dee", "Eve", "Ed", "Flo", "Fay"]
TEAM_COLOURS = {"red": (215, 50, 30), "blue": (30, 85, 215), "yellow": (232, 155, 25), "green": (30, 145, 110)}


def run_node(script: str, data: bytes = b"") -> Any:
    """What the script prints, as JSON. It can read `data` from stdin, and process.argv[1] is the scripts' folder."""
    done = subprocess.run(
        [NODE, "--input-type=module", "-e", script, AUTO_JS.as_uri() + "/"], input=data, capture_output=True, timeout=60
    )
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    return json.loads(done.stdout)


def rgba(frames: list[np.ndarray]) -> bytes:
    """The pictures one after another, as a canvas gives them."""
    return b"".join(np.dstack([frame, np.full(frame.shape[:2], 255, np.uint8)]).tobytes() for frame in frames)


@dataclass(frozen=True)
class ResultsRow:
    """A row of the results, as `readRows` in recognise.js gives it."""

    name: np.ndarray
    colour: str | None

    def as_json(self) -> dict[str, str | None]:
        return {"name": base64.b64encode(self.name.astype("<f4").tobytes()).decode(), "colour": self.colour}


EMPTY_ROW = ResultsRow(np.zeros((33, 156)), None)


class Names:
    """Made-up pictures of names, where the same first letter always looks the same."""

    def __init__(self) -> None:
        self._pictures: dict[str, np.ndarray] = {}

    def row(self, name: str, colour: str | None = None) -> ResultsRow:
        if name not in self._pictures:
            pattern = np.random.default_rng(len(self._pictures)).random((11, 52)) > 0.5
            pattern[:, :7] = np.random.default_rng(1000 + ord(name[0])).random((11, 7)) > 0.5
            pattern[:, 7] = False
            self._pictures[name] = np.kron(pattern, np.ones((3, 3))).astype(float)
        return ResultsRow(self._pictures[name], colour)


def add_totals(frame: np.ndarray, players: int = 12) -> None:
    for row in range(players):
        middle = round(52 + 51.4 * row)
        frame[middle - 7 : middle + 8, 1180:1200] = 255


def results_frame(place: float, players: int = 12) -> np.ndarray:
    frame = np.full((720, 1280, 3), 60, np.uint8)
    middle = 52 + 51.4 * (place - 1)
    frame[round(middle - 23) : round(middle + 23), 700:1230] = (250, 180, 20)
    add_totals(frame, players)
    return frame


def team_results_frame(place: int, team: str, players: int = 12) -> np.ndarray:
    """Every row in its team's colour, with dark text except in the player's own row."""
    frame = np.full((720, 1280, 3), 60, np.uint8)
    for row in range(1, players + 1):
        own = row == place
        colour = TEAM_COLOURS[team] if own else list(TEAM_COLOURS.values())[row % 4]
        middle = round(52 + 51.4 * (row - 1))
        frame[middle - 23 : middle + 23, 700:1230] = colour
        for left, right in ((852, 900), (1180, 1200)):  # the name and the total
            frame[middle - 7 : middle + 8, left:right] = 255 if own else [part // 2 for part in colour]
    return frame


def sample_frame(path: Path, x: int, y: int) -> np.ndarray:
    """A whole picture with a sample put back where it was cut from."""
    image = Image.new("RGB", (1280, 720), (40, 40, 40))
    image.paste(Image.open(path), (x, y))
    return np.asarray(image)

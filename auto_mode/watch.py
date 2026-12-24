"""Auto mode: watches Mario Kart World in OBS, shows each race it reads and, with a BOT_KEY, adds it to your mogi.

    .venv/Scripts/python.exe -m auto_mode.watch

Settings are in auto_mode/settings.env (see README.md in this folder).
"""

from __future__ import annotations

import asyncio
import os
import queue
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

import aiohttp
import numpy as np
from dotenv import dotenv_values
from PIL import Image

from auto_mode.obs import ObsError, ObsSource
from auto_mode.races import Race, RaceTracker
from auto_mode.recognise import ResultsRow, find_map_label, find_place, label_image, match_track, read_rows
from auto_mode.sender import DEFAULT_URL, Sender
from auto_mode.teams import TeamScores, format_name, ordinal, parse_format
from auto_mode.text_reader import TextReader
from mogi_tracker.database import TRACK_SEED

FOLDER = Path(__file__).parent
UNSURE_FOLDER = FOLDER / "unsure"
SECONDS_BETWEEN_PICTURES = 0.25
RACES_IN_MOGI = 12
# Names are read from this many pictures, as the race behind them shows through.
RESULTS_PICTURES = 3
TRACK_NAMES = [name for _, name, *_ in TRACK_SEED]
# Tracks the game calls something else in British English, and the bot's names for them.
UK_NAMES = {"Wario's Galleon": "Wario Shipyard"}


class Watcher:
    """Takes pictures one at a time and calls `show` with the text to print."""

    def __init__(
        self,
        read_text: Callable[[Image.Image], str],
        show: Callable[[str], None],
        send: Callable[[str, int, float, float], None] | None = None,
    ) -> None:
        """`send` gets each race that was fully read: its track, place, and when its map and result were seen."""
        self.tracker = RaceTracker()
        self.races: list[Race] = []
        self._read_text = read_text
        self._show = show
        self._send = send
        self._announced: str | None = None
        # The latest map picture whose name couldn't be matched, kept in case the race ends up without a track.
        self._unread_map: np.ndarray | None = None
        self.teams = TeamScores(read_text)
        # The latest race's results, while there are still pictures of them to collect.
        self._results: list[list[ResultsRow]] = []

    def look(self, frame: np.ndarray, at: float) -> None:
        label = find_map_label(frame)
        if label is not None:
            name = match_track(self._read_text(label_image(label)), [*TRACK_NAMES, *UK_NAMES])
            name = UK_NAMES.get(name, name)
            if name is None:
                self._unread_map = frame
            missed = self.tracker.see_map(at, name)
            if missed is not None:
                self._finish(missed, at)
            track = self.tracker.track
            if track is not None and track != self._announced:
                self._announced = track
                self._show(f"         {track}: racing...")
        place = find_place(frame, self.teams.could_have_colours)
        if self._results:
            self._collect(frame, place)
        race = self.tracker.see_place(at, place)
        if race is not None:
            self._finish(race, at, frame)
            self._results = [read_rows(frame)]

    def typed(self, text: str) -> None:
        """Something the user typed: a format, or a player's team."""
        size = parse_format(text)
        for line in self.teams.correct(text) if size is None else self.teams.set_format(size):
            self._show(line)

    def _collect(self, frame: np.ndarray, place: int | None) -> None:
        """Adds a picture of the latest results, then shows the team scores once there are enough. The list changes
        to overall standings soon after, usually with the player in another place."""
        own_place = self.races[-1].place
        if place == own_place:
            self._results.append(read_rows(frame))
            if len(self._results) < RESULTS_PICTURES:
                return
        pictures, self._results = self._results, []
        for line in self.teams.add_race(pictures, own_place, self._race_number()):
            self._show(line)
        if self._race_number() == RACES_IN_MOGI:
            self._show(f"         That's the mogi. The next one's format is {format_name(self.teams.team_size)}.")
            self._show("         If that's wrong, type the right one here: ffa, 2v2, 3v3, 4v4 or 6v6.")

    def _race_number(self) -> int:
        return (len(self.races) - 1) % RACES_IN_MOGI + 1

    def _finish(self, race: Race, at: float, frame: np.ndarray | None = None) -> None:
        self.races.append(race)
        self._announced = None
        number = self._race_number()
        if number == 1:
            self.teams.reset()
        track = race.track or "? (couldn't read the track)"
        place = ordinal(race.place) if race.place is not None else "? (didn't see the result)"
        self._show(f"Race {number:<3} {track:<24} {place}")
        if self._send is not None:
            if race.track is not None and race.place is not None:
                self._send(race.track, race.place, self.tracker.map_seen_at, at)
            else:
                self._show("         Not sent. Type this race in Discord before the next one finishes.")
        if race.track is None:
            self._save(self._unread_map if self._unread_map is not None else frame)
        self._unread_map = None

    def _save(self, frame: np.ndarray | None) -> None:
        if frame is None:
            return
        UNSURE_FOLDER.mkdir(exist_ok=True)
        path = UNSURE_FOLDER / f"{datetime.now():%Y-%m-%d %H-%M-%S}.jpg"
        Image.fromarray(frame).save(path)
        self._show(f"         Saved the picture as {path.name} in auto_mode/unsure")


async def watch(source_name: str, password: str, port: int, sender: Sender | None) -> None:
    team_size = _ask_format()
    if sender is None:
        show("Races won't be sent to the bot, because there's no BOT_KEY in settings.env.")
    else:
        sender.start()
    typed: queue.Queue[str] = queue.Queue()
    threading.Thread(target=_read_typed, args=(typed,), daemon=True).start()
    with TextReader() as reader:
        watcher = Watcher(reader.read, show, None if sender is None else sender.send)
        watcher.teams.team_size = team_size
        while True:
            try:
                async with ObsSource(source_name, password, port) as source:
                    show(f'Watching "{source_name}" in OBS. Press Ctrl+C to stop.')
                    await _watch_source(source, watcher, typed)
            except (aiohttp.ClientError, ConnectionError, asyncio.TimeoutError):
                show("Lost OBS. Trying again...")
                await asyncio.sleep(3)


def show(text: str) -> None:
    print(text, flush=True)


def _ask_format() -> int | None:
    while True:
        try:
            answer = input("Which format? Type ffa, 2v2, 3v3, 4v4 or 6v6, or just press Enter to work it out: ")
        except EOFError:
            return None
        if not answer.strip():
            return None
        size = parse_format(answer)
        if size is not None:
            return size


def _read_typed(typed: queue.Queue[str]) -> None:
    for line in sys.stdin:
        if line.strip():
            typed.put(line.strip())


async def _watch_source(source: ObsSource, watcher: Watcher, typed: queue.Queue[str]) -> None:
    while True:
        while not typed.empty():
            watcher.typed(typed.get())
        started = time.monotonic()
        frame = await source.picture()
        if frame is not None:
            watcher.look(frame, started)
        await asyncio.sleep(max(0.0, started + SECONDS_BETWEEN_PICTURES - time.monotonic()))


def main() -> int:
    settings = dotenv_values(FOLDER / "settings.env")
    key = settings.get("BOT_KEY")
    sender = Sender(settings.get("BOT_URL") or DEFAULT_URL, key, show) if key else None
    try:
        asyncio.run(
            watch(
                settings.get("OBS_SOURCE") or "Nintendo Switch",
                settings.get("OBS_PASSWORD") or "",
                int(settings.get("OBS_PORT") or 4455),
                sender,
            )
        )
    except KeyboardInterrupt:
        print("Stopped.")
    except (ObsError, RuntimeError) as error:
        print(error)
        return 1
    finally:
        if sender is not None and sender.unsent:
            print(f"{sender.unsent} race(s) didn't reach the bot. Type them in Discord.")
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    # A normal exit can crash while the other thread is still waiting for something to be typed.
    os._exit(code)

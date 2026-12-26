from __future__ import annotations

import asyncio
import base64
import io
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from aiohttp import web
from PIL import Image

from auto_mode import watch
from auto_mode.obs import ObsError, ObsSource, auth_answer
from auto_mode.races import Race, RaceTracker
from auto_mode.recognise import find_map_label, find_place, match_track
from auto_mode.watch import TRACK_NAMES, Watcher
from mogi_tracker.dashboard import AUTO_JS

SAMPLES = Path(watch.__file__).parent / "samples"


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


TEAM_COLOURS = {"red": (215, 50, 30), "blue": (30, 85, 215), "yellow": (232, 155, 25), "green": (30, 145, 110)}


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


def play(tracker: RaceTracker, places: list[int | None], at: float = 100.0) -> list[Race]:
    return [race for place in places if (race := tracker.see_place(at, place)) is not None]


def test_finds_every_place_but_not_between_rows() -> None:
    assert [find_place(results_frame(place)) for place in range(1, 13)] == list(range(1, 13))
    assert find_place(results_frame(4.6)) is None
    assert find_place(results_frame(3, players=6)) == 3  # half the room left
    assert find_place(np.zeros((720, 1280, 3), np.uint8)) is None


def test_a_yellow_handrail_is_not_a_results_screen() -> None:
    assert find_place(results_frame(6, players=3)) is None


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_the_page_finds_the_same_places() -> None:
    frames = [results_frame(place) for place in range(1, 13)]
    frames += [results_frame(4.6), results_frame(3, players=6), results_frame(6, players=3), results_frame(13, players=7)]
    script = """
const { findPlace } = await import(process.argv[1]);
const { readFileSync } = await import("node:fs");
const all = readFileSync(0), size = 1280 * 720 * 4, places = [];
for (let at = 0; at < all.length; at += size) places.push(findPlace(all.subarray(at, at + size)));
console.log(JSON.stringify(places));"""
    pictures = b"".join(np.dstack([frame, np.full((720, 1280), 255, np.uint8)]).tobytes() for frame in frames)
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script, (AUTO_JS / "recognise.js").as_uri()], input=pictures, capture_output=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [*range(1, 13), None, 3, None, None]


def with_numbers(frame: np.ndarray, players: int) -> np.ndarray:
    """The frame with a "25" as each player's total, in the shapes that standings.js looks for."""
    source = (AUTO_JS / "standings.js").read_text(encoding="utf-8")
    frame = frame.copy()
    for row in range(12):
        middle = round(52 + 51.4 * row)
        frame[middle - 7 : middle + 8, 1180:1200] = frame[middle - 10, 1180:1200]
        for digit, left in (("2", 1178), ("5", 1194)):
            ratio, rows = re.search(rf"^  {digit}: \[([\d.]+), (.*)\],$", source, re.M).groups()
            shape = np.array([[int(ink, 16) * 17 for ink in line] for line in re.findall(r'"(\w+)"', rows)], np.uint8)
            ink = np.asarray(Image.fromarray(shape).resize((round(float(ratio) * 17), 17), Image.BILINEAR), float)[..., None] / 255
            if row < players:
                area = frame[middle - 8 : middle + 9, left : left + ink.shape[1]]
                area[:] = area * (1 - ink) + 255 * ink
    return frame


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_the_page_only_takes_results_with_totals_it_can_read() -> None:
    real, fake = with_numbers(results_frame(6), 12), results_frame(6)  # the fake one has white blocks
    script = """
const posts = [], size = 1280 * 720 * 4;
let shown;
globalThis.postMessage = (message) => posts.push(message);
globalThis.onmessage = null;
globalThis.OffscreenCanvas = class {
  getContext() {
    return { drawImage: (frame) => { shown = frame.data; }, getImageData: () => ({ data: shown }) };
  }
  convertToBlob() { return Promise.resolve(null); }
};
await import(process.argv[1]);
const { readFileSync } = await import("node:fs");
const all = readFileSync(0), places = [];
for (let at = 0; at < all.length; at += size) {
  posts.length = 0;
  onmessage({ data: { newMap: true, ago: 100000 } });
  for (let i = 0; i < 4; i++) {
    onmessage({ data: { frame: { data: all.subarray(at, at + size), close() {} } } });
    await 0;
  }
  if (posts.some(({ type }) => type === "error")) throw new Error(JSON.stringify(posts));
  places.push(posts.find(({ type }) => type === "place")?.place ?? null);
}
console.log(JSON.stringify(places));"""
    frames = [real, fake, with_numbers(results_frame(6), 8), with_numbers(results_frame(6), 7)]
    pictures = b"".join(np.dstack([frame, np.full((720, 1280), 255, np.uint8)]).tobytes() for frame in frames)
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script, (AUTO_JS / "worker.js").as_uri()], input=pictures, capture_output=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [6, None, 6, None]


@pytest.mark.parametrize("team", TEAM_COLOURS)
def test_finds_every_place_in_team_events(team: str) -> None:
    assert [find_place(team_results_frame(place, team)) for place in range(1, 13)] == list(range(1, 13))
    assert find_place(team_results_frame(9, team, players=10)) == 9  # two players left


def test_a_plain_wall_behind_the_mini_map_is_not_a_results_screen() -> None:
    wall = np.full((720, 1280, 3), TEAM_COLOURS["yellow"], np.uint8)
    middle = round(52 + 51.4 * 8)
    wall[middle - 7 : middle + 8, 852:900] = wall[middle - 7 : middle + 8, 1180:1200] = 255
    assert find_place(wall) is None
    assert find_place(team_results_frame(9, "red"), team_colours=False) is None


@pytest.mark.parametrize("top", [236, 212])
def test_finds_the_map_label_at_both_heights(top: int) -> None:
    frame = np.full((720, 1280, 3), 70, np.uint8)
    assert find_map_label(frame) is None
    frame[top : top + 28, 930:1085] = 0
    frame[top + 9 : top + 19, 960:1050:4] = 255
    label = find_map_label(frame)
    assert label is not None and np.array_equal(label, frame[top : top + 28, 840:1172])


@pytest.mark.parametrize(
    ("text", "track"),
    [
        ("Saley Saley Speedway", "Salty Salty Speedway"),
        ("Saley Salty Speedway 2", "Salty Salty Speedway 2"),
        ("DK Pass 2 !", "DK Pass 2"),
        ("SMES Chose Valley 3", "Ghost Valley 3"),
        ("SNES Choco Island f", "Choco Island 1"),
        ("SNES Mario Circuit I", "Mario Circuit 1"),
        ("Mario Circuie", "Mario Circuit"),
        ("Greae ? Block Ruins", "Great ? Block Ruins"),
        ("Desert Hills z", None),
        ("The course has been selected!", None),
        ("", None),
        ("SNES Ghost Valley 2 |", "Ghost Valley 2"),
    ],
)
def test_matches_misread_names_but_never_guesses_the_number(text: str, track: str | None) -> None:
    assert match_track(text, TRACK_NAMES) == track


def test_every_track_name_matches_itself() -> None:
    assert [match_track(name, TRACK_NAMES) for name in TRACK_NAMES] == TRACK_NAMES


def test_takes_the_result_and_ignores_the_scroll_and_standings() -> None:
    tracker = RaceTracker()
    assert play(tracker, [5, 5, 5]) == []  # no map yet, so these are someone's standings
    for second in range(4):
        tracker.see_map(second, "DK Pass")
    assert play(tracker, [None, 6, 8, None, 12, 12, 12, None, 3, 3, 3]) == [Race("DK Pass", 12)]


def test_nothing_is_a_result_just_after_the_map() -> None:
    tracker = RaceTracker()
    for second in range(4):
        tracker.see_map(second, "DK Pass 2")
    assert play(tracker, [1, 1, 1], at=13) == []  # a yellow wall, before the countdown
    assert play(tracker, [7, 7], at=130) == [Race("DK Pass 2", 7)]


def test_unclear_tracks_and_missed_results_are_marked() -> None:
    tracker = RaceTracker()
    for second, name in enumerate(["Ghost Valley 1", "Ghost Valley 3"] * 3):
        tracker.see_map(second, name)
    assert play(tracker, [2, 2]) == [Race(None, 2)]

    for second in range(200, 204):
        tracker.see_map(second, "Boo Cinema")
    assert tracker.see_map(300, None) is None  # just something that looked like a map
    assert tracker.see_map(400, "Peach Beach") == Race("Boo Cinema", None)


def test_uk_track_names_become_the_bots() -> None:
    shown: list[str] = []
    watcher = Watcher(lambda picture: "Wariors Galleon", shown.append)
    frame = np.full((720, 1280, 3), 70, np.uint8)
    frame[236:264, 930:1085] = 0
    frame[245:255, 960:1050:4] = 255
    for second in range(3):
        watcher.look(frame, second)
    assert "Wario Shipyard: racing" in shown[0]
    assert set(watch.UK_NAMES.values()) <= set(TRACK_NAMES)


def test_a_picture_is_kept_when_the_track_is_unreadable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(watch, "UNSURE_FOLDER", tmp_path / "unsure")
    shown: list[str] = []
    watcher = Watcher(lambda picture: "", shown.append)
    watcher.tracker.see_map(0, "Boo Cinema")  # one read isn't enough to be sure
    for _ in range(2):
        watcher.look(results_frame(3), 100)
    assert "? (couldn't read the track)" in shown[0] and shown[0].endswith("3rd")
    assert len(list((tmp_path / "unsure").iterdir())) == 1


async def fake_obs(password: str, sources: dict[str, Image.Image]) -> web.AppRunner:
    async def connect(request: web.Request) -> web.WebSocketResponse:
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        await socket.send_json({"op": 0, "d": {"authentication": {"salt": "s", "challenge": "c"}}})
        login = await socket.receive_json()
        if login["d"]["authentication"] != auth_answer(password, "s", "c"):
            await socket.close(code=4009)
            return socket
        await socket.send_json({"op": 2, "d": {}})
        async for message in socket:
            asked = message.json()["d"]
            picture = sources.get(asked["requestData"]["sourceName"])
            reply = {"requestId": asked["requestId"], "requestStatus": {"result": picture is not None, "code": 100}}
            if picture is None:
                reply["requestStatus"]["code"] = 600
            else:
                data = io.BytesIO()
                picture.save(data, "JPEG")
                image = "data:image/jpg;base64," + base64.b64encode(data.getvalue()).decode()
                reply["responseData"] = {"imageData": image}
            await socket.send_json({"op": 7, "d": reply})
        return socket

    app = web.Application()
    app.router.add_get("/", connect)
    runner = web.AppRunner(app, shutdown_timeout=0.1)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    return runner


def test_gets_pictures_from_obs_and_explains_problems() -> None:
    async def check() -> None:
        runner = await fake_obs("secret", {"Nintendo Switch": Image.fromarray(results_frame(7))})
        port = runner.addresses[0][1]
        try:
            async with ObsSource("Nintendo Switch", "secret", port) as source:
                assert find_place(await source.picture()) == 7
            with pytest.raises(ObsError, match="password"):
                async with ObsSource("Nintendo Switch", "wrong", port):
                    pass
            with pytest.raises(ObsError, match='no source called "Camera"'):
                async with ObsSource("Camera", "secret", port) as source:
                    await source.picture()
        finally:
            await runner.cleanup()
        with pytest.raises(ObsError, match="Can't reach OBS"):
            async with ObsSource("Nintendo Switch", "secret", port):
                pass

    asyncio.run(check())


needs_samples = pytest.mark.skipif(
    not SAMPLES.exists() or sys.platform != "win32", reason="needs the game pictures and Windows"
)


def sample_frame(path: Path, x: int, y: int) -> np.ndarray:
    """A whole picture with a sample put back where it was cut from."""
    image = Image.new("RGB", (1280, 720), (40, 40, 40))
    image.paste(Image.open(path), (x, y))
    return np.asarray(image)


@needs_samples
@pytest.mark.parametrize(
    ("prefix", "races", "map_at", "result_at"),
    [("", "races.json", (840, 236), (1090, 20)), ("team", "team_races.json", (840, 205), (840, 20)), ("pairs", "pairs_races.json", (840, 205), (840, 20))],
    ids=["free for all", "four teams", "2v2"],
)
def test_reads_every_race_in_the_recorded_mogis(
    prefix: str, races: str, map_at: tuple[int, int], result_at: tuple[int, int]
) -> None:
    expected = [Race(track, place) for track, place in json.loads((SAMPLES / races).read_text())]
    with watch.TextReader() as reader:
        watcher = Watcher(reader.read, lambda text: None)
        for number in range(1, len(expected) + 1):
            for step, path in enumerate(sorted(SAMPLES.glob(f"{prefix}{number:02d}_map_*"))):
                picture = sample_frame(path, *map_at)
                assert find_map_label(picture) is not None
                watcher.look(picture, number * 200 + step / 4)
            for step, path in enumerate(sorted(SAMPLES.glob(f"{prefix}{number:02d}_result_*"))):
                picture = sample_frame(path, *result_at).copy()
                if not prefix:  # these were cut too narrow to have the totals
                    add_totals(picture)
                watcher.look(picture, number * 200 + 150 + step / 4)
    assert watcher.races == expected
    if prefix == "pairs":  # the Lounge table, with one player gone for the last race
        assert list(watcher.teams.totals().values()) == [182, 171, 170, 165, 155, 141]


@needs_samples
def test_colourful_scenery_is_not_a_results_screen() -> None:
    paths = sorted(SAMPLES.glob("scenery_*"))
    assert paths and [path.name for path in paths if find_place(sample_frame(path, 840, 20)) is not None] == []

"""What the Auto mode page reads from the game's pictures (auto_js/recognise.js, worker.js and track_reader.js)."""
from __future__ import annotations

import json
import re

import numpy as np
import pytest
from PIL import Image, ImageDraw

from mogi_tracker.dashboard import AUTO_JS
from tests.auto_mode_helpers import (
    NODE, SAMPLES, TEAM_COLOURS, add_totals, results_frame, rgba, run_node, sample_frame, team_results_frame,
)

pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node.js")
needs_samples = pytest.mark.skipif(not (SAMPLES / "races.json").is_file(), reason="needs the game pictures, which aren't in the repo")

READ = """
const { findPlace, findMapLabel, isCameraOff } = await import(process.argv[1] + "recognise.js");
const { readFileSync } = await import("node:fs");
const all = readFileSync(0), size = 1280 * 720 * 4, found = [];
for (let at = 0; at < all.length; at += size) found.push(%s(all.subarray(at, at + size), true));
console.log(JSON.stringify(found));"""

# Shows worker.js each run of pictures after a map, 4 a second, and gives the place it sent for each.
WATCH = """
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
await import(process.argv[1] + "worker.js");
const { readFileSync } = await import("node:fs");
const all = readFileSync(0), places = [];
for (const [ago, pictures] of %s) {
  posts.length = 0;
  onmessage({ data: { newMap: true, ago } });
  for (const at of pictures) {
    onmessage({ data: { frame: { data: all.subarray(at * size, (at + 1) * size), close() {} } } });
    await 0;
  }
  if (posts.some(({ type }) => type === "error")) throw new Error(JSON.stringify(posts));
  places.push(posts.filter(({ type }) => type === "place").map(({ place }) => place));
}
console.log(JSON.stringify(places));"""
LONG_AGO = 100_000


def find_places(frames: list[np.ndarray]) -> list[int | None]:
    return run_node(READ % "findPlace", rgba(frames))


def watch(frames: list[np.ndarray], runs: list[tuple[int, list[int]]]) -> list[list[int]]:
    """The places sent for each run: how long ago its map was (ms), and which of the pictures it sees."""
    return run_node(WATCH % json.dumps(runs), rgba(frames))


def test_finds_every_place_but_not_between_rows() -> None:
    assert find_places([results_frame(place) for place in range(1, 13)]) == list(range(1, 13))
    half_left, handrail, extra_row_alone = results_frame(3, players=6), results_frame(6, players=3), results_frame(13, players=7)
    nothing = np.zeros((720, 1280, 3), np.uint8)
    assert find_places([results_frame(4.6), half_left, handrail, extra_row_alone, nothing]) == [None, 3, None, None, None]


@pytest.mark.parametrize("team", TEAM_COLOURS)
def test_finds_every_place_in_team_events(team: str) -> None:
    frames = [team_results_frame(place, team) for place in range(1, 13)]
    assert find_places([*frames, team_results_frame(9, team, players=10)]) == [*range(1, 13), 9]


def test_a_plain_wall_behind_the_mini_map_is_not_a_results_screen() -> None:
    wall = np.full((720, 1280, 3), TEAM_COLOURS["yellow"], np.uint8)
    middle = round(52 + 51.4 * 8)
    wall[middle - 7 : middle + 8, 852:900] = wall[middle - 7 : middle + 8, 1180:1200] = 255
    assert find_places([wall]) == [None]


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


def test_only_takes_results_with_totals_it_can_read() -> None:
    # The second is a fake, with white blocks for totals.
    frames = [with_numbers(results_frame(6), 12), results_frame(6), with_numbers(results_frame(6), 8), with_numbers(results_frame(6), 7)]
    assert watch(frames, [(LONG_AGO, [i] * 4) for i in range(4)]) == [[6], [], [6], []]


def test_takes_one_result_and_ignores_the_scroll_and_standings() -> None:
    shown = [6, 8, 12, 3]
    frames = [with_numbers(results_frame(place), 12) for place in shown] + [np.zeros((720, 1280, 3), np.uint8)]
    assert watch(frames, [(LONG_AGO, [4, 0, 1, 4, 2, 2, 2, 4, 3, 3, 3])]) == [[12]]


def test_nothing_is_a_result_just_after_the_map() -> None:
    frames = [with_numbers(results_frame(7), 12)]
    assert watch(frames, [(13_000, [0] * 4), (LONG_AGO, [0] * 4)]) == [[], [7]]


def test_knows_the_picture_obs_sends_when_its_camera_is_off() -> None:
    picture = Image.new("RGB", (1280, 720), (33, 41, 84))
    draw = ImageDraw.Draw(picture)
    draw.polygon([(0, 80), (1255, 415), (0, 592)], fill=(35, 48, 108))
    draw.polygon([(0, 592), (1280, 414), (1280, 720), (0, 720)], fill=(24, 26, 48))
    draw.ellipse((479, 90, 801, 413), fill=(255, 255, 255))
    draw.ellipse((493, 104, 787, 399), fill=(20, 20, 20))
    draw.rectangle((588, 540, 672, 612), fill=(143, 143, 143))
    off = np.asarray(picture)
    # Its colours without the logo, and with the game showing in a corner.
    no_logo, part = off.copy(), off.copy()
    no_logo[80:420, 470:810] = (35, 48, 108)
    part[:200, :300] = (90, 160, 60)
    others = [results_frame(3), no_logo, part, np.zeros((720, 1280, 3), np.uint8)]
    assert run_node(READ % "isCameraOff", rgba([off, *others])) == [True, False, False, False, False]


def test_finds_the_map_label_at_both_heights() -> None:
    frames = [np.full((720, 1280, 3), 70, np.uint8) for _ in range(3)]
    for frame, top in zip(frames, (236, 212)):
        frame[top : top + 28, 930:1085] = 0
        frame[top + 9 : top + 19, 960:1050:4] = 255
    assert run_node(READ % "findMapLabel", rgba(frames)) == [236, 212, None]


def match_tracks(texts: list[str]) -> list[str | None]:
    return run_node("""
const { matchTrack } = await import(process.argv[1] + "track_reader.js");
const { readFileSync } = await import("node:fs");
console.log(JSON.stringify(JSON.parse(readFileSync(0)).map(matchTrack)));""", json.dumps(texts).encode())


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
        ("Wariors Galleon", "Wario Shipyard"),  # what British English calls it
    ],
)
def test_matches_misread_names_but_never_guesses_the_number(text: str, track: str | None) -> None:
    assert match_tracks([text]) == [track]


def test_every_track_name_matches_itself() -> None:
    names = re.search(r"TRACK_NAMES = (\[.*?\]);", (AUTO_JS / "tracks.js").read_text(encoding="utf-8"), re.DOTALL).group(1)
    names = json.loads(re.sub(r",(\s*\])", r"\1", names))
    assert match_tracks(names) == names


@needs_samples
@pytest.mark.parametrize(
    ("prefix", "races", "result_x", "map_at"),
    [("", "races.json", 1090, (840, 236)), ("team", "team_races.json", 840, (840, 205)), ("pairs", "pairs_races.json", 840, (840, 205))],
    ids=["free for all", "four teams", "2v2"],
)
def test_reads_every_race_in_the_recorded_mogis(prefix: str, races: str, result_x: int, map_at: tuple[int, int]) -> None:
    expected = [place for _, place in json.loads((SAMPLES / races).read_text())]
    maps = [sample_frame(path, *map_at) for path in sorted(SAMPLES.glob(f"{prefix}[0-9][0-9]_map_*"))]
    assert maps and None not in run_node(READ % "findMapLabel", rgba(maps))
    found = []
    for number in range(1, len(expected) + 1):
        frames = [sample_frame(path, result_x, 20).copy() for path in sorted(SAMPLES.glob(f"{prefix}{number:02d}_result_*"))]
        if not prefix:  # these were cut too narrow to have the totals
            for frame in frames:
                add_totals(frame)
            places = find_places(frames)
            found.append(next(place for place, after in zip(places, places[1:]) if place is not None and place == after))
        else:
            found += watch(frames, [(LONG_AGO, [*range(len(frames))])])[0]
    assert found == expected


@needs_samples
def test_colourful_scenery_is_not_a_results_screen() -> None:
    paths = sorted(SAMPLES.glob("scenery_*"))
    found = find_places([sample_frame(path, 840, 20) for path in paths])
    assert paths and [path.name for path, place in zip(paths, found) if place is not None] == []

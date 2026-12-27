"""Working out a route from the map (auto_js/routes.js and recognise.js): the game only names its finish."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from mogi_tracker.dashboard import AUTO_JS
from tests.auto_mode_helpers import SAMPLES

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node.js")
# Where each name was in the user's own mogis, on a 1280x720 picture.
SEEN = [
    ("Salty Salty Speedway", "DK Pass", 1003, 184),
    ("Boo Cinema", "Acorn Heights", 911.5, 240),
    ("Acorn Heights", "Dandelion Depths", 1068.5, 544),
]
# Each picture's route, and where its name is. The route_solo ones are from single player, whose map is larger, moved to where
# the map is in a mogi.
PICTURES = {
    "route_dk_pass": SEEN[0], "route_acorn": SEEN[1], "route_dandelion": SEEN[2],
    "route_solo_koopa": ("Desert Hills", "Koopa Troopa Beach", 1187, 473),
    "route_solo_starview": ("Cheep Cheep Falls", "Starview Peak", 1082, 114),
    "route_solo_wario_stadium": ("Dry Bones Burnout", "Wario Stadium", 909, 604),
    "route_solo_choco": ("Peach Stadium", "Choco Mountain", 865, 206),
    "route_solo_whistlestop": ("Mario Bros Circuit", "Whistlestop Summit", 1013, 600),
    "route_solo_koopa2": ("DK Spaceport", "Koopa Troopa Beach", 1136, 215),
    "route_solo_dino": ("Peach Beach", "Dino Dino Jungle", 839, 562),
    "route_solo_airship": ("Shy Guy Bazaar", "Airship Fortress", 1022, 116),
    "route_solo_galleon": ("Salty Salty Speedway", "Wario Shipyard", 1144, 184),
    "route_solo_cheep": ("DK Pass", "Cheep Cheep Falls", 875, 556),
    "route_solo_cheep2": ("Sky-High Sundae", "Cheep Cheep Falls", 836, 554),
    "route_solo_mario_bros": ("Whistlestop Summit", "Mario Bros Circuit", 998, 118),
    "route_solo_mario_bros2": ("DK Spaceport", "Mario Bros Circuit", 877, 116),
    "route_solo_peach_stadium": ("Moo Moo Meadows", "Peach Stadium", 1005, 596),
    "route_solo_peach_stadium2": ("Mario Circuit", "Peach Stadium", 1001, 610),
    "route_solo_dk_pass": ("Salty Salty Speedway", "DK Pass", 1000, 114),
    "route_solo_acorn": ("Boo Cinema", "Acorn Heights", 859, 206),
    "route_solo_dandelion": ("Acorn Heights", "Dandelion Depths", 1099, 606),
    "route_solo_galleon2": ("Sky-High Sundae", "Wario Shipyard", 1016, 600),
    "route_solo_oasis": ("Crown City", "Faraway Oasis", 1179, 276),
    "route_solo_toad": ("Bowser's Castle", "Toad's Factory", 1134, 597),
    "route_solo_peach_beach": ("Great ? Block Ruins", "Peach Beach", 1113, 118),
}


def run_node(script: str, data: bytes) -> Any:
    done = subprocess.run([NODE, "--input-type=module", "-e", script, AUTO_JS.as_uri() + "/"], input=data, capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    return json.loads(done.stdout)


def find_starts(spots: list[tuple[str, float, float]]) -> list[str | None]:
    script = """
      import { readFileSync } from "node:fs";
      const { findStart } = await import(process.argv[1] + "routes.js");
      console.log(JSON.stringify(JSON.parse(readFileSync(0)).map((spot) => findStart(...spot))));
    """
    return run_node(script, json.dumps(spots).encode())


def test_real_routes() -> None:
    assert find_starts([(finish, x, y) for _, finish, x, y in SEEN]) == [start for start, *_ in SEEN]


def test_a_name_in_the_wrong_place_has_no_start() -> None:
    assert find_starts([("Rainbow Road", 1006, 40), ("Acorn Heights", 1006, 700), ("Not a track", 1006, 200)]) == [None] * 3


def test_a_track_is_not_a_route_when_the_map_looks_like_a_name(tmp_path: Path) -> None:
    """The lava at Bowser's Castle looks more like a name than the name does, which made it a route with no start."""
    for name in ("race_reader.js", "recognise.js", "routes.js"):
        shutil.copy(AUTO_JS / name, tmp_path / name)
    (tmp_path / "package.json").write_text('{"type": "module"}')
    # Stands in for the text reader: a label is just what it says.
    (tmp_path / "track_reader.js").write_text(
        "export const createNumberReader = async () => null, createTrackReader = async () => async (label) => ({ track: label });"
    )
    script = """
      import { readFileSync } from "node:fs";
      const { createRaceReader } = await import(JSON.parse(readFileSync(0))), found = [];
      for (const labels of [
        [{ label: null, spot: [1022.5, 272] }, { label: "Bowser's Castle", spot: [1006.5, 248] }],
        [{ label: null, spot: [1022.5, 272] }, { label: "DK Pass", spot: [1003, 184] }],
        [{ label: "Bowser's Castle" }],
      ]) {
        const see = await createRaceReader({ map() {}, track: (name, spot) => found.push([name, spot ?? null]) }, () => {});
        for (let i = 0; i < 3; i++) await see({ type: "map", labels });
      }
      console.log(JSON.stringify(found));
    """
    found = run_node(script, json.dumps((tmp_path / "race_reader.js").as_uri()).encode())
    assert found == [["Bowser's Castle", None], ["Salty Salty Speedway → DK Pass", [1003, 184]], ["Bowser's Castle", None]]


def test_the_name_shown_while_waiting_for_the_next_race_is_not_a_route() -> None:
    """Between races, the track just played has its name in the top right corner. In a dark picture that looked like a map."""
    script = """
      const { findRouteLabels } = await import(process.argv[1] + "recognise.js");
      const found = [32, 184].map((middle) => {
        const picture = new Uint8ClampedArray(1280 * 720 * 4);
        // White stripes on black look enough like letters.
        for (let y = middle - 9; y < middle + 9; y++) for (let x = 1050; x < 1240; x += 8) picture.fill(255, (y * 1280 + x) * 4, (y * 1280 + x + 2) * 4);
        return findRouteLabels(picture).length > 0;
      });
      console.log(JSON.stringify(found));
    """
    assert run_node(script, b"") == [False, True]


def test_single_player_routes() -> None:
    """The same sums, but with single player's larger map."""
    routes = [route for name, route in PICTURES.items() if "solo" in name]
    script = """
      import { readFileSync } from "node:fs";
      const source = readFileSync(new URL(process.argv[1] + "routes.js"), "utf8"), larger = source.replace(/const MOGI_ZOOM = [\\d.]+/, "const MOGI_ZOOM = 1");
      if (larger === source) throw new Error("MOGI_ZOOM has moved");
      const { findStart } = await import("data:text/javascript," + encodeURIComponent(larger));
      console.log(JSON.stringify(JSON.parse(readFileSync(0)).map((spot) => findStart(...spot))));
    """
    found = run_node(script, json.dumps([route[1:] for route in routes]).encode())
    assert found == [route[0] for route in routes]


@pytest.mark.parametrize("off", [0, 5, 10])
def test_every_route(off: int) -> None:
    """Every route, with its name found up to 10 pixels away from where it should be."""
    script = """
      import { readFileSync } from "node:fs";
      const { STARTS, findStart, nameSpot } = await import(process.argv[1] + "routes.js");
      const off = JSON.parse(readFileSync(0)), found = [];
      for (const [finish, starts] of Object.entries(STARTS)) for (const start of starts) for (let turn = 0; turn < 8; turn++) {
        const [x, y] = nameSpot(start, finish), angle = (turn * Math.PI) / 4;
        found.push([start, findStart(finish, x + off * Math.cos(angle), y + off * Math.sin(angle)), finish]);
      }
      console.log(JSON.stringify(found));
    """
    found = run_node(script, json.dumps(off).encode())
    assert len(found) == 202 * 8
    assert [route for route in found if route[1] not in (route[0], None)] == []
    assert sum(start == guess for start, guess, _ in found) >= len(found) * 0.97


@pytest.mark.skipif(not (SAMPLES / "route_acorn.png").is_file(), reason="needs the game pictures, which aren't in the repo")
@pytest.mark.parametrize("name", PICTURES)
def test_finds_the_name_on_the_map(name: str) -> None:
    from PIL import Image

    script = """
      import { readFileSync } from "node:fs";
      const { findRouteLabels } = await import(process.argv[1] + "recognise.js");
      console.log(JSON.stringify(findRouteLabels(new Uint8ClampedArray(readFileSync(0)))));
    """
    with Image.open(SAMPLES / f"{name}.png") as picture:
        labels = run_node(script, picture.convert("RGBA").tobytes())
    _, _, x, y = PICTURES[name]
    assert any(abs(label["x"] - x) <= 12 and abs(label["y"] - y) <= 6 for label in labels), labels

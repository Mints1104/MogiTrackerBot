"""Turning the maps the Auto mode page sees into races (auto_js/race_reader.js)."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from mogi_tracker.dashboard import AUTO_JS

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node.js")

# Plays [seconds, name, x, y] sightings, where only a name that isn't in a track's usual spot has an x and y.
SCRIPT = """
  import { readFileSync } from "node:fs";
  const { createRaceReader } = await import(process.argv[1] + "race_reader.js");
  const { seen, before } = JSON.parse(readFileSync(0));
  let now = 0;
  performance.now = () => now;
  const tracks = [], maps = [];
  const on = { map() {}, track: (name) => tracks.push(name), beforeRace1: () => before };
  const see = await createRaceReader(on, () => maps.push(now / 1000), async () => [null, async (label) => ({ track: label })]);
  for (const [at, name, ...spot] of seen) {
    now = at * 1000;
    await see({ type: "map", labels: [{ label: name, spot: spot.length ? spot : undefined }] });
  }
  console.log(JSON.stringify({ tracks, maps }));
"""


def play(seen: list[list], before_race_1: bool = True) -> dict:
    done = subprocess.run(
        [NODE, "--input-type=module", "-e", SCRIPT, AUTO_JS.as_uri() + "/"],
        input=json.dumps({"seen": seen, "before": before_race_1}).encode(), capture_output=True, timeout=60,
    )
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    return json.loads(done.stdout)


def show(name: str, start: float, seconds: float = 5, *spot: float) -> list[list]:
    return [[start + i / 2, name, *spot] for i in range(int(seconds * 2))]


def test_the_real_map_replaces_a_track_the_player_pointed_at_just_before() -> None:
    found = play(show("Boo Cinema", 100) + show("Acorn Heights", 112, 10))
    assert found == {"tracks": ["Boo Cinema", "Acorn Heights"], "maps": [100, 112]}


def test_pointing_at_several_tracks_ends_on_the_real_one() -> None:
    # Without closing the map, and stopping on one for only a moment.
    seen = show("Boo Cinema", 100) + show("DK Pass", 105, 1) + show("Peach Beach", 106) + show("Acorn Heights", 111, 10)
    assert play(seen)["tracks"] == ["Boo Cinema", "Peach Beach", "Acorn Heights"]


def test_a_name_somewhere_else_on_the_map_is_replaced_too() -> None:
    found = play(show("Boo Cinema", 100, 5, 1200, 400) + show("Acorn Heights", 106, 10))
    assert found["tracks"][-1] == "Acorn Heights"


def test_race_1_counts_from_its_own_map_when_it_is_the_track_pointed_at() -> None:
    found = play(show("Acorn Heights", 100) + show("Acorn Heights", 115, 10))
    assert found == {"tracks": ["Acorn Heights"] * 2, "maps": [100, 115]}


def test_a_misread_does_not_change_the_track() -> None:
    found = play(show("Acorn Heights", 100, 4) + show("DK Pass", 104, 1) + show("Acorn Heights", 105, 4))
    assert found["tracks"] == ["Acorn Heights"]


def test_after_race_1_each_map_gives_one_track() -> None:
    seen = show("Acorn Heights", 100, 5) + show("DK Pass", 105, 5) + show("Peach Beach", 300, 10)
    assert play(seen, before_race_1=False) == {"tracks": ["Acorn Heights", "Peach Beach"], "maps": [100, 300]}

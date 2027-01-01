"""The Auto mode page's screenshots of each race (auto_js/screenshots.js), and which pictures of the scrolling 24p results it keeps."""
from __future__ import annotations

import base64
import io
import json
import zipfile
from typing import Any

import pytest

from tests.auto_mode_helpers import NODE, run_node

pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node.js")

ORDINAL = 'const ordinal = (n) => n + ({ 1: "st", 2: "nd", 3: "rd" }[n > 20 || n < 4 ? n % 10 : 0] ?? "th");'


def chosen(*shots: list[int]) -> Any:
    script = """
const { chooseListPictures } = await import(process.argv[1] + "standings.js");
let text = ""; for await (const part of process.stdin) text += part;
console.log(JSON.stringify(chooseListPictures(JSON.parse(text).map((places, picture) => ({ places, picture })))));
"""
    return run_node(script, json.dumps(shots).encode())


def test_keeps_the_fewest_pictures_that_show_everyone_below_12th() -> None:
    bottom, middle, top = list(range(17, 25)), list(range(10, 23)), list(range(1, 14))
    assert chosen([], bottom, list(range(13, 25)), middle, top) == [{"places": [13, 24], "picture": 2}]
    # The game scrolled past before one picture had them all.
    assert chosen(bottom, middle, top) == [{"places": [10, 22], "picture": 1}, {"places": [17, 24], "picture": 0}]
    assert chosen([], top[:12]) == []


def test_a_zip_opens_and_has_every_picture() -> None:
    script = """
const { zipParts } = await import(process.argv[1] + "screenshots.js");
const files = [{ name: "Race 01 - Faraway Oasis - 3rd.jpg", bytes: new Uint8Array([1, 2, 3]) }, { name: "Pokémon ✓.jpg", bytes: new Uint8Array(70000).fill(7) }];
console.log(JSON.stringify(Buffer.concat(zipParts(files)).toString("base64")));
"""
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(run_node(script)))) as found:
        assert found.testzip() is None
        assert found.namelist() == ["Race 01 - Faraway Oasis - 3rd.jpg", "Pokémon ✓.jpg"]
        assert found.read("Race 01 - Faraway Oasis - 3rd.jpg") == b"\x01\x02\x03"
        assert found.read("Pokémon ✓.jpg") == b"\x07" * 70000


def test_file_names_work_on_windows() -> None:
    script = ORDINAL + """
const { fileName } = await import(process.argv[1] + "screenshots.js");
console.log(JSON.stringify([["Great ? Block Ruins", 8, 1], ["Dry Bones Burnout → Mario Circuit", 10, 22]].map(([name, number, placement]) => fileName({ name, number, placement }, ordinal))));
"""
    assert run_node(script) == ["Race 08 - Great Block Ruins - 1st", "Race 10 - Dry Bones Burnout to Mario Circuit - 22nd"]


def test_only_24p_races_have_more_than_one_picture() -> None:
    script = ORDINAL + """
const { shotsFrom } = await import(process.argv[1] + "screenshots.js");
const photos = { map: "map", result: "result", list: [{ places: [13, 24], picture: "list" }], final: "final" };
console.log(JSON.stringify([
  shotsFrom(photos, { gamemode: 12, place: 3, ordinal }), shotsFrom(photos, { gamemode: 24, place: 3, ordinal }),
  shotsFrom({ result: "result" }, { gamemode: 24, place: 23, ordinal }), shotsFrom({ map: "map" }, { gamemode: 24, place: 3, ordinal }),
]));
"""
    small, big, last, unseen = run_node(script)
    assert small == [{"caption": "", "picture": "result"}]
    assert [shot["caption"] for shot in big] == ["1st to 13th", "13th to 24th", "Final scoreboard"]
    assert [shot["caption"] for shot in last] == ["1st to 12th, and 23rd"]
    assert unseen == []


@pytest.mark.parametrize("places, place, caption", [
    (list(range(4, 16)), 21, "4th to 15th, and 21st"),  # a real one was called "1st to 12th"
    (list(range(4, 16)), 15, "4th to 15th"),
    (list(range(1, 13)), 21, "1st to 12th, and 21st"),
    ([], 21, "1st to 12th, and 21st"),
])
def test_a_picture_says_which_places_it_shows(places: list[int], place: int, caption: str) -> None:
    """If the list was still scrolling, it doesn't start at 1st."""
    script = ORDINAL + """
const { shotsFrom } = await import(process.argv[1] + "screenshots.js");
let text = ""; for await (const part of process.stdin) text += part;
const { places, place } = JSON.parse(text);
console.log(JSON.stringify(shotsFrom({ result: "result", places }, { gamemode: 24, place, ordinal })));
"""
    assert run_node(script, json.dumps({"places": places, "place": place}).encode()) == [{"caption": caption, "picture": "result"}]

"""The Auto mode page works out teams with its own copy of auto_mode/teams.py's rules (auto_js/team_scores.js). These run both on
the same mogis, so they can't drift apart."""
from __future__ import annotations

import base64
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from auto_mode.recognise import ResultsRow
from auto_mode.teams import FREE_FOR_ALL, TeamScores
from mogi_tracker.dashboard import AUTO_JS
from tests.test_auto_mode_teams import PAIRS, Names

NODE = shutil.which("node")
SCRIPT = """
import { readFileSync } from "node:fs";
const { TeamScores } = await import(process.argv[1]);
const { size, races, reload, players } = JSON.parse(readFileSync(0));
let texts;
const start = () => new TeamScores(async () => texts.shift());
let scores = start();
scores.teamSize = size;
const out = [];
for (const race of races) {
  texts = race.texts;
  const rows = race.rows.map(({ name, colour }) => ({ name: new Float32Array(new Uint8Array(Buffer.from(name, "base64")).buffer), colour }));
  if (reload) {
    const saved = JSON.stringify(scores.save());
    scores = start();
    scores.restore(JSON.parse(saved));
  }
  await scores.addRace([rows, rows, rows], race.place);
  out.push(players ? scores.playerScores() : scores.teams());
}
console.log(JSON.stringify(out));
"""
SWAPPED = [*PAIRS[6:], *PAIRS[:6]]
FOURS = [f"{team}{number}" for number in "1234" for team in "ABC"]
COLOURS = {"A": "Red", "B": "Blue", "C": "Green"}


def picture(row: ResultsRow) -> dict[str, str | None]:
    return {"name": base64.b64encode(row.name.astype("<f4").tobytes()).decode(), "colour": row.colour}


def run_page(size: int | None, races: list[dict], reload: bool = False, players: bool = False) -> list:
    """The teams (or `players`) after each race, from the page's script. `reload` saves and restores the scores before
    each one."""
    done = subprocess.run(
        [NODE, "--input-type=module", "-e", SCRIPT, Path(AUTO_JS / "team_scores.js").as_uri()],
        input=json.dumps({"size": size, "races": races, "reload": reload, "players": players}), capture_output=True, encoding="utf-8", timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
@pytest.mark.parametrize(
    ("orders", "size", "coloured", "settles"),
    [
        ([PAIRS, SWAPPED, PAIRS[::-1]], None, False, True),
        ([PAIRS, SWAPPED[:-1], SWAPPED[:-1]], None, False, True),  # someone disconnects
        ([PAIRS, [*PAIRS[:-1], "Fred"]], 2, False, True),  # someone is replaced
        ([PAIRS, ["Gus", "Gil", "Hal", "Hope", "Ian", "Ivy", "Jo", "Jim", "Ken", "Kay", "Lou", "Ann"]], None, False, True),
        ([PAIRS, SWAPPED], FREE_FOR_ALL, False, False),
        ([["Ann", "Bob", "Cat", "Dan", "Eve", "Flo", "Gus", "Hal", "Ian", "Jo", "Kay", "Lou"]], None, False, False),
        ([FOURS, FOURS[::-1]], None, True, True),
    ],
    ids=["pairs", "disconnected", "replaced", "new room", "ffa picked", "ffa", "team colours"],
)
def test_the_page_scores_teams_like_the_pc_program(
    orders: list[list[str]], size: int | None, coloured: bool, settles: bool
) -> None:
    names, races, expected = Names(), [], []
    texts: list[str] = []
    scores = TeamScores(lambda picture: texts.append(names.read(picture)) or texts[-1])
    scores.team_size = size
    for number, order in enumerate(orders, 1):
        texts.clear()
        rows = [names.row(name, COLOURS[name[0]] if coloured else None) for name in order]
        rows += [ResultsRow(np.zeros((33, 156)), None)] * (12 - len(rows))
        place = order.index("A1" if coloured else "Ann") + 1
        scores.add_race([rows] * 3, place, number)
        own = scores.players[scores._own].likely_tag
        expected.append([{"tag": t, "points": p, "own": t == own} for t, p in scores.totals().items()] if scores.settled else None)
        races.append({"place": place, "texts": [*texts], "rows": [picture(row) for row in rows]})

    assert run_page(size, races) == expected
    assert run_page(size, races, reload=True) == expected
    assert all((teams is not None) == settles for teams in expected)


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
def test_the_page_names_a_team_once_its_tag_can_be_read() -> None:
    names = Names()
    rows = [picture(names.row(name)) for name in PAIRS]
    # The first race reads the "A" team as two different letters.
    races = [{"place": 1, "texts": texts, "rows": rows} for texts in (["Qnn", "4be", *PAIRS[2:]], PAIRS, PAIRS)]
    assert [teams[0]["tag"] for teams in run_page(None, races)] == ["#1", "#1", "A"]


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
def test_the_page_can_name_a_team_after_a_japanese_tag() -> None:
    names = Names()
    rows = [picture(names.row(name)) for name in PAIRS]
    texts = ["\u3046\u306b", "\u3046\u307f", *PAIRS[2:]]
    races = [{"place": 1, "texts": texts, "rows": rows}] * 2
    assert run_page(None, races)[-1][0]["tag"] == "\u3046"


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
@pytest.mark.parametrize("reload", [False, True])
def test_a_free_for_all_shows_every_player(reload: bool) -> None:
    """Someone who disconnects and comes back keeps the points the game took from them."""
    names = Names()
    people = ["Ann", "Bob", "Cat", "Dan", "Eve", "Flo", "Gus", "Hal", "Ian", "Jo", "Kay", "Lou"]
    races = []
    for order in (people, [name for name in people if name != "Cat"], people[::-1]):
        rows = [names.row(name) for name in order] + [ResultsRow(np.zeros((33, 156)), None)] * (12 - len(order))
        races.append({"place": order.index("Ann") + 1, "texts": list(order), "rows": [picture(row) for row in rows]})
    last = run_page(FREE_FOR_ALL, races, reload, players=True)[-1]
    points = {people[player["index"]]: player["points"] for player in last}
    assert len(last) == 12 and points["Cat"] == 10 + 1 + 3 and points["Ann"] == 15 + 15 + 1
    assert [player["index"] for player in last if player["own"]] == [0]
    assert [player["points"] for player in last] == sorted(points.values(), reverse=True) and sum(points.values()) == 3 * 82

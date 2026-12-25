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
  const rows = race.rows.map(({ name, colour, before }) => ({ name: new Float32Array(new Uint8Array(Buffer.from(name, "base64")).buffer), colour, before }));
  if (reload) {
    const saved = JSON.stringify(scores.save());
    scores = start();
    scores.restore(JSON.parse(saved));
  }
  await scores.addRace([rows, rows, rows], race.place);
  if (race.replaced !== undefined) scores.answerSwap(scores.openSwaps()[0], race.replaced);
  if (race.remove !== undefined) scores.removeRace(race.remove);
  out.push(race.asks ? scores.openSwaps().map(({ seat, choices }) => ({ seat, choices })) : players ? scores.playerScores() : scores.teams());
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
        ([PAIRS, [*PAIRS[1:-1], "Ann", "Toadette"], [*PAIRS[1:], "Ann"]], None, False, True),  # by a CPU, and comes back
        ([["Ann", "Xan", "Bob", "Zed", *PAIRS[4:]], ["Ann", "Abe", "Bob", "Zed", *PAIRS[4:]]], 2, False, None),  # Xan adds their tag
        ([PAIRS, ["Ann", *PAIRS[4:], "Bree", "Zed"]], None, False, True),  # Abe, Bob and Bea leave, and two join
        ([PAIRS, ["Gus", "Gil", "Hal", "Hope", "Ian", "Ivy", "Jo", "Jim", "Ken", "Kay", "Lou", "Ann"]], None, False, True),
        ([PAIRS, SWAPPED], FREE_FOR_ALL, False, False),
        ([["Ann", "Bob", "Cat", "Dan", "Eve", "Flo", "Gus", "Hal", "Ian", "Jo", "Kay", "Lou"]], None, False, False),
        ([FOURS, FOURS[::-1]], None, True, True),
    ],
    ids=["pairs", "disconnected", "replaced", "cpu", "added tag", "two at once", "new room", "ffa picked", "ffa", "team colours"],
)
def test_the_page_scores_teams_like_the_pc_program(
    orders: list[list[str]], size: int | None, coloured: bool, settles: bool | None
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
    # None means it's only clear after the last race.
    assert [teams is not None for teams in expected] == ([settles] * len(orders) if settles is not None else [False] * (len(orders) - 1) + [True])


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


def test_a_japanese_tag_counts_when_its_marks_are_missed() -> None:
    names = Names()
    rows = [picture(names.row(name)) for name in PAIRS]
    texts = ["\u3053\u307e", "\u3054\u307e", *PAIRS[2:]]
    races = [{"place": 1, "texts": texts, "rows": rows}] * 2
    assert run_page(None, races)[-1][0]["tag"] == "\u3054"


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


PEOPLE = ["Ann", "Bob", "Cat", "Dan", "Eve", "Flo", "Gus", "Hal", "Ian", "Jo", "Kay", "Lou"]


def play_free_for_all(orders: list[list[str]], reload: bool, size: int | None = FREE_FOR_ALL, **last: object) -> list:
    """What the page has after each race. `last` is added to the last one."""
    names, races = Names(), []
    for order in orders:
        rows = [names.row(name) for name in order] + [ResultsRow(np.zeros((33, 156)), None)] * (12 - len(order))
        races.append({"place": order.index("Ann") + 1, "texts": list(order), "rows": [picture(row) for row in rows]})
    races[-1].update(last)
    return run_page(size, races, reload, players=True)


def points_of(players: list[dict]) -> dict[str, int]:
    return {PEOPLE[player["index"]]: player["points"] for player in players}


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
@pytest.mark.parametrize("reload", [False, True])
@pytest.mark.parametrize("size", [FREE_FOR_ALL, None])
def test_a_cpu_scores_for_the_player_it_replaced(size: int | None, reload: bool) -> None:
    without = [name for name in PEOPLE if name != "Cat"]
    out = play_free_for_all([PEOPLE, without, [*without, "Toadette"], ["Toadette", *without], PEOPLE], reload, size)
    assert [points_of(players)["Cat"] for players in out] == [10, 11, 12, 27, 37]
    assert all(len(players) == 12 for players in out)
    assert sum(points_of(out[-1]).values()) == 5 * 82


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
@pytest.mark.parametrize("reload", [False, True])
def test_asks_who_was_replaced_when_two_leave_at_once(reload: bool) -> None:
    ten = [name for name in PEOPLE if name not in ("Cat", "Dan")]
    orders = [PEOPLE, ["Toadette", *ten, "Daisy"], ["Toadette", *ten, "Daisy"]]
    assert play_free_for_all(orders, reload, asks=True)[-1] == [{"seat": 2, "choices": [2, 3]}, {"seat": 3, "choices": [2, 3]}]
    guessed = points_of(play_free_for_all(orders, reload)[-1])
    assert (guessed["Cat"], guessed["Dan"]) == (10 + 30, 9 + 2)
    answered = points_of(play_free_for_all(orders, reload, replaced=3)[-1])
    assert (answered["Cat"], answered["Dan"]) == (10 + 2, 9 + 30)
    # Cat comes back, so only the races before that can be answered.
    back = [*orders, ["Cat", *ten, "Daisy"]]
    answered = points_of(play_free_for_all(back, reload, replaced=3)[-1])
    assert (answered["Cat"], answered["Dan"]) == (10 + 2 + 15, 9 + 30 + 1)


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
def test_whoever_left_first_is_replaced_first() -> None:
    no_cat = [name for name in PEOPLE if name != "Cat"]
    both = [name for name in no_cat if name != "Dan"]
    out = play_free_for_all([PEOPLE, no_cat, [*both, "Toadette"]], False)
    assert points_of(out[-1])["Cat"] == 10 + 1 + 2  # 11th, as Dan left during this race
    assert play_free_for_all([PEOPLE, no_cat, [*both, "Toadette"]], False, asks=True)[-1] == []


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
@pytest.mark.parametrize("reload", [False, True])
@pytest.mark.parametrize("bad", [0, 1, 2])
def test_a_deleted_race_is_taken_out(bad: int, reload: bool) -> None:
    """However late it's deleted, even if someone disconnected in it or was replaced after it."""
    names = Names()

    def race(order: list[str]) -> dict:
        rows = [names.row(name) for name in order] + [ResultsRow(np.zeros((33, 156)), None)] * (12 - len(order))
        return {"place": order.index("Ann") + 1, "texts": list(order), "rows": [picture(row) for row in rows]}

    orders = [PAIRS, SWAPPED, PAIRS[::-1]]
    kept = [race(order) for order in orders]
    races = [race(order) for order in orders]
    races.insert(bad, race(SWAPPED[:-1]))
    expected = run_page(2, kept, reload)[-1]
    assert expected is not None and sum(team["points"] for team in expected) == 3 * 82
    for when in range(bad, 4):
        played = [{**one, "remove": bad} if number == when else one for number, one in enumerate(races)]
        assert run_page(2, played, reload)[-1] == expected


TWINS = ["Ann", "Bob", "Bob", "Cat", "Dan", "Eve", "Flo", "Gus", "Hal", "Ian", "Jo", "Kay"]


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
@pytest.mark.parametrize(
    ("before", "expected"),
    [
        # The first Bob got 12 and the second 10. Then a Bob is 1st (15), and the other is 3rd (10).
        ((10, 12), [22, 25]),
        ((12, 10), [20, 27]),
        ((9, 11), [22, 25]),  # everyone lost a point, because someone left
        ((25, 22), [22, 25]),  # the race's points are already on
        ((None, 12), [22, 25]),  # the unread one has to be the other Bob
        ((None, 10), [20, 27]),
        ((10, None), [22, 25]),
        ((0, 12), [22, 25]),  # one came back, which starts them from 0
        ((0, 10), [20, 27]),
        ((None, None), [20, 27]),  # goes by the names
        ((40, 60), [20, 27]),
    ],
    ids=[
        "swapped", "same order", "a point less", "already added", "one unread", "one unread, other one", "one unread, swapped", "back from 0", "back from 0, same order", "unread", "far off",
    ],
)
def test_the_page_tells_the_same_names_apart_by_their_totals(before: tuple[int | None, int], expected: list[int]) -> None:
    names = Names()
    first = [{**picture(names.row(name)), "before": 0} for name in TWINS]
    order = ["Bob", "Ann", "Bob", *TWINS[3:]]
    points = [15, 12, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
    added = before == (25, 22)
    totals = [before[0], 15 + (12 if added else 0), before[1], *(p * (2 if added else 1) for p in points[3:])]
    second = [{**picture(names.row(name)), "before": total} for name, total in zip(order, totals)]
    races = [{"place": 1, "texts": TWINS, "rows": first}, {"place": 2, "texts": order, "rows": second}]
    for reload in (False, True):
        scores = {player["index"]: player["points"] for player in run_page(FREE_FOR_ALL, races, reload, players=True)[-1]}
        assert sorted([scores[1], scores[2]]) == expected
        assert scores[0] == 27

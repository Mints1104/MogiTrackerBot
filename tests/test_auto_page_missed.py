"""Working out the 12p races the Auto mode page missed, like when it's started after race 1 (auto_js/missed_races.js). These play
made-up mogis, and check the scores against what everyone really got."""
from __future__ import annotations

import json
from typing import Any

import pytest

from tests.auto_mode_helpers import EMPTY_ROW, NODE, PAIRS, SAMPLES, Names, rgba, run_node, sample_frame

pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node.js")
POINTS = [15, 12, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
ELEVEN_LEFT = [13, 11, 9, 8, 7, 6, 5, 4, 3, 2, 1]  # what the game gives once someone has left
SCRIPT = """
import { readFileSync } from "node:fs";
const { TeamScores } = await import(process.argv[1] + "team_scores.js");
const { steps, size, reload } = JSON.parse(readFileSync(0));
let texts = [];
const start = () => new TeamScores(async () => texts.shift());
let scores = start();
scores.teamSize = size;
const out = [];
for (const step of steps) {
  if (reload) {
    const saved = JSON.stringify(scores.save());
    scores = start();
    scores.restore(JSON.parse(saved));
  }
  let filled = null;
  if (step.fill) filled = scores.fillGaps(step.fill);
  else if (step.remove !== undefined) scores.removeRace(step.remove);
  else {
    texts = [...step.texts];
    const rows = step.rows.map(({ name, before }) => ({ name: new Float32Array(new Uint8Array(Buffer.from(name, "base64")).buffer), colour: null, before }));
    await scores.addRace([rows, rows, rows], step.place);
  }
  out.push({ filled, races: scores.raceCount, gaps: scores.gaps.length, guessed: scores.guessed, teams: scores.teams(), players: scores.playerScores().map(({ points }) => points) });
}
console.log(JSON.stringify(out));
"""


class Mogi:
    """A 12p mogi. `points` is what everyone has for Lounge, and `shown` what the game says."""

    def __init__(self, people: list[str] = PAIRS) -> None:
        self.people = people
        self.points = dict.fromkeys(people, 0)
        self.shown = dict.fromkeys(people, 0)
        self.steps: list[dict[str, Any]] = []
        self.missed: list[dict[str, int]] = []
        self.names = Names()

    def race(self, order: list[str], seen: bool = True, counted: int = 0, unread: str | None = None) -> None:
        """A race that finished in this order. Anyone else disconnected, and starts from 0 if they come back. `counted` is how
        many of its points are in the totals already, and `unread` whose total can't be read."""
        gone = [name for name in self.people if name not in order]
        if seen:
            rows = []
            for name, points in zip(order, POINTS):
                before = None if name == unread else self.shown[name] + min(counted, points)
                rows.append({**self.names.row(name).as_json(), "before": before})
            rows += [{**EMPTY_ROW.as_json(), "before": None}] * len(gone)
            self.steps.append({"place": order.index("Ann") + 1, "texts": order, "rows": rows})
        else:
            self.missed.append({"id": len(self.missed) + 1, "placement": order.index("Ann") + 1 if "Ann" in order else 12})
        for name, points, shown in zip(order, POINTS, ELEVEN_LEFT if len(gone) == 1 else POINTS):
            self.points[name] += points
            self.shown[name] += shown
        for name in gone:
            self.points[name] += 1
            self.shown[name] = 0

    def fill(self, missed: list[dict[str, int]] | None = None) -> None:
        self.steps.append({"fill": self.missed if missed is None else missed})

    def teams(self) -> dict[str, int]:
        return {tag: sum(points for name, points in self.points.items() if name[0] == tag) for tag in "ABCDEF"}

    def play(self, size: int | None = None, reload: bool = False) -> list[dict[str, Any]]:
        return run_node(SCRIPT, json.dumps({"steps": self.steps, "size": size, "reload": reload}).encode())


def tags(teams: list[dict[str, Any]] | None) -> dict[str, int] | None:
    return None if teams is None else {team["tag"]: team["points"] for team in teams}


MIXED = ["Dee", "Ann", "Fay", "Bob", "Cat", "Ed", "Abe", "Flo", "Cy", "Eve", "Bea", "Dan"]
OTHER = ["Cy", "Eve", "Ann", "Dan", "Bea", "Flo", "Ed", "Fay", "Dee", "Bob", "Abe", "Cat"]


@pytest.mark.parametrize("reload", [False, True])
@pytest.mark.parametrize("late", [False, True], ids=["typed before race 2 ends", "typed after race 3"])
@pytest.mark.parametrize("counted", [0, 3, 15])
def test_starting_after_race_1(reload: bool, late: bool, counted: int) -> None:
    mogi = Mogi()
    mogi.race(MIXED, seen=False)
    mogi.race(OTHER, counted=counted)
    if not late:
        mogi.fill()
    mogi.race(PAIRS)
    if late:
        mogi.fill()
    last = mogi.play(reload=reload)[-1]
    assert tags(last["teams"]) == mogi.teams() and sum(mogi.teams().values()) == 3 * 82
    assert (last["races"], last["guessed"], last["gaps"]) == (3, False, 0)


@pytest.mark.parametrize("reload", [False, True])
@pytest.mark.parametrize("gone", ["Dan", "Ann"])
def test_someone_who_disconnected_in_race_1_gets_a_point(gone: str, reload: bool) -> None:
    """They're back on 0, and everyone else has fewer points than Lounge gives."""
    mogi = Mogi()
    mogi.race([name for name in MIXED if name != gone], seen=False)
    mogi.race(OTHER)
    mogi.fill()
    last = mogi.play(reload=reload)[-1]
    assert mogi.points[gone] == 1 + POINTS[OTHER.index(gone)]
    assert tags(last["teams"]) == mogi.teams() and not last["guessed"]


@pytest.mark.parametrize("returns", [False, True])
def test_someone_this_page_never_saw_still_counts(returns: bool) -> None:
    """They disconnected in race 1 and weren't back for race 2, so it's their team that's a player short."""
    mogi = Mogi()
    without = [name for name in OTHER if name != "Dan"]
    mogi.race([name for name in MIXED if name != "Dan"], seen=False)
    mogi.race(without)
    mogi.fill()
    mogi.race(PAIRS if returns else without)
    last = mogi.play()[-1]
    assert tags(last["teams"]) == mogi.teams() and sum(mogi.teams().values()) == 3 * 82


def test_a_whole_team_this_page_never_saw_hides_the_scores() -> None:
    mogi = Mogi()
    ten = [name for name in OTHER if name[0] != "D"]
    mogi.race(MIXED, seen=False)
    mogi.race(ten)
    mogi.fill()
    assert mogi.play(size=2)[-1]["teams"] is None


def test_two_who_disconnected_both_get_a_point() -> None:
    mogi = Mogi()
    mogi.race(MIXED[:10], seen=False)
    mogi.race(OTHER)
    mogi.fill()
    assert tags(mogi.play()[-1]["teams"]) == mogi.teams()


def test_a_total_that_cannot_be_read_is_what_is_left() -> None:
    mogi = Mogi()
    mogi.race(MIXED, seen=False)
    mogi.race(OTHER, unread="Cat")
    mogi.fill()
    last = mogi.play()[-1]
    assert tags(last["teams"]) == mogi.teams() and not last["guessed"]


@pytest.mark.parametrize("reload", [False, True])
def test_races_missed_later_on(reload: bool) -> None:
    """Two in a row, then another one, all typed at the end."""
    mogi = Mogi()
    mogi.race(PAIRS)
    mogi.race(MIXED, seen=False)
    mogi.race(OTHER, seen=False)
    mogi.race(PAIRS[::-1])
    mogi.race(OTHER, seen=False)
    mogi.race(MIXED)
    mogi.fill()
    last = mogi.play(reload=reload)[-1]
    assert tags(last["teams"]) == mogi.teams() and last["races"] == 6 and not last["guessed"]
    assert last["filled"] == [{"at": 2, "ids": [3]}, {"at": 1, "ids": [1, 2]}]
    assert last["players"] == sorted(mogi.points.values(), reverse=True)


def test_points_are_a_guess_if_someone_left_during_a_few_missed_races() -> None:
    mogi = Mogi()
    mogi.race([name for name in MIXED if name != "Dan"], seen=False)
    mogi.race(PAIRS, seen=False)
    mogi.race(OTHER)
    mogi.fill()
    last = mogi.play()[-1]
    assert last["guessed"] and last["races"] == 3 and sum(tags(last["teams"]).values()) == 3 * 82
    assert all(abs(points - mogi.teams()[tag]) <= 15 for tag, points in tags(last["teams"]).items())


@pytest.mark.parametrize("missed", [[{"id": 1, "placement": 5}], [{"id": 1, "placement": 2}, {"id": 2, "placement": 2}]], ids=["wrong place", "one too many"])
def test_nothing_is_added_when_it_does_not_match_what_the_user_typed(missed: list[dict[str, int]]) -> None:
    mogi = Mogi()
    mogi.race(MIXED, seen=False)
    mogi.race(OTHER)
    mogi.fill(missed)
    mogi.fill()  # once it's fixed
    wrong, right = mogi.play()[1:]
    assert (wrong["filled"], wrong["races"], wrong["gaps"]) == ([], 1, 1)
    assert tags(right["teams"]) == mogi.teams()


@pytest.mark.parametrize("reload", [False, True])
@pytest.mark.parametrize("seen", [1, 4])
@pytest.mark.parametrize("missed", [1, 2])
@pytest.mark.parametrize("gone", [None, "Dan"])
def test_a_race_missed_right_after_a_new_room(seen: int, missed: int, gone: str | None, reload: bool) -> None:
    mogi = Mogi()
    for order in [PAIRS, MIXED, OTHER, PAIRS[::-1]][:seen]:
        mogi.race(order)
    mogi.shown = dict.fromkeys(PAIRS, 0)
    for order in ([name for name in OTHER if name != gone], MIXED)[:missed]:
        mogi.race(order, seen=False)
    mogi.race(MIXED[::-1])
    mogi.fill()
    mogi.race(PAIRS)
    last = mogi.play(reload=reload)[-1]
    assert last["races"] == seen + missed + 2
    if missed == 2 and gone:
        assert last["guessed"] and sum(tags(last["teams"]).values()) == last["races"] * 82
    else:
        assert tags(last["teams"]) == mogi.teams() and not last["guessed"]


def test_a_race_missed_right_before_a_new_room_stays_missing() -> None:
    mogi = Mogi()
    mogi.race(PAIRS)
    mogi.race(MIXED, seen=False)
    mogi.shown = dict.fromkeys(PAIRS, 0)
    mogi.race(OTHER)
    mogi.fill()
    last = mogi.play()[-1]
    assert (last["filled"], last["races"]) == ([], 2)


def test_nothing_was_missed_after_a_new_room() -> None:
    """Everyone just starts from 0 again."""
    mogi = Mogi()
    mogi.race(PAIRS)
    mogi.shown = dict.fromkeys(PAIRS, 0)
    mogi.race(MIXED)
    mogi.race(OTHER)
    assert [step["gaps"] for step in mogi.play()] == [0, 0, 0]


def test_a_missed_race_can_be_deleted_again() -> None:
    mogi, only = Mogi(), Mogi()
    mogi.race(MIXED, seen=False)
    mogi.race(OTHER)
    mogi.fill()
    mogi.steps.append({"remove": 0})
    only.race(OTHER)
    last = mogi.play()[-1]
    assert tags(last["teams"]) == only.teams() and last["races"] == 1


@pytest.mark.parametrize("first", [["Ann", "Bob", "Cat"], ["Ann", "Cat", "Bob"]])
def test_the_same_names_are_told_apart_after_a_missed_race(first: list[str]) -> None:
    """Two Bobs: one has 12 points and the other 9. The missed race can only add up with the right one of them in each row."""
    people = ["Ann", "Bob", "Cat", "Bob2", "Eve", "Flo", "Gus", "Hal", "Ian", "Jo", "Kay", "Lou"]
    mogi = Mogi(people)
    mogi.names.row("Bob")
    mogi.names._pictures["Bob2"] = mogi.names._pictures["Bob"]
    mogi.race(people)
    mogi.race([*people[4:], "Cat", "Bob2", "Ann", "Bob"], seen=False)
    mogi.race([*first, "Bob2", *people[4:]])
    mogi.fill()
    last = mogi.play(size=1)[-1]
    assert last["players"] == sorted(mogi.points.values(), reverse=True) and not last["guessed"]


RECORDED = """
import { readFileSync } from "node:fs";
const { TeamScores } = await import(process.argv[1] + "team_scores.js");
const { findPlace } = await import(process.argv[1] + "recognise.js");
const { readResults } = await import(process.argv[1] + "standings.js");
const { counts, skips } = %s, all = readFileSync(0), size = 1280 * 720 * 4;
let at = 0;
const races = counts.map((count) => {
  const pictures = Array.from({ length: count }, () => all.subarray(at, at += size)), places = pictures.map((data) => findPlace(data));
  const first = places.findIndex((place, i) => place && place === places[i - 1]), place = places[first];
  return { place, rows: pictures.slice(first, first + 3).filter((_, i) => places[first + i] === place).map(readResults) };
});
const out = [];
for (const skip of skips) {
  const scores = new TeamScores(async () => "");
  scores.teamSize = 1;
  for (const [number, { rows, place }] of races.entries()) if (!skip.includes(number + 1)) await scores.addRace(rows, place);
  if (skip.length) scores.fillGaps(skip.map((number) => ({ id: number, placement: races[number - 1].place })));
  out.push({ races: scores.raceCount, players: scores.playerScores().map(({ points }) => points) });
}
console.log(JSON.stringify(out));"""


@pytest.mark.skipif(not (SAMPLES / "names.json").is_file(), reason="needs the game pictures, which aren't in the repo")
@pytest.mark.parametrize("prefix", ["ffa", "pairs", "team"])
def test_recorded_mogis_come_out_the_same_with_races_missed(prefix: str) -> None:
    paths = [sorted(SAMPLES.glob(f"{prefix}{number:02d}_result_*")) for number in range(1, 13)]
    skips = [[], *([number] for number in range(1, 12)), [1, 2], [1, 2, 3], [1, 6], [1, 2, 8, 9]]
    if prefix == "team":
        skips.remove([5])  # the room was remade right after it
    setup = {"counts": [len(files) for files in paths], "skips": skips}
    full, *others = run_node(RECORDED % json.dumps(setup), rgba([sample_frame(path, 840, 20) for files in paths for path in files]))
    assert full["races"] == 12
    assert others == [full] * len(others)

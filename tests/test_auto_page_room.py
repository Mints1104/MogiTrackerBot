"""Team scores in a 24p mogi (auto_js/room_scores.js), which come from everyone's totals on the map before each race. These play
made-up mogis with people leaving, coming back and being replaced, and check every team against what they really scored."""
from __future__ import annotations

import base64
import json
import random
import shutil
import subprocess
from collections import Counter
from typing import Any

import pytest

from mogi_tracker.dashboard import AUTO_JS
from mogi_tracker.points import POINTS_BY_GAMEMODE
from tests.auto_mode_helpers import SAMPLES, Names

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node.js")
SCRIPT = """
import { readFileSync } from "node:fs";
const { RoomScores } = await import(process.argv[1]);
const { size, screens, pictures, reload, answers, again } = JSON.parse(readFileSync(0));
const decoded = Object.entries(pictures).map(([name, text]) => [name, new Float32Array(new Uint8Array(Buffer.from(text, "base64")).buffer)]);
const known = Object.fromEntries(decoded);
const start = () => new RoomScores(async (picture) => decoded.find(([, other]) => other.every((ink, i) => Math.abs(ink - picture[i]) < 0.01))[0]);
let scores = start();
scores.teamSize = size;
const out = [];
for (const { rows, final, results, remove } of screens) {
  for (let i = 0; i < (results ? again : 1); i++) if (results) scores.addRaceList(results.map((row) => ({ ...row, name: known[row.name] })));
  if (remove?.when === "before map") scores.removeRace(remove.race);
  const early = { races: scores.raceCount, teams: scores.teams(), players: scores.playerScores() };
  if (reload) {
    const saved = JSON.stringify(scores.save());
    scores = start();
    scores.restore(JSON.parse(saved));
  }
  const result = await scores.addStandings(rows.map((row) => ({ ...row, name: known[row.name] })), final);
  if (remove?.when === "after map") scores.removeRace(remove.race);
  out.push({ early, result, races: scores.raceCount, teams: scores.teams(), guessed: scores.guessed, players: scores.playerScores(), names: scores.players.map(({ picture }) => decoded.find(([, other]) => other.every((ink, i) => Math.abs(ink - picture[i]) < 0.01))?.[0]), doubts: structuredClone(scores.openDoubts()) });
}
for (const [doubt, at, value] of answers) scores.answerDoubt(scores.openDoubts()[doubt], at, value);
console.log(JSON.stringify([...out, { teams: scores.teams() }]));
"""
PAIRS = [f"{letter}{end}" for letter in "ABCDEFGHIJKL" for end in ("nn", "ob")]


class Room:
    """A 24p mogi. `points` is what each seat has really scored, and `shown` what the game says."""

    def __init__(self, names: list[str] = PAIRS) -> None:
        self.names = list(names)
        self.points = [0] * 24
        self.shown = [0] * 24
        self.cpus: set[int] = set()
        self.screens: list[dict[str, Any]] = []
        self.results: list[dict[str, Any]] = []
        self._random = random.Random(5)

    def race(self, quit_race: tuple[int, ...] = (), order: list[int] | None = None) -> None:
        """Everyone's shown points go up, except for those who leave before the end."""
        order = order or self._random.sample(range(24), 24)
        self.results = [
            {"name": self.names[seat], "before": self.shown[seat], "gain": points} for points, seat in zip(POINTS_BY_GAMEMODE[24], order)
        ]
        for points, seat in zip(POINTS_BY_GAMEMODE[24], order):
            self.points[seat] += points
            if seat not in quit_race:
                self.shown[seat] += points

    def join(self, seat: int, name: str, cpu: bool = False, shown: int = 0) -> None:
        self.names[seat] = name
        self.shown[seat] = shown
        self.cpus = self.cpus | {seat} if cpu else self.cpus - {seat}

    def new_room(self) -> None:
        """Someone makes a new room, so the game starts again from 0."""
        self.shown = [0] * 24

    def delete_last(self) -> None:
        """The latest race didn't count."""
        for row in self.results:
            self.points[self.names.index(row["name"])] -= row["gain"]

    def show(self, final: bool = False, spots: list[int] | None = None, results: bool = False, remove: tuple[int, str] | None = None) -> None:
        """The map, or the final screen. `results` is whether the race's own results were read before it."""
        rows = [{"name": self.names[i], "total": self.shown[i], "own": i == 0, "cpu": i in self.cpus} for i in spots or range(24)]
        if final:
            rows.sort(key=lambda row: -row["total"])
        self.screens.append({"rows": rows, "final": final, "results": self.results if results else None,
                             "remove": remove and {"race": remove[0], "when": remove[1]}})

    def teams(self, size: int = 2) -> dict[int, int]:
        return {start // size: sum(self.points[start:start + size]) for start in range(0, 24, size)}

    def play(self, size: int | None = None, reload: bool = False, answers: list | None = None, lookalike: tuple[str, str] | None = None, again: int = 1) -> list[dict[str, Any]]:
        names = Names()
        used = dict.fromkeys(row["name"] for screen in self.screens for row in screen["rows"])
        drawn = {name: names.row(name).name for name in used}
        if lookalike:
            one, other = lookalike
            drawn[one] = drawn[other] * 0.75 + drawn[one] * 0.25
        pictures = {name: base64.b64encode(name_picture.astype("<f4").tobytes()).decode() for name, name_picture in drawn.items()}
        body = {"size": size, "screens": self.screens, "pictures": pictures, "reload": reload, "answers": answers or [], "again": again}
        done = subprocess.run(
            [NODE, "--input-type=module", "-e", SCRIPT, (AUTO_JS / "room_scores.js").as_uri()],
            input=json.dumps(body), capture_output=True, encoding="utf-8", timeout=60,
        )
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)


def points_of(teams: list[dict[str, Any]], tags: str = "ABCDEFGHIJKL") -> dict[int, int]:
    assert [team["points"] for team in teams] == sorted((team["points"] for team in teams), reverse=True)
    return {tags.index(team["tag"]): team["points"] for team in teams}


@pytest.mark.parametrize("reload", [False, True])
def test_a_whole_mogi_adds_up(reload: bool) -> None:
    room, expected = Room(), []
    room.show()  # everyone has 0 before race 1
    for race in range(1, 13):
        room.race()
        room.show(final=race == 12)
        expected.append(room.teams())
    out = room.play(reload=reload)
    assert out[0]["result"] == "same" and out[0]["teams"] is None
    assert [points_of(step["teams"]) for step in out[1:13]] == expected
    assert [step["races"] for step in out[1:13]] == list(range(1, 13)) and sum(expected[-1].values()) == 1728
    assert [team["tag"] for team in out[-1]["teams"] if team["own"]] == ["A"]


def test_people_who_leave_keep_their_points() -> None:
    room = Room()
    for _ in range(4):
        room.race()
        room.show()
    room.race(quit_race=(5,))  # quits the race but stays in the lobby
    room.show()
    room.race(quit_race=(9,))  # disconnects, and is back before the next race
    room.join(9, room.names[9])
    room.show()
    room.race()
    room.show()
    room.race(quit_race=(12,))  # a CPU takes over for two races
    room.join(12, "Daisy", cpu=True)
    room.show()
    room.race()
    room.show()
    room.join(12, PAIRS[12])
    room.race()
    room.show()
    room.race(quit_race=(17,))  # a substitute with the same tag plays the rest
    room.join(17, "Izzy")
    room.show()
    room.race()
    room.show(final=True)
    for reload in (False, True):
        out = room.play(reload=reload)
        assert [step["result"] for step in out[:-1]] == ["added"] * 12
        assert points_of(out[-1]["teams"]) == room.teams()
        assert not out[-2]["doubts"] and not out[-2]["guessed"]


def test_a_cpu_that_took_over_shows_its_points() -> None:
    room = Room()
    room.race()
    room.show()
    order = [seat for seat in range(24) if seat not in (4, 7)] + [4, 7]
    room.race(quit_race=(4, 7), order=order)
    room.join(4, "Daisy", cpu=True, shown=2)
    room.join(7, PAIRS[7])
    room.show()
    out = room.play()
    assert points_of(out[-1]["teams"]) == room.teams() and not out[1]["doubts"]


def test_a_cpu_can_carry_on_from_the_players_total() -> None:
    room = Room()
    for _ in range(4):
        room.race()
        room.show()
    room.race(quit_race=(5,))  # leaves in the race, and is back on 0
    room.shown[5] = 0
    room.join(12, "Spike", cpu=True, shown=room.points[12])  # leaves after it
    room.show()
    out = room.play()
    assert not out[-2]["doubts"]
    assert points_of(out[-1]["teams"]) == room.teams()


def test_asks_who_got_what_when_two_teams_lose_someone_in_one_race() -> None:
    room = Room()
    room.race()
    room.show()
    order = [seat for seat in range(24) if seat not in (4, 7)]
    room.race(quit_race=(4, 7), order=[*order[:18], 7, *order[18:], 4])  # 7 gets 3 and 4 gets 1
    room.show()
    [doubt] = room.play()[1]["doubts"]
    assert sorted(doubt["values"]) == [1, 3] and doubt["race"] == 2
    out = room.play(answers=[[0, doubt["seats"].index(7), 3]])
    assert points_of(out[-1]["teams"]) == room.teams()

    # Teammates' points go to the same team either way.
    room = Room()
    room.race()
    room.show()
    room.race(quit_race=(4, 5))
    room.show()
    out = room.play()
    assert points_of(out[-1]["teams"]) == room.teams() and not out[1]["doubts"]


@pytest.mark.parametrize("reload", [False, True])
def test_the_results_show_who_got_what(reload: bool) -> None:
    room = Room()
    room.show()
    room.race()
    room.show(results=True)
    order = [seat for seat in range(24) if seat not in (4, 7)]
    room.race(quit_race=(4,), order=[*order, 4, 7])  # 4 leaves after the race, and a CPU takes over
    room.join(4, "Fish", cpu=True)
    room.show(results=True)
    order = [seat for seat in range(24) if seat not in (4, 17)]
    room.race(quit_race=(4, 17), order=[*order, 17, 4])  # 17 leaves during this one, and 4 is back after it
    room.join(4, PAIRS[4])
    room.join(17, PAIRS[17])
    room.show(results=True)
    out = room.play(reload=reload)
    assert [step["result"] for step in out[1:-1]] == ["added"] * 3 and not out[-2]["doubts"]
    assert {player["index"]: player["points"] for player in out[-2]["players"]} == dict(enumerate(room.points))
    # Without them, the page has to ask.
    room.screens[-1]["results"] = None
    assert len(room.play()[-2]["doubts"]) == 1


@pytest.mark.parametrize("reload", [False, True])
def test_scores_right_after_each_race(reload: bool) -> None:
    room, expected = Room([*PAIRS[:22], "L", "L"]), []  # two teammates can't be told apart, but their team can
    room.show()
    for race in range(1, 13):
        room.race(quit_race=(5, 8) if race == 4 else ())  # they leave during it, and are back for the next
        room.show(final=race == 12, results=True)
        expected.append(room.teams())
    out = room.play(reload=reload)[1:-1]
    assert [step["early"]["races"] for step in out] == [step["races"] for step in out] == list(range(1, 13))
    assert [points_of(step["early"]["teams"]) for step in out] == expected
    assert [points_of(step["teams"]) for step in out] == expected and not out[-1]["doubts"]


@pytest.mark.parametrize("reload", [False, True])
@pytest.mark.parametrize("when", ["before map", "after map"])
@pytest.mark.parametrize("bad", [1, 5])
@pytest.mark.parametrize("new_room", [True, False])
@pytest.mark.parametrize("results", [True, False])
def test_a_deleted_race_is_taken_out(reload: bool, when: str, bad: int, new_room: bool, results: bool) -> None:
    if when == "after map" and new_room and not results:
        pytest.skip("nothing showed what they got in it, so it was never in the scores")
    room = Room()
    room.show()
    for race in range(1, 14):  # one of them doesn't count
        room.race()
        if race == bad:
            room.delete_last()
            if new_room:
                room.new_room()
        room.show(final=race == 13, results=results, remove=(bad, when) if race == bad else None)
    out = room.play(reload=reload)
    assert out[bad + 1]["races"] == bad
    assert out[-2]["races"] == 12 and points_of(out[-1]["teams"]) == room.teams() and not out[-2]["guessed"]


@pytest.mark.parametrize("remove", [(1, 1, "before map"), (1, 1, "after map"), (2, 1, "after map"), (4, 1, "after map")])
@pytest.mark.parametrize("newcomers", [0, 1, 3])
def test_a_new_room_after_the_next_map(remove: tuple[int, int, str], newcomers: int) -> None:
    """Race 1 counts in the game and shows on the next map, but someone leaves then. So there's a new room, where someone
    else can have joined, and the race is deleted sooner or later."""
    at, race, when = remove
    room = Room()

    def show(**more: Any) -> None:
        room.show(**more, remove=(race, when) if len(room.screens) == at else None)

    show()
    room.race(quit_race=(17,))
    show(results=True)
    room.delete_last()
    room.new_room()
    for seat, name in list(zip((9, 14, 20), ("Emma", "Hugo", "Kit")))[:newcomers]:
        room.names[seat] = name
    show()
    for _ in range(3):
        room.race()
        show(results=True)
    out = room.play(size=1)
    assert out[-2]["races"] == 3 and not out[-2]["doubts"]
    assert sorted((player["points"] for player in out[-2]["players"]), reverse=True) == sorted(room.points, reverse=True)


def test_an_earlier_race_can_be_deleted() -> None:
    room = Room()
    for race in range(1, 5):
        room.race()
        if race == 2:
            room.delete_last()
        room.show(remove=(2, "after map") if race == 4 else None)
    room.race()
    room.show()
    out = room.play()
    assert out[-2]["races"] == 4 and points_of(out[-1]["teams"]) == room.teams()


@pytest.mark.parametrize("results", [True, False])
def test_a_new_room_carries_on_from_the_points_so_far(results: bool) -> None:
    room = Room()
    for _ in range(3):
        room.race()
        room.show(results=results)
    room.new_room()  # someone left before the race's results
    room.names[9] = "Emma"
    order = random.Random(2).sample(range(24), 24)
    room.show(spots=order)
    for _ in range(2):
        room.race()
        room.show(results=results)
    out = room.play()
    assert [step["races"] for step in out[:-1]] == [1, 2, 3, 3, 4, 5]
    assert points_of(out[-1]["teams"]) == room.teams() and not out[-2]["doubts"]


def test_someone_can_be_swapped_before_race_1() -> None:
    room = Room()
    room.show()
    room.names[9] = "Emma"
    room.show()
    room.race()
    room.show()
    out = room.play()
    assert [step["races"] for step in out[:-1]] == [0, 0, 1] and points_of(out[-1]["teams"]) == room.teams()


def test_results_seen_twice_count_once() -> None:
    room = Room()
    room.show()
    for _ in range(3):
        room.race()
        room.show(results=True)
    out = room.play(again=2)
    assert [step["early"]["races"] for step in out[:-1]] == [0, 1, 2, 3] and points_of(out[-1]["teams"]) == room.teams()


def test_carries_on_when_a_map_cannot_be_read() -> None:
    room = Room()
    room.show()
    for race in range(1, 5):
        room.race(quit_race=(9,) if race == 2 else ())
        room.show(results=True)
        if race in (2, 3):
            room.screens[-1]["rows"][23]["total"] = None
    out = room.play()
    assert [step["result"] for step in out[:-1]] == ["same", "added", "covered", "covered", "added"]
    # 9 lost their points from race 2, which only the maps show. So race 3 has to wait for one.
    assert [step["early"]["races"] for step in out[:-1]] == [0, 1, 2, 3, 4]
    assert points_of(out[-1]["teams"]) == room.teams()


def test_results_missing_too_much_wait_for_the_map() -> None:
    room = Room()
    room.show()
    room.race()
    room.show(results=True)
    room.race()
    room.show(results=True)
    results = room.screens[-1]["results"]
    room.screens[-1]["results"] = [row for row in results if row["gain"] not in (15, 1)]  # on different teams
    out = room.play()
    assert out[2]["early"]["races"] == 1 and out[2]["early"]["teams"] == out[1]["teams"]
    assert out[2]["races"] == 2 and points_of(out[2]["teams"]) == room.teams()
    room.screens[-1]["results"] = [row for row in results if row["gain"] != 15]  # one missing player got what's left
    assert points_of(room.play()[2]["early"]["teams"]) == room.teams()


def test_results_that_could_be_either_player_still_ask() -> None:
    room = Room([*PAIRS[:4], "L", *PAIRS[5:7], "L", *PAIRS[8:]])  # two with one name, on different teams
    room.show()
    room.race(quit_race=(4, 7), order=[*(seat for seat in range(24) if seat not in (4, 7)), 4, 7])
    room.show(results=True)
    [doubt] = room.play(size=1)[-2]["doubts"]
    assert sorted(doubt["values"]) == [1, 2]


def test_substitutes_take_the_seat_with_their_tag() -> None:
    room = Room()
    room.race()
    room.show()
    room.race(quit_race=(3, 20))
    room.join(3, "Kim")  # the list could put them in each other's spots
    room.join(20, "Bea")
    room.names[3], room.names[20] = "Bea", "Kim"
    room.show()
    room.race()
    room.show()
    out = room.play()
    assert out[-2]["result"] == "added" and {team["tag"] for team in out[-1]["teams"]} == set("ABCDEFGHIJKL")


@pytest.mark.parametrize("size", [None, 2])
@pytest.mark.parametrize("cpu", [False, True])
def test_someone_who_comes_back_with_their_tag_on(size: int | None, cpu: bool) -> None:
    room, expected = Room([*PAIRS[:17], "Cesar", *PAIRS[18:]]), []  # the second I forgot their tag, so there are three Cs
    room.show()
    room.race(quit_race=(17,))
    if cpu:
        room.join(17, "Daisy", cpu=True)
        room.show()
        room.race(quit_race=(17,))
    room.join(17, "Iob")
    room.show()
    for race in range(3):
        expected.append(room.teams())
        room.race()
        room.show(final=race == 2)
    expected.append(room.teams())
    out = room.play(size, reload=True)
    assert all(step["teams"] is None for step in out[:2 if cpu else 1])
    assert [points_of(step["teams"]) for step in out[-5:-1]] == expected


def test_a_new_order_does_not_mix_up_names_that_look_alike() -> None:
    # Someone left, which moved everyone, and "C" was where "E" had been. Their totals tell them apart.
    room = Room([*PAIRS[:4], "C", "Cob", *PAIRS[6:8], "E", "Eob", *PAIRS[10:]])
    room.show()
    for _ in range(3):
        room.race()
        room.show()
    room.race(quit_race=(15,), order=[8, *(seat for seat in range(24) if seat not in (4, 8)), 4])
    room.join(15, "Spike", cpu=True, shown=room.points[15])
    spots = list(range(24))
    spots[4], spots[8] = 8, 4
    room.show(spots=spots)
    out = room.play(lookalike=("E", "C"))
    assert out[-2]["result"] == "added" and out[-2]["races"] == 4 and not out[-2]["guessed"]
    assert {player["index"]: player["points"] for player in out[-2]["players"]} == dict(enumerate(room.points))


def test_two_teammates_with_the_same_name() -> None:
    # The final screen is in a new order, so only their points can tell the two called "L" apart.
    room = Room([*PAIRS[:22], "L", "L"])
    room.show()
    for race in range(1, 13):
        room.race(order=[23, *range(22), 22] if race == 12 else [22, 23, *range(22)] if race % 2 else [23, 22, *range(22)])
        room.show(final=race == 12)
    assert room.points[23] > room.points[22]
    out = room.play()
    assert out[-2]["result"] == "added" and out[-2]["races"] == 12
    assert points_of(out[-1]["teams"]) == room.teams()


def test_catches_up_after_missing_a_map() -> None:
    room = Room()
    room.race()
    room.show()
    for _ in range(2):
        room.race()
    room.show()
    room.race()
    room.show()
    out = room.play()
    assert [step["races"] for step in out[:-1]] == [1, 3, 4]
    assert points_of(out[-1]["teams"]) == room.teams()


def test_totals_that_cannot_be_right_change_nothing() -> None:
    room = Room()
    room.race()
    room.show()
    room.race()
    room.show()
    good = json.loads(json.dumps(room.screens[-1]))
    room.screens[-1]["rows"][6]["total"] += 6  # misread
    covered = json.loads(json.dumps(good))
    covered["rows"][23]["total"] = None
    room.screens += [covered, good, good]
    out = room.play()
    assert [step["result"] for step in out[:-1]] == ["added", "unclear", "covered", "added", "same"]
    assert out[1]["teams"] == out[2]["teams"] == out[0]["teams"]
    assert points_of(out[-1]["teams"]) == room.teams()


def test_teams_with_the_same_first_letter() -> None:
    names = ["MKann", "MKbob", "MOcat", "MOdan", *PAIRS[:10], *PAIRS[14:24]]
    room = Room(names)
    for _ in range(2):
        room.race()
        room.show()
    out = room.play()
    tags = Counter(team["tag"] for team in out[-1]["teams"])
    assert {"MK", "MO"} <= set(tags) and len(tags) == 12
    found = {team["tag"]: team["points"] for team in out[-1]["teams"]}
    assert (found["MK"], found["MO"]) == (room.teams()[0], room.teams()[1])


@pytest.mark.parametrize("size", [3, 4, 6])
def test_bigger_teams(size: int) -> None:
    letters = "ABCDEFGH"[:24 // size]
    room = Room([f"{letter}{end}" for letter in letters for end in ("nn", "ob", "ip", "us", "ez", "yo")[:size]])
    room.race()
    room.show()
    assert points_of(room.play()[-1]["teams"]) == room.teams(size)


def test_a_free_for_all_has_no_teams() -> None:
    names = ["seri", "Sora", "nte", "Leaf", "yusi", "Meru", "Sunk", "Fire", "krom", "onar", "bind", "Rasu", "Knoc", "Nemo", "Gilg", "Erwa",
             "Vani", "Drea", "poxe", "Unkn", "Sesa", "came", "Balu", "monz"]
    room = Room(names)
    room.race()
    room.show()
    assert room.play()[-1]["teams"] is None and room.play(size=1)[-1]["teams"] is None


def test_a_free_for_all_shows_every_player() -> None:
    room = Room()
    room.show()
    room.race()
    room.show()
    room.race(quit_race=(3, 8))
    room.join(3, "CPU", cpu=True)
    room.join(8, "CPU2", cpu=True)
    room.show()
    last = room.play(size=1)[-2]  # the one after it is for answers
    assert [player["index"] for player in last["players"] if player["own"]] == [0]
    points = {player["index"]: player["points"] for player in last["players"]}
    assert sum(points.values()) == 288 and all(points[seat] == room.points[seat] for seat in range(24) if seat not in (3, 8))
    # Nobody can know which of the two got what, so the player is asked, even though there are no teams.
    assert [sorted(doubt["seats"]) for doubt in last["doubts"]] == [[3, 8]]


@pytest.mark.parametrize("size", [None, 1])
def test_a_cpu_never_replaces_a_name_in_a_free_for_all(size: int | None) -> None:
    names = ["seri", "Sora", "nte", "Leaf", "yusi", "Meru", "Sunk", "Fire", "krom", "onar", "bind", "Rasu", "Knoc", "Nemo", "Gilg", "Erwa",
             "Vani", "Drea", "poxe", "Unkn", "Sesa", "came", "Balu", "monz"]
    room = Room(names)
    room.show()
    room.race()
    room.show()
    room.race(quit_race=(12,))
    room.join(12, "Nabbit")  # a CPU that the page takes for a player
    room.show()
    room.race()
    room.show(final=True)
    last = room.play(size=size, reload=True)[-2]
    assert last["names"] == names
    assert {player["index"]: player["points"] for player in last["players"]} == dict(enumerate(room.points))


def test_a_new_room_starts_again() -> None:
    first, second = Room(), Room([f"{name[0]}{end}" for name, end in zip(PAIRS, ["xx", "yy"] * 12)])
    first.race()
    first.show()
    second.race()
    second.show()
    first.screens += second.screens
    out = first.play()
    assert out[1]["races"] == 1 and points_of(out[-1]["teams"]) == second.teams()


READ_SCRIPT = """
import { readFileSync } from "node:fs";
const { readMapStandings, readFinalStandings, readRaceList } = await import(process.argv[1]);
const data = new Uint8ClampedArray(readFileSync(0)), show = (rows) => rows && rows.map(({ total, own, cpu }) => [total, own, cpu]);
console.log(JSON.stringify([show(readMapStandings(data)), show(readFinalStandings(data)), readRaceList(data).map(({ before, gain }) => [before, gain])]));
"""
# These were recorded with overlays covering a few players, so those have to come back as unreadable.
MAP_TOTALS = [51, 44, 49, 63, 63, 40, 35, 46, 64, 50, 32, None, 38, 54, 41, 50, 53, 61, 38, 60, 48, 48, 38, None]
SCROLLING = [[23, 4], [39, 4], [23, 3], [31, 3], [5, 3], [26, 2], [18, 2], [0, 1]]  # from before the race, and what they got
FINAL_TOTALS = [90, 88, 84, 83, 83, 82, None, 78, 78, 77, 72, 72, 71, 71, 69, 68, 67, 66, 64, 64, 61, 55, 55, 51]


def test_gains_come_from_the_order() -> None:
    script = "const { gainsInOrder } = await import(process.argv[1]);" + """
const lists = JSON.parse(process.argv[2]);
console.log(JSON.stringify(lists.map((gains) => gainsInOrder(gains.map((gain, row) => ({ row, gain }))))));"""
    lists = {
        (15, 12, 10, 9, None, None, None, 7, 7): [15, 12, 10, 9, 9, 8, 8, 7, 7],
        (9, 9, 5, 8, 7, 7, 6): [9, 9, 8, 8, 7, 7, 6],  # one misread
        (2, 2, 1): [2, 2, 1],
        (None, 1): [None, None],
        (14, 11, 9, 8, 8, 7, 7, 6, 6, 5, 5, 5, 4): [None] * 13,  # already being added to the totals
    }
    done = subprocess.run(
        [NODE, "--input-type=module", "-e", script, (AUTO_JS / "standings.js").as_uri(), json.dumps(list(lists))],
        capture_output=True, encoding="utf-8", timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == list(lists.values())


@pytest.mark.skipif(not (SAMPLES / "24p_map.png").is_file(), reason="needs the game pictures, which aren't in the repo")
def test_reads_totals_from_the_game() -> None:
    from PIL import Image

    def read(name: str) -> list:
        data = Image.open(SAMPLES / name).convert("RGBA").tobytes()
        done = subprocess.run([NODE, "--input-type=module", "-e", READ_SCRIPT, (AUTO_JS / "standings.js").as_uri()], input=data, capture_output=True, timeout=60)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    on_map, not_final, no_list = read("24p_map.png")
    assert [total for total, _, _ in on_map] == MAP_TOTALS and not any(cpu for _, _, cpu in on_map) and not_final is None and not no_list
    not_map, final, _ = read("24p_final.png")
    assert [total for total, _, _ in final] == FINAL_TOTALS and [own for _, own, _ in final].index(True) == 4
    assert read("24p_results.png")[:2] == [None, None]
    # The results as they scroll past. The "+4" for 18th is too faint to read, but it's between 17th and 19th.
    if (SAMPLES / "24p_scrolling.png").is_file():
        assert read("24p_scrolling.png")[2] == SCROLLING

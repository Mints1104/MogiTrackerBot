"""Team scores in a 12p mogi (auto_js/team_scores.js), worked out from the tags in made-up names."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from tests.auto_mode_helpers import EMPTY_ROW, NODE, PAIRS, SAMPLES, Names, ResultsRow, rgba, run_node, sample_frame

pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node.js")
FREE_FOR_ALL = 1
SCRIPT = """
import { readFileSync } from "node:fs";
const { TeamScores } = await import(process.argv[1] + "team_scores.js");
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
  if (race.format !== undefined) scores.setFormat(race.format);
  if (race.move) scores.movePlayer(...race.move);
  out.push(race.asks ? scores.openSwaps().map(({ seat, choices }) => ({ seat, choices })) : players ? scores.playerScores() : scores.teams());
}
console.log(JSON.stringify(out));
"""
SWAPPED = [*PAIRS[6:], *PAIRS[:6]]
FOURS = [f"{team}{number}" for number in "1234" for team in "ABC"]
COLOURS = {"A": "Red", "B": "Blue", "C": "Green", "D": "Yellow"}


def run_page(size: int | None, races: list[dict], reload: bool = False, players: bool = False) -> list:
    """The teams (or `players`) after each race, from the page's script. `reload` saves and restores the scores before
    each one."""
    return run_node(SCRIPT, json.dumps({"size": size, "races": races, "reload": reload, "players": players}).encode())


def race_of(names: Names, order: list[str], own: str = "Ann", coloured: bool = False, **extra: object) -> dict:
    """A race that finished in this order. Anyone missing has disconnected. `extra` is what else happens after it."""
    rows = [names.row(name, COLOURS[name[0]] if coloured else None) for name in order] + [EMPTY_ROW] * (12 - len(order))
    return {"place": order.index(own) + 1, "texts": list(order), "rows": [row.as_json() for row in rows], **extra}


def totals(teams: list[dict] | None) -> dict[str, int] | None:
    return None if teams is None else {team["tag"]: team["points"] for team in teams}


FIRST = {"A": 27, "B": 19, "C": 15, "D": 11, "E": 7, "F": 3}


@pytest.mark.parametrize(
    ("orders", "size", "coloured", "expected"),
    [
        ([PAIRS, SWAPPED, PAIRS[::-1]], None, False, [
            FIRST, {"A": 38, "D": 38, "B": 26, "E": 26, "C": 18, "F": 18}, {"D": 53, "E": 45, "F": 45, "A": 41, "B": 33, "C": 29},
        ]),
        ([PAIRS, SWAPPED[:-1], SWAPPED[:-1]], None, False, [  # someone disconnects
            FIRST, {"A": 38, "D": 38, "B": 26, "E": 26, "C": 18, "F": 18}, {"D": 65, "A": 49, "E": 45, "B": 33, "F": 33, "C": 21},
        ]),
        # Someone is replaced.
        ([PAIRS, [*PAIRS[:-1], "Fred"]], 2, False, [FIRST, {"A": 54, "B": 38, "C": 30, "D": 22, "E": 14, "F": 6}]),
        ([PAIRS, [*PAIRS[1:-1], "Ann", "Toadette"], [*PAIRS[1:], "Ann"]], None, False, [  # by a CPU, and comes back
            FIRST, {"A": 44, "B": 41, "C": 32, "D": 24, "E": 16, "F": 7}, {"B": 63, "A": 60, "C": 49, "D": 37, "E": 25, "F": 12},
        ]),
        # Xan adds their tag.
        ([["Ann", "Xan", "Bob", "Zed", *PAIRS[4:]], ["Ann", "Abe", "Bob", "Zed", *PAIRS[4:]]], 2, False, [
            None, {"A": 54, "#2": 38, "C": 30, "D": 22, "E": 14, "F": 6},
        ]),
        # Abe, Bob and Bea leave, and two join.
        ([PAIRS, ["Ann", *PAIRS[4:], "Bree", "Zed"]], None, False, [FIRST, {"A": 44, "C": 37, "D": 28, "B": 23, "E": 20, "F": 12}]),
        ([PAIRS, ["Gus", "Gil", "Hal", "Hope", "Ian", "Ivy", "Jo", "Jim", "Ken", "Kay", "Lou", "Ann"]], None, False, [
            FIRST, {"G": 27, "H": 19, "I": 15, "J": 11, "K": 7, "#6": 3},
        ]),
        ([PAIRS, SWAPPED], FREE_FOR_ALL, False, [None, None]),
        ([["Ann", "Bob", "Cat", "Dan", "Eve", "Flo", "Gus", "Hal", "Ian", "Jo", "Kay", "Lou"]], None, False, [None]),
        ([FOURS, FOURS[::-1]], None, True, [{"A": 33, "B": 27, "C": 22}, {"A": 55, "C": 55, "B": 54}]),
        ([[*PAIRS[:-1], "Zed"]], None, False, [{**{tag: FIRST[tag] for tag in "ABCDE"}, "#6": 3}]),
        ([["Ann", "abe", "bob", "Bea", *PAIRS[4:]]], None, False, [FIRST]),
    ],
    ids=[
        "pairs", "disconnected", "replaced", "cpu", "added tag", "two at once", "new room", "ffa picked", "ffa", "team colours",
        "two left over", "capitals and small letters",
    ],
)
@pytest.mark.parametrize("reload", [False, True])
def test_adds_up_each_team(orders: list[list[str]], size: int | None, coloured: bool, expected: list, reload: bool) -> None:
    names, own = Names(), "A1" if coloured else "Ann"
    found = run_page(size, [race_of(names, order, own, coloured) for order in orders], reload)
    assert [totals(teams) for teams in found] == expected
    for teams in found:
        if teams is not None:
            assert [team["tag"] for team in teams if team["own"]] == ["A" if "A" in totals(teams) else "#6"]


FFA = ["Ann", "Bob", "Cat", "Dan", "Eve", "Flo", "Gus", "Hal", "Ian", "Jo", "Kay", "Lou"]


@pytest.mark.parametrize("reload", [False, True])
@pytest.mark.parametrize(
    ("coloured_race", "yellow"), [(11, 8), (11, 6), (1, 8), (1, 11)], ids=["uneven", "even", "first race", "one other"]
)
def test_scenery_that_looks_like_team_colours_makes_no_teams(coloured_race: int, yellow: int, reload: bool) -> None:
    """On Bowser's Castle, a free for all got a yellow and a red team."""
    names, races = Names(), []
    for number in range(1, 13):
        race = race_of(names, FFA[number % 12 :] + FFA[: number % 12])
        if number == coloured_race:
            for place, row in enumerate(race["rows"]):
                row["colour"] = "Yellow" if place < yellow else "Red"
        races.append(race)
    assert run_page(None, races, reload) == [None] * 12


def test_team_colours_still_count_when_the_first_race_had_none() -> None:
    names = Names()
    unclear = ["Qa", "Wb", "Ec", "Rd", "Ta", "Yb", "Uc", "Id", "Oa", "Pb", "Sc", "Fd"]  # no tags to go by
    races = [race_of(names, FOURS, "A1", coloured, texts=unclear) for coloured in (False, True, True)]
    for race in races:
        for row, name in zip(race["rows"], unclear):
            row["name"] = names.row(name).as_json()["name"]
    found = [totals(teams) for teams in run_page(None, races)]
    assert found[0] is None
    assert set(found[2]) == {"Red", "Blue", "Green"}


def test_a_team_named_after_its_colour_gets_its_tag_once_that_is_clear() -> None:
    names = Names()
    unclear = [{"A1": "Qa", "A2": "Wb", "A3": "Ec", "A4": "Rd"}.get(name, name) for name in FOURS]
    races = [race_of(names, FOURS, "A1", True, texts=texts) for texts in (unclear, FOURS, FOURS)]
    assert [set(totals(teams)) for teams in run_page(None, races, reload=True)] == [{"Red", "B", "C"}, {"Red", "B", "C"}, {"A", "B", "C"}]


def test_letters_that_look_the_same_in_the_game_make_one_tag() -> None:
    # How "I", "I д[Lex]" and "Int50Times" were read in a real 3v3.
    order = [f"{team}{number}" for number in "123" for team in "ABCD"]
    texts = [{"A1": "1", "A2": "aLex]", "A3": "Int5oTimes"}.get(name, name) for name in order]
    [teams] = run_page(3, [race_of(Names(), order, "A1", True, texts=texts)])
    assert set(totals(teams)) == {"I", "B", "C", "D"}


@pytest.mark.parametrize(("size", "small_ls", "foot", "tag"), [(2, 1, False, "I"), (2, 1, True, "L"), (3, 2, False, "I"), (3, 2, True, "L")])
def test_a_small_l_is_an_i_unless_a_teammate_has_a_capital_l(size: int, small_ls: int, foot: bool, tag: str) -> None:
    # "le" and "ILoveToBag" were read as "LE" and "ILoveToBag" in a real 2v2.
    letters, names = "ABCDEF"[: 12 // size], Names()
    order = [f"{team}{number}" for number in range(size) for team in letters]
    texts = [("LE" if int(name[1]) < small_ls else "ILove") if name[0] == "A" else name for name in order]
    race = race_of(names, order, "B1", texts=texts)
    for name, row in zip(order, race["rows"]):
        if name[0] == "A":  # a stroke, with the foot of an L if it has one
            picture = names.row(name).name.copy()
            picture[:, :22] = 0
            picture[7:20, 4:8] = 1
            if foot:
                picture[17:20, 4:14] = 1
            row["name"] = ResultsRow(picture, None).as_json()["name"]
    [teams] = run_page(size, [race])
    assert set(totals(teams)) == {tag, *letters[1:]}


def test_a_z_is_told_from_a_japanese_ko_by_its_strokes() -> None:
    """A blurred Z was read as こ in a real 2v2. The marks of a ご fill the gap between its strokes, but don't join them."""
    script = """
const { firstLetter, isJoined } = await import(process.argv[1] + "team_scores.js"), { NAME } = await import(process.argv[1] + "recognise.js");
const drawn = (...boxes) => {
  const picture = new Float32Array(NAME.width * NAME.height);
  for (const [left, right, top, bottom] of boxes) for (let y = top; y < bottom; y++) for (let x = left; x < right; x++) picture[y * NAME.width + x] = 1;
  return isJoined(firstLetter(picture));
};
const top = [3, 17, 6, 10], bottom = [3, 17, 19, 23], diagonal = Array.from({ length: 9 }, (_, i) => [12 - i, 16 - i, 10 + i, 11 + i]);
console.log(JSON.stringify([drawn(top, bottom, ...diagonal), drawn(top, bottom), drawn(top, bottom, [14, 17, 10, 14], [3, 7, 13, 19]), drawn()]));"""
    assert run_node(script) == [True, False, False, False]


@pytest.mark.parametrize("gone", [1, 2])
def test_a_whole_mogi_adds_up_to_984_even_when_players_disconnect(gone: int) -> None:
    """With two gone at once it's a point less for each race they miss: both still get 1."""
    names, races = Names(), []
    for race in range(1, 13):
        order = PAIRS[race % 12 :] + PAIRS[: race % 12]
        races.append(race_of(names, [name for name in order if race < 7 or name not in ("Bob", "Flo")[:gone]]))
    assert sum(totals(run_page(None, races)[-1]).values()) == 984 - 6 * (gone - 1)


def test_the_format_can_be_changed_and_players_moved() -> None:
    names = Names()
    # Picked the wrong one, so race 1 still counts.
    assert totals(run_page(FREE_FOR_ALL, [race_of(names, PAIRS, format=2)])[0]) == FIRST
    unclear = [*PAIRS[:9], "Abby", "Flo", "Fay"]  # three with A, and one with E
    moved = run_page(None, [race_of(names, unclear), race_of(names, unclear), race_of(names, unclear, move=[9, "E"])])
    assert [totals(teams) for teams in moved[:2]] == [None, None] and totals(moved[2])["E"] == (4 + 3) * 3


@pytest.mark.skipif(not Path("C:/Windows/Fonts/YuGothB.ttc").exists(), reason="needs a Japanese font")
@pytest.mark.parametrize("tags", ["あかさたなは", "アカサタナハ", "はばほぼまも", "ß★♪あカA", "シツソンノメ"])
def test_tags_that_cannot_be_read_still_make_teams(tags: str) -> None:
    font = ImageFont.truetype("C:/Windows/Fonts/YuGothB.ttc", 21)

    def row(name: str) -> ResultsRow:
        image = Image.new("L", (156, 33))
        ImageDraw.Draw(image).text((2, 3), name, font=font, fill=255)
        return ResultsRow(np.asarray(image) / 255, None)

    rows = [row(tag + rest).as_json() for rest in ("Kyoko", "まりお") for tag in tags]
    [teams] = run_page(None, [{"place": 1, "texts": [""] * 24, "rows": rows}])
    assert sorted(totals(teams).values()) == sorted(a + b for a, b in zip([15, 12, 10, 9, 8, 7], [6, 5, 4, 3, 2, 1]))


@pytest.mark.skipif(not (SAMPLES / "names.json").is_file(), reason="needs the game pictures, which aren't in the repo")
@pytest.mark.parametrize(
    ("mode", "prefix", "races"),
    [("team colours", "team", "team_races.json"), ("tags only", "team", "team_races.json"), ("2v2", "pairs", "pairs_races.json"), ("free for all", "ffa", None)],
)
def test_recorded_scores_match_the_game(mode: str, prefix: str, races: str | None) -> None:
    script = """
import { readFileSync } from "node:fs";
const { TeamScores } = await import(process.argv[1] + "team_scores.js");
const { findPlace, readRows } = await import(process.argv[1] + "recognise.js");
const { texts, counts, coloured } = %s, all = readFileSync(0), size = 1280 * 720 * 4;
const scores = new TeamScores(async () => texts[scores.raceCount].shift()), out = [];
let at = 0;
for (const count of counts) {
  const pictures = Array.from({ length: count }, () => all.subarray(at, at += size)), places = pictures.map((data) => findPlace(data));
  const first = places.findIndex((place, i) => place && place === places[i - 1]), place = places[first];
  const rows = pictures.slice(first, first + 3).filter((_, i) => places[first + i] === place).map(readRows);
  if (!coloured) for (const row of rows.flat()) row.colour = null;
  await scores.addRace(rows, place);
  out.push({ place, teams: scores.teams(), players: scores.players.length });
}
console.log(JSON.stringify(out));"""
    paths = [sorted(SAMPLES.glob(f"{prefix}{number:02d}_result_*")) for number in range(1, 13)]
    frames = [sample_frame(path, 840, 20) for files in paths for path in files]
    texts = json.loads((SAMPLES / "names.json").read_text(encoding="utf-8"))[mode]
    setup = {"texts": texts, "counts": [len(files) for files in paths], "coloured": mode != "tags only"}
    after = run_node(script % json.dumps(setup), rgba(frames))
    assert after[-1]["players"] == 12
    if races is None:
        assert [race["teams"] for race in after] == [None] * 12
        return
    assert [race["place"] for race in after] == [place for _, place in json.loads((SAMPLES / races).read_text())]
    if mode == "2v2":  # the Lounge table, with one player gone for the last race
        assert [team["points"] for team in after[-1]["teams"]] == [182, 171, 170, 165, 155, 141]
        return
    # What the game showed. It started again from 0 after race 5, when the room was remade.
    assert totals(after[0]["teams"]) == {"M": 21, "W": 26, "A": 27, "R": 8}
    assert totals(after[1]["teams"]) == {"M": 52, "W": 39, "A": 45, "R": 28}
    assert totals(after[4]["teams"]) == {"M": 104, "W": 107, "A": 99, "R": 100}
    assert totals(after[11]["teams"]) == {"M": 104 + 118, "W": 107 + 169, "A": 99 + 139, "R": 100 + 148}


def test_the_page_names_a_team_once_its_tag_can_be_read() -> None:
    names = Names()
    rows = [names.row(name).as_json() for name in PAIRS]
    # The first race reads the "A" team as two different letters.
    races = [{"place": 1, "texts": texts, "rows": rows} for texts in (["Qnn", "4be", *PAIRS[2:]], PAIRS, PAIRS)]
    assert [teams[0]["tag"] for teams in run_page(None, races)] == ["#1", "#1", "A"]


@pytest.mark.parametrize("texts, tag", [
    (["TVC", "10200bye"], "1"),  # how "1 VC" and "10200 bye" were read in a real 2v2 with a T team
    (["XVC", "10200bye"], "#1"),  # no X team, so either could be right
])
def test_a_tag_another_team_has_is_a_wrong_read(texts: list[str], tag: str) -> None:
    names = Names()
    rows = [names.row(name).as_json() for name in PAIRS]
    races = [{"place": 1, "texts": [*texts, "Tieuntigre", "Thrive", *PAIRS[4:]], "rows": rows}] * 3
    assert [teams[0]["tag"] for teams in run_page(None, races)] == [tag] * 3


def test_the_page_can_name_a_team_after_a_japanese_tag() -> None:
    names = Names()
    rows = [names.row(name).as_json() for name in PAIRS]
    texts = ["\u3046\u306b", "\u3046\u307f", *PAIRS[2:]]
    races = [{"place": 1, "texts": texts, "rows": rows}] * 2
    assert run_page(None, races)[-1][0]["tag"] == "\u3046"


def test_a_japanese_tag_counts_when_its_marks_are_missed() -> None:
    names = Names()
    rows = [names.row(name).as_json() for name in PAIRS]
    texts = ["\u3053\u307e", "\u3054\u307e", *PAIRS[2:]]
    races = [{"place": 1, "texts": texts, "rows": rows}] * 2
    assert run_page(None, races)[-1][0]["tag"] == "\u3054"


@pytest.mark.parametrize("people, teams", [
    # A real free for all, where 9 players shared a first letter with someone.
    ("Mints Baveux ErwanH JulusM Amphinobi Bjorkinglt a-hisa J4M ASuka Facundo Mitya Taha", False),
    ("Ann Abe Bob Bea Cat Cy Dan Dee Eve Ed Flo Gus", True),  # 2v2, with one tag that can't be matched
    ("Ann Abe Ali Bob Bea Ben Cat Cy Col Dan Eve Flo", True),  # 3v3
    ("Ann Abe Ali Ada Bob Bea Ben Bo Cat Dan Eve Flo", True),  # 4v4
    ("Ann Abe Bob Bea Cat Cy Dan Dee Eve Ed Flo", True),  # 2v2, with someone missing
    ("Ann Abe Ali Ada Bob Bea Ben Bo Cat Cy Col", True),  # 4v4, with someone missing
    ("Ann Abe Ali Ada Bob Bea Ben Cat Cy Dan Eve Flo", False),
])
def test_teams_need_first_letters_that_make_even_teams(people: str, teams: bool) -> None:
    script = """
import { readFileSync } from "node:fs";
const { Player, looksLikeTeams } = await import(process.argv[1] + "team_scores.js");
const { names, texts } = JSON.parse(readFileSync(0, "utf8"));
const players = names.map((name, i) => {
  const bytes = Buffer.from(name, "base64");
  return Object.assign(new Player(new Float32Array(new Uint8Array(bytes).buffer)), { readings: new Map([[texts[i], 1]]) });
});
console.log(JSON.stringify(looksLikeTeams({ teamSize: null, players, places: new Map(players.map((_, i) => [i + 1, i])) })));"""
    names, texts = Names(), people.split()
    data = {"names": [names.row(name).as_json()["name"] for name in texts], "texts": texts}
    assert run_node(script, json.dumps(data).encode()) is teams


@pytest.mark.parametrize("reload", [False, True])
def test_a_free_for_all_shows_every_player(reload: bool) -> None:
    """Someone who disconnects and comes back keeps the points the game took from them."""
    names = Names()
    people = ["Ann", "Bob", "Cat", "Dan", "Eve", "Flo", "Gus", "Hal", "Ian", "Jo", "Kay", "Lou"]
    races = []
    for order in (people, [name for name in people if name != "Cat"], people[::-1]):
        rows = [names.row(name) for name in order] + [EMPTY_ROW] * (12 - len(order))
        races.append({"place": order.index("Ann") + 1, "texts": list(order), "rows": [row.as_json() for row in rows]})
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
        rows = [names.row(name) for name in order] + [EMPTY_ROW] * (12 - len(order))
        races.append({"place": order.index("Ann") + 1, "texts": list(order), "rows": [row.as_json() for row in rows]})
    races[-1].update(last)
    return run_page(size, races, reload, players=True)


def points_of(players: list[dict]) -> dict[str, int]:
    return {PEOPLE[player["index"]]: player["points"] for player in players}


@pytest.mark.parametrize("reload", [False, True])
@pytest.mark.parametrize("size", [FREE_FOR_ALL, None])
def test_a_cpu_scores_for_the_player_it_replaced(size: int | None, reload: bool) -> None:
    without = [name for name in PEOPLE if name != "Cat"]
    out = play_free_for_all([PEOPLE, without, [*without, "Toadette"], ["Toadette", *without], PEOPLE], reload, size)
    assert [points_of(players)["Cat"] for players in out] == [10, 11, 12, 27, 37]
    assert all(len(players) == 12 for players in out)
    assert sum(points_of(out[-1]).values()) == 5 * 82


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


def test_whoever_left_first_is_replaced_first() -> None:
    no_cat = [name for name in PEOPLE if name != "Cat"]
    both = [name for name in no_cat if name != "Dan"]
    out = play_free_for_all([PEOPLE, no_cat, [*both, "Toadette"]], False)
    assert points_of(out[-1])["Cat"] == 10 + 1 + 2  # 11th, as Dan left during this race
    assert play_free_for_all([PEOPLE, no_cat, [*both, "Toadette"]], False, asks=True)[-1] == []


@pytest.mark.parametrize("reload", [False, True])
@pytest.mark.parametrize("bad", [0, 1, 2])
def test_a_deleted_race_is_taken_out(bad: int, reload: bool) -> None:
    """However late it's deleted, even if someone disconnected in it or was replaced after it."""
    names = Names()

    def race(order: list[str]) -> dict:
        rows = [names.row(name) for name in order] + [EMPTY_ROW] * (12 - len(order))
        return {"place": order.index("Ann") + 1, "texts": list(order), "rows": [row.as_json() for row in rows]}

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
    first = [{**names.row(name).as_json(), "before": 0} for name in TWINS]
    order = ["Bob", "Ann", "Bob", *TWINS[3:]]
    points = [15, 12, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
    added = before == (25, 22)
    totals = [before[0], 15 + (12 if added else 0), before[1], *(p * (2 if added else 1) for p in points[3:])]
    second = [{**names.row(name).as_json(), "before": total} for name, total in zip(order, totals)]
    races = [{"place": 1, "texts": TWINS, "rows": first}, {"place": 2, "texts": order, "rows": second}]
    for reload in (False, True):
        scores = {player["index"]: player["points"] for player in run_page(FREE_FOR_ALL, races, reload, players=True)[-1]}
        assert sorted([scores[1], scores[2]]) == expected
        assert scores[0] == 27

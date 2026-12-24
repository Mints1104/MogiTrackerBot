from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from auto_mode import watch
from auto_mode.races import Race
from auto_mode.recognise import ResultsRow
from auto_mode.teams import FREE_FOR_ALL, TeamScores, parse_format
from auto_mode.watch import Watcher

SAMPLES = Path(watch.__file__).parent / "samples"
PAIRS = ["Ann", "Abe", "Bob", "Bea", "Cat", "Cy", "Dan", "Dee", "Eve", "Ed", "Flo", "Fay"]


class Names:
    """Made-up pictures of names, and a text reader that knows what each one says."""

    def __init__(self) -> None:
        self._pictures: dict[str, np.ndarray] = {}

    def row(self, name: str, colour: str | None = None) -> ResultsRow:
        if name not in self._pictures:
            pattern = np.random.default_rng(len(self._pictures)).random((11, 52)) > 0.5
            pattern[:, :7] = np.random.default_rng(1000 + ord(name[0])).random((11, 7)) > 0.5
            pattern[:, 7] = False
            self._pictures[name] = np.kron(pattern, np.ones((3, 3))).astype(float)
        return ResultsRow(self._pictures[name], colour)

    def read(self, picture: Image.Image) -> str:
        small = picture.crop((40, 40, 40 + 468, 40 + 99)).resize((156, 33))
        letters = 1 - np.asarray(small, float) / 255
        return max(self._pictures, key=lambda name: float((letters * (self._pictures[name] - 0.5)).sum()))


def play(scores: TeamScores, names: Names, order: list[str], own: str = "Ann", race: int = 1) -> list[str]:
    rows = [names.row(name) for name in order]
    rows += [ResultsRow(np.zeros((33, 156)), None)] * (12 - len(rows))
    return scores.add_race([rows] * 3, order.index(own) + 1, race)


def test_adds_up_pairs_by_their_tags() -> None:
    names = Names()
    scores = TeamScores(names.read)
    first = play(scores, names, PAIRS)
    assert "Team A: Ann, Abe" in first[0] and len(first) == 7
    assert first[-1].endswith("Teams: A 27 (you), B 19, C 15, D 11, E 7, F 3. You're 8 ahead.")
    second = play(scores, names, PAIRS[::-1], race=2)
    assert len(second) == 1 and second[0].endswith("You're level.")


def test_a_free_for_all_shows_no_teams() -> None:
    names = Names()
    scores = TeamScores(names.read)
    order = ["Ann", "Abe", "Bob", "Bea", "Cat", "Dan", "Eve", "Flo", "Gus", "Hal", "Ian", "Jo"]
    assert [play(scores, names, order, race=race) for race in (1, 2, 3)] == [[], [], []]


def test_two_players_left_over_are_a_team() -> None:
    names = Names()
    scores = TeamScores(names.read)
    play(scores, names, [*PAIRS[:-1], "Zed"])
    assert scores.settled and scores.totals()["#6"] == 3


def test_symbols_that_cannot_be_read_still_make_teams() -> None:
    names = Names()
    scores = TeamScores(lambda picture: {"ß": "", "あ": "D5"}.get(text := names.read(picture)[0], text))
    order = ["Ann", "ß1", "あ1", "Bob", "Cat", "Dan", "ß2", "Abe", "Bea", "Cy", "Dee", "あ2"]
    lines = play(scores, names, order)
    assert any(line.endswith("Team #2: 2nd and 7th in this race") for line in lines)
    assert scores.totals()["#2"] == 12 + 6
    assert len(scores.totals()) == 6 and sorted(scores.totals().values()) == sorted([20, 18, 11, 13, 11, 9])
    fixed = scores.correct("2nd = ss")
    assert "2nd is now in team SS" in fixed[0]


def test_capitals_and_small_letters_are_the_same_tag() -> None:
    names = Names()
    scores = TeamScores(names.read)
    play(scores, names, ["Ann", "abe", "bob", "Bea", *PAIRS[4:]])
    assert scores.totals()["A"] == 27 and scores.totals()["B"] == 19


@pytest.mark.skipif(not Path("C:/Windows/Fonts/YuGothB.ttc").exists(), reason="needs a Japanese font")
@pytest.mark.parametrize("tags", ["あかさたなは", "アカサタナハ", "はばほぼまも", "ß★♪あカA", "シツソンノメ"])
def test_japanese_pairs(tags: str) -> None:
    font = ImageFont.truetype("C:/Windows/Fonts/YuGothB.ttc", 21)

    def row(name: str) -> ResultsRow:
        image = Image.new("L", (156, 33))
        ImageDraw.Draw(image).text((2, 3), name, font=font, fill=255)
        return ResultsRow(np.asarray(image) / 255, None)

    scores = TeamScores(lambda picture: "")
    rows = [row(tag + rest) for rest in ("Kyoko", "まりお") for tag in tags]
    lines = scores.add_race([rows] * 3, 1, 1)
    assert "1st and 7th" in lines[0] and "6th and 12th" in lines[5]


def test_a_chosen_format_is_used_instead_of_guessing() -> None:
    assert [parse_format(text) for text in ("ffa", "2v2", " 3V3 ", "6", "2v2v2v2v2v2")] == [1, 2, 3, 6, 2]
    assert [parse_format(text) for text in ("5v5", "2v3", "7th = W", "")] == [None] * 4

    names = Names()
    scores = TeamScores(names.read)
    scores.set_format(FREE_FOR_ALL)
    assert play(scores, names, PAIRS) == []
    assert "Format: 2v2" in (lines := scores.set_format(2))[0]  # picked the wrong one, so race 1 still counts
    assert "A 27 (you)" in lines[-1]

    # Most tags don't match, so without the format it would be taken for a free for all.
    scores = TeamScores(names.read)
    scores.set_format(2)
    order = ["Ann", "Abe", "Bob", "Bea", "Cat", "Dan", "Eve", "Flo", "Gus", "Hal", "Ian", "Jo"]
    assert play(scores, names, order) == []
    assert "aren't clear" in play(scores, names, order, race=2)[0]


def test_asks_about_unclear_teams_and_takes_a_correction() -> None:
    names = Names()
    scores = TeamScores(names.read)
    order = [*PAIRS[:9], "Abby", "Flo", "Fay"]  # three with A, and one with E
    assert play(scores, names, order) == []
    asked = play(scores, names, order, race=2)
    assert "aren't clear" in asked[0]
    assert play(scores, names, order, race=3) == []  # only asks once
    assert "like: Warren = W" in scores.correct("nonsense")[0]
    fixed = scores.correct("abby = e")
    assert "Abby is now in team E" in fixed[0] and "E 21" in fixed[-1]  # (4 + 3) x 3 races


def test_a_disconnected_player_gets_one_point_until_replaced() -> None:
    names = Names()
    scores = TeamScores(names.read)
    play(scores, names, PAIRS)
    eleven = [name for name in PAIRS if name != "Bob"]
    lines = play(scores, names, eleven, race=2)
    assert "Disconnected: Bob (+1)" in lines[0]
    # 1st and 2nd still get 15 and 12, and Bea moves up to 3rd's 10.
    assert scores.totals()["A"] == 27 * 2 and scores.totals()["B"] == 19 + 10 + 1
    assert sum(scores.totals().values()) == 82 * 2

    play(scores, names, eleven, race=3)
    assert scores.totals()["B"] == 30 + 11
    assert len(play(scores, names, [*eleven, "Ben"], race=4)) == 1  # Ben takes Bob's spot
    assert scores.totals()["B"] == 41 + 10 + 1  # Bea 3rd, Ben 12th
    assert "Disconnected: Bob" in play(scores, names, eleven, race=5)[0]
    assert len(scores.players) == 12


def test_a_whole_mogi_adds_up_to_984_and_says_when_it_does_not() -> None:
    names = Names()
    scores = TeamScores(names.read)
    for race in range(1, 13):
        order = PAIRS[race % 12 :] + PAIRS[: race % 12]
        line = play(scores, names, [name for name in order if race < 7 or name != "Bob"], race=race)[-1]
        assert "Check these" not in line
    assert sum(scores.totals().values()) == 984

    scores.reset()
    line = play(scores, names, PAIRS[:-1])[-1]  # Fay left before anyone could see their name
    assert "add up to 81, but should be 82" in line


def test_two_people_missing_the_same_race_makes_the_total_one_lower() -> None:
    names = Names()
    scores = TeamScores(names.read)
    play(scores, names, PAIRS)
    lines = play(scores, names, PAIRS[:10], race=2)
    assert "Flo, Fay (+1 each)" in lines[0]
    assert "Adds up to 163 instead of 164" in lines[1] and "Check these" not in lines[1]
    assert scores.totals()["F"] == 3 + 2


def test_handles_missed_races_and_new_rooms() -> None:
    names = Names()
    scores = TeamScores(names.read)
    play(scores, names, PAIRS)
    line = play(scores, names, PAIRS, race=3)[-1]  # race 2 was never seen
    assert line.endswith("(1 race missing)")
    lines = play(scores, names, ["Ann", *(f"{letter}{n}" for letter in "GHIJK" for n in "12"), "Abe"], race=4)
    assert "new players" in lines[0] and scores.totals()["A"] == 16


@pytest.mark.skipif(not SAMPLES.exists() or sys.platform != "win32", reason="needs the game pictures and Windows")
@pytest.mark.parametrize("mode", ["team colours", "tags only", "free for all"])
def test_recorded_scores_match_the_game(mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    if mode == "tags only":  # as in 2v2, where the game has no teams
        real = watch.read_rows
        monkeypatch.setattr(watch, "read_rows", lambda frame: [replace(row, colour=None) for row in real(frame)])
    prefix = "ffa" if mode == "free for all" else "team"
    shown: list[str] = []
    after = {}
    with watch.TextReader() as reader:
        watcher = Watcher(reader.read, shown.append)
        for number in range(1, 13):
            for second in range(4):
                watcher.tracker.see_map(number * 200 + second, "DK Pass")
            for path in sorted(SAMPLES.glob(f"{prefix}{number:02d}_result_*")):
                image = Image.new("RGB", (1280, 720), (40, 40, 40))
                image.paste(Image.open(path), (840, 20))
                watcher.look(np.asarray(image), number * 200 + 150)
            after[number] = watcher.teams.totals()
    assert len(watcher.races) == 12 and Race("DK Pass", None) not in watcher.races
    assert len(watcher.teams.players) == 12
    if mode == "free for all":
        assert not any("eam" in line for line in shown)
        return
    # What the game showed. It started again from 0 after race 5, when the room was remade.
    assert after[1] == {"M": 21, "W": 26, "A": 27, "R": 8}
    assert after[2] == {"M": 52, "W": 39, "A": 45, "R": 28}
    assert after[5] == {"M": 104, "W": 107, "A": 99, "R": 100}
    assert sum(after[12].values()) == 984 and not any("Check these" in line for line in shown)
    assert after[12] == {"M": 104 + 118, "W": 107 + 169, "A": 99 + 139, "R": 100 + 148}

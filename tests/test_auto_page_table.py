"""The Auto mode page's Lounge table (auto_js/lounge_table.js): matching the game's names to Lounge's, and the message it copies."""
from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any

import pytest

from mogi_tracker.dashboard import AUTO_JS

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node.js")
SCRIPT = """
import { readFileSync } from "node:fs";
const { readList, matchTeams, tableText } = await import(process.argv[1]);
const { list, players, table } = JSON.parse(readFileSync(0));
const read = readList(list);
console.log(JSON.stringify({ ...read, found: Object.fromEntries(matchTeams(players.map(([read, tag], index) => ({ index, read, tag })), read)), text: table && tableText(...table) }));
"""


def run(list_text: str, players: list[tuple[str, str | None]] = [], table: list[Any] | None = None) -> dict[str, Any]:
    data = json.dumps({"list": list_text, "players": players, "table": table})
    done = subprocess.run(
        [NODE, "--input-type=module", "-e", SCRIPT, (AUTO_JS / "lounge_table.js").as_uri()],
        input=data, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_lists_from_discord_become_names() -> None:
    assert run("1. Mints (7421 MMR)\n2) `10200 bye`\n\n- KuuNeru Engazer\nMints")["names"] == ["Mints", "10200 bye", "KuuNeru Engazer"]
    assert run("Mints, 10200 bye, Shin Yuna")["names"] == ["Mints", "10200 bye", "Shin Yuna"]


def test_names_the_game_cut_short_or_misread_are_matched() -> None:
    names = ["KuuNeru Engazer", "GucciFlipFlops", "Platicia", "たろう"]
    found = run("\n".join(names), [("GucciFlipF", None), ("KuuNeru En", None), ("P1aticia", None), ("たろう", None), ("Somebody", None)])["found"]
    assert found == {"0": "GucciFlipFlops", "1": "KuuNeru Engazer", "2": "Platicia", "3": "たろう"}


def test_team_tags_are_ignored_and_unclear_names_are_left_blank() -> None:
    found = run("Mints\nriverside\nyuuA\nyuuB", [("AY Mints", "AY"), ("Kriver", "K"), ("yuu", None), ("AY", "AY"), ("", None)])["found"]
    assert found == {"0": "Mints", "1": "riverside"}


def test_the_message_is_what_lounge_takes() -> None:
    rows = [{"name": "Shin Yuna", "points": 94}, {"name": "10200 bye", "points": 102}]
    assert run("", table=[1, "C", [{**row, "tag": None} for row in rows]])["text"] == "!submit 1 C\nShin Yuna 94\n10200 bye 102"


BOT_LIST = """Room 3 - Tier B
1. Fructidor, Super (9000 MMR)
2. Miguex, Teclado (8900 MMR)
3. Lost Lace, Shin Yuna (12,345 MMR)
4. crr, Mints (8500 MMR)"""


def test_the_bots_list_gives_the_tier_and_teams() -> None:
    read = run(BOT_LIST)
    assert read["tier"] == "B"
    assert read["teams"] == [["Fructidor", "Super"], ["Miguex", "Teclado"], ["Lost Lace", "Shin Yuna"], ["crr", "Mints"]]


def test_the_tier_is_found_below_other_text() -> None:
    for above in ("Mogi is starting\n\n", "\u200b\n", "\n"):
        read = run(above + "**Room 1 MMR: 9929 - Tier B**\n`1.` rq (14439 MMR)\n`2.` Kana Arima (13677 MMR)")
        assert (read["tier"], read["names"]) == ("B", ["rq", "Kana Arima"])


def test_the_last_player_in_a_free_for_all_is_whoever_is_left() -> None:
    players = [("YA", None), ("Mints", None), ("Kana Arima", None)]
    assert run("rq\nKana Arima\nMints", players)["found"] == {"0": "rq", "1": "Mints", "2": "Kana Arima"}
    # Two are left, or the list isn't the same size, so it can't tell.
    assert run("rq\nSomeone\nMints", players)["found"] == {"1": "Mints"}
    assert run("rq\nKana Arima\nMints\nzed", players)["found"] == {"1": "Mints", "2": "Kana Arima"}


def test_a_teammate_is_whoever_is_left_in_the_team() -> None:
    players = [("F Fructid", "F"), ("F zzz", "F"), ("MT", "MT"), ("MT abc", "MT"), ("LS Yuna", "LS"), ("LS Lost", "LS"), ("cm", "CM"), ("cm Mints", "CM")]
    # Nobody in the second team can be recognised, so they stay blank.
    assert run(BOT_LIST, players)["found"] == {
        "0": "Fructidor", "1": "Super", "4": "Shin Yuna", "5": "Lost Lace", "6": "crr", "7": "Mints",
    }


def test_matches_from_two_different_teams_are_left_blank() -> None:
    players = [("Fructidor", "A"), ("Miguex", "A"), ("xx", "B"), ("yy", "B"), ("Lost Lace", "C"), ("qq", "C"), ("Mints", "D"), ("ww", "D")]
    assert run(BOT_LIST, players)["found"] == {"4": "Lost Lace", "5": "Shin Yuna", "6": "Mints", "7": "crr"}


def test_teams_have_an_empty_line_between_them() -> None:
    rows = [("Fructidor", 79, "F"), ("Super", 78, "F"), ("Miguex", 85, "M"), ("Teclado", 73, "M")]
    text = run("", table=[2, "B", [{"name": name, "points": points, "tag": tag} for name, points, tag in rows]])["text"]
    assert text == "!submit 2 B\nFructidor 79\nSuper 78\n\nMiguex 85\nTeclado 73"


TYPING_SCRIPT = """
let focused = true, finished;
globalThis.localStorage = { getItem: () => null };
globalThis.document = { addEventListener() {}, getElementById: () => null, get activeElement() { return { closest: () => (focused ? {} : null) }; } };
console.error = () => {};
const { createLoungeTable } = await import(process.argv[1]);
const scores = { playerScores: () => [{ index: 0, points: 77 }], players: [{ readings: new Map([["Mints", 1]]) }] };
const table = createLoungeTable({ finished: () => finished, draw() {} });
finished = { mogi: 1, scores, room: 12, isFreeForAll: true };
await table.copy();  // the table for mogi 1 is on the page now
const typing = [table.isTyping()];
focused = false;
typing.push(table.isTyping());
focused = true;
finished = null;  // the next mogi started
typing.push(table.isTyping());
finished = { mogi: 2, scores, room: 12, isFreeForAll: true };
typing.push(table.isTyping());
console.log(JSON.stringify(typing));
"""


def test_the_table_is_only_kept_for_typing_until_the_next_mogi() -> None:
    done = subprocess.run(
        [NODE, "--input-type=module", "-e", TYPING_SCRIPT, (AUTO_JS / "lounge_table.js").as_uri()],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [True, False, False, False]

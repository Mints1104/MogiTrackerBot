"""Works out who's in which team from the tags in their names, and adds up each team's points.

A name looks the same every race, so players are recognised by a picture of their name. Teammates' names start with the
same tag, so teams are found by comparing pictures of the first letter. That works for symbols and Japanese too, which
the text reader can't read. Reading is for showing names, and for tags that mix capitals and small letters."""

from __future__ import annotations

import difflib
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import cached_property
from typing import Callable

import numpy as np
from PIL import Image

from auto_mode.recognise import TEAM_ROWS_NEEDED, ResultsRow, name_image
from mogi_tracker.points import POINTS_BY_GAMEMODE, placement_points

PLAYERS = 12
TEAM_SIZES = (2, 3, 4, 6)
FREE_FOR_ALL = 1
# The game has its own teams, with colours, for these. It has none for 2v2.
COLOURED_TEAM_SIZES = (3, 4, 6)
# Lounge scores a race as if the room was full: finishers get the usual points for their place, and whoever
# disconnected gets this.
DISCONNECTED_POINTS = 1
# What a race adds up to, so a 12-player mogi is 984. It's less when two or more people miss the same race: they
# still get 1 each, and the table is submitted with fewer points.
POINTS_PER_RACE = sum(POINTS_BY_GAMEMODE[PLAYERS])
# How alike two pictures of a name have to be to count as the same player, from 0 to 1. Some different names score
# higher (up to 0.76), so the best match always goes first.
SAME_NAME = 0.65
# How much of a name's height is compared. An overlay along the bottom of the screen can cover the rest in 12th.
COMPARED_HEIGHT = 25
# More new names than this in one race means it's a different room.
MOST_NEW_PLAYERS = 5
# Races in which each player's name is read, as some readings are wrong.
RACES_TO_READ = 4
# In a free for all a few names share a first letter by chance, so fewer than this many isn't a team event.
TAGGED_NEEDED = 9
# How wide the first letter can be, in pixels, and how alike two have to be. Teammates' are usually over 0.9, and
# different letters under 0.75.
LETTER_WIDTH = 20
SAME_LETTER = 0.77
# How much more alike each player has to be to their own team than to any other.
CLEAR_LEAD = 0.02
# When a player is back while whoever took over from them is still in the room, their spot is theirs again.
BACK_BONUS = 0.1
INDENT = " " * 9


@dataclass(eq=False)  # two players are never the same one, whatever they look like
class Player:
    picture: np.ndarray
    readings: Counter = field(default_factory=Counter)
    colours: Counter = field(default_factory=Counter)
    races_read: int = 0
    # The last race they finished, counting the ones seen here.
    last_race: int = 0
    # Set once the teams are known, or by the user.
    tag: str | None = None
    # The name of the CPU or substitute playing in their place.
    stand_in: np.ndarray | None = None

    @cached_property
    def first_letter(self) -> np.ndarray:
        """The picture of just the first letter, up to the gap after it if there is one."""
        letter = self.picture[:, :LETTER_WIDTH].copy()
        ink = letter[:COMPARED_HEIGHT].max(axis=0) > 0.3
        start = int(ink.argmax())
        gaps = np.where(~ink[start + 4 :])[0]
        if len(gaps):
            letter[:, start + 4 + gaps[0] :] = 0
        return letter

    @property
    def name(self) -> str:
        return self.readings.most_common(1)[0][0] if self.readings else "?"

    @property
    def likely_tag(self) -> str:
        if self.tag is not None:
            return self.tag
        letters: Counter = Counter()
        for reading, times in self.readings.items():
            letters[reading[0].upper()] += times
        return letters.most_common(1)[0][0] if letters else "?"


class TeamScores:
    def __init__(self, read_text: Callable[[Image.Image], str]) -> None:
        self._read_text = read_text
        # Players in each team, FREE_FOR_ALL, or None to work it out.
        self.team_size: int | None = None
        self.reset()

    @property
    def could_have_colours(self) -> bool:
        return self.team_size is None or self.team_size in COLOURED_TEAM_SIZES

    def set_format(self, team_size: int | None) -> list[str]:
        """Changes the format. The races so far are kept, and the teams are worked out again."""
        self.team_size = team_size
        self.settled = self._asked = False
        for player in self.players:
            player.tag = None
        lines = [f"{INDENT}Format: {format_name(team_size)}."]
        if self._races:
            lines += self._settle(self._coloured, list(self._races[-1]))
            if self.settled:
                lines.append(self.score_line(len(self._races)))
        return lines

    def reset(self) -> None:
        self.players: list[Player] = []
        self.settled = False
        self._races: list[dict[int, int]] = []  # each player's points, by their position in `players`
        self._expected = 0  # what all the points should add up to
        self._own: int | None = None
        self._places: dict[int, int] = {}  # who finished where in the latest race
        self._asked = False
        self._coloured = False  # whether the latest race had team colours

    def add_race(self, pictures: list[list[ResultsRow]], own_place: int, race_number: int) -> list[str]:
        """Adds a race from a few pictures of its results. Returns the lines to show, if this is a team event."""
        lines = []
        names = [np.median([rows[row].name for rows in pictures], axis=0) for row in range(PLAYERS)]
        there = [row for row in range(PLAYERS) if _has_name([rows[row].name for rows in pictures])]
        found = self._match(names, there)
        if self.players and len(there) - len(found) > MOST_NEW_PLAYERS:
            self.reset()
            found = {}
            lines.append(f"{INDENT}These are new players, so team scores start again.")
        for row, index in found.items():
            player = self.players[index]
            if player.stand_in is not None and alike(player.picture, names[row]) + BACK_BONUS >= alike(player.stand_in, names[row]):
                player.stand_in = None
        self._seat_newcomers(names, [row for row in there if row not in found], found)
        points = {}
        for row in there:
            player = self.players[found[row]]
            points[found[row]] = placement_points(PLAYERS, row + 1)
            player.last_race = len(self._races) + 1
            colour = pictures[-1][row].colour
            if colour is not None:
                player.colours[colour] += 1
            if player.stand_in is None:
                self._read_name(player, names[row])
        self._places = {row + 1: index for row, index in sorted(found.items())}
        gone = self._disconnected(points)
        self._expected += sum(points.values()) + DISCONNECTED_POINTS * (PLAYERS - len(points))
        points.update(dict.fromkeys(gone, DISCONNECTED_POINTS))
        self._races.append(points)
        self._own = found.get(own_place - 1)

        self._coloured = sum(row.colour is not None for row in pictures[-1]) >= TEAM_ROWS_NEEDED
        lines += self._settle(self._coloured, list(points))
        if self.settled:
            if gone:
                names_gone = ", ".join(self.players[index].name for index in gone)
                lines.append(f"{INDENT}Disconnected: {names_gone} (+{DISCONNECTED_POINTS}{' each' if len(gone) > 1 else ''})")
            lines.append(self.score_line(race_number))
        return lines

    def _seat_newcomers(self, names: list[np.ndarray], waiting: list[int], found: dict[int, int]) -> None:
        """Puts everyone new in the room. Once all 12 players are known, they take over from someone who's missing: a CPU or
        a substitute, whose points go to the player they replaced, or the same player with another name. The Auto mode page
        also asks who they replaced when it isn't clear."""
        taken = set(found.values())
        free = [index for index in range(len(self.players)) if index not in taken]
        free.sort(key=lambda index: self.players[index].last_race)  # whoever has been away longest is replaced first
        while waiting and len(self.players) < PLAYERS:
            self.players.append(Player(names[waiting[0]]))
            found[waiting.pop(0)] = len(self.players) - 1

        def take(row: int, index: int) -> None:
            found[row] = index
            waiting.remove(row)
            free.remove(index)
            self.players[index].stand_in = names[row]

        if self.settled and len(free) > 1:
            # Substitutes have the same tag as the player they're in for.
            pairs = []
            for row in waiting:
                letter = Player(names[row]).first_letter
                for index in free:
                    tag = self.players[index].tag
                    if tag is not None:
                        team = [player for player in self.players if player.tag == tag]
                        pairs.append((float(np.mean([alike(letter, mate.first_letter) for mate in team])), row, index))
            for score, row, index in sorted(pairs, key=lambda pair: -pair[0]):
                if score >= SAME_LETTER and row in waiting and index in free:
                    take(row, index)
        unsure = list(free)
        for row in list(waiting):
            seat = free[0]
            player = self.players[seat]
            is_clear = sum(self.players[index].last_race == player.last_race for index in unsure) == 1
            take(row, seat)
            if is_clear and self._added_tag(player):
                self.players[seat] = Player(names[row], colours=player.colours)

    def _added_tag(self, player: Player) -> bool:
        """Whether the name now in this spot shows a tag that the one before it didn't have, before the teams are clear."""
        if self.settled or self.team_size == FREE_FOR_ALL or player.tag is not None:
            return False

        def has_tag(letter: np.ndarray) -> bool:
            return any(other is not player and alike(letter, other.first_letter) >= SAME_LETTER for other in self.players)

        return has_tag(Player(player.stand_in).first_letter) and not has_tag(player.first_letter)

    def _disconnected(self, finished: dict[int, int]) -> list[int]:
        """Who is missing from a race. Once someone has been replaced the room is full again, so they don't count."""
        if not self._races:
            return []
        absent = [index for index in self._races[-1] if index not in finished]
        absent.sort(key=lambda index: self.players[index].last_race, reverse=True)
        return absent[: PLAYERS - len(finished)]

    def correct(self, text: str) -> list[str]:
        """Changes a player's team, from text like "Warren = W" or "7th = W"."""
        typed, equals, tag = (part.strip() for part in text.partition("="))
        player = self._find_player(typed)
        if not equals or not tag or player is None:
            return [f"{INDENT}Type a name, or a place in the latest race, and a team, like: Warren = W or 7th = W"]
        player.tag = tag.upper()
        lines = [f"{INDENT}{typed if typed[0].isdigit() else player.name} is now in team {player.tag}."]
        if self._races:
            lines += self._settle(False, list(self._races[-1]))
        if self.settled:
            lines.append(self.score_line(len(self._races)))
        return lines

    def _find_player(self, typed: str) -> Player | None:
        place = re.fullmatch(r"(\d+)(st|nd|rd|th)?", typed.lower())
        if place:
            index = self._places.get(int(place.group(1)))
            return self.players[index] if index is not None else None
        names = {player.name.lower(): player for player in self.players}
        match = difflib.get_close_matches(typed.lower(), names, 1, 0.6)
        return names[match[0]] if match else None

    def totals(self) -> dict[str, int]:
        totals: Counter = Counter()
        for race in self._races:
            for index, points in race.items():
                totals[self.players[index].likely_tag] += points
        return dict(totals.most_common())

    def score_line(self, race_number: int) -> str:
        totals = self.totals()
        own = self.players[self._own].likely_tag if self._own is not None else None
        line = ", ".join(f"{tag} {points}{' (you)' if tag == own else ''}" for tag, points in totals.items())
        others = [points for tag, points in totals.items() if tag != own]
        if own in totals and others:
            lead = totals[own] - max(others)
            line += ". " + (f"You're {abs(lead)} {'ahead' if lead > 0 else 'behind'}." if lead else "You're level.")
        missing = race_number - len(self._races)
        if missing > 0:
            line += f" ({missing} race{'s' if missing > 1 else ''} missing)"
        total, usual = sum(totals.values()), POINTS_PER_RACE * len(self._races)
        if total != self._expected:
            line += f" (Check these: they add up to {total}, but should be {self._expected}.)"
        elif total != usual:
            line += f" (Adds up to {total} instead of {usual}, as several people missed the same race.)"
        return f"{INDENT}Teams: {line}"

    def _match(self, names: list[np.ndarray], there: list[int]) -> dict[int, int]:
        """Which known player each row is, best matches first so nobody is used twice."""
        def likeness(player: Player, name: np.ndarray) -> float:
            if player.stand_in is None:
                return alike(player.picture, name)
            return max(alike(player.picture, name) + BACK_BONUS, alike(player.stand_in, name))

        scores = sorted(
            ((likeness(player, names[row]), row, index) for row in there for index, player in enumerate(self.players)),
            reverse=True,
        )
        found: dict[int, int] = {}
        for score, row, index in scores:
            if score >= SAME_NAME and row not in found and index not in found.values():
                found[row] = index
        return found

    def _read_name(self, player: Player, picture: np.ndarray) -> None:
        if player.races_read >= RACES_TO_READ:
            return
        player.races_read += 1
        text = _clean(self._read_text(name_image(picture)))
        if not text:
            # Windows can't read a single letter, but can when it's repeated.
            end = int(np.where(picture.max(axis=0) > 0.5)[0].max(initial=20)) + 8
            text = _clean(self._read_text(name_image(np.hstack([picture[:, :end]] * 3))))
            text = text[: max(1, len(text) // 3)].strip()
        if text:
            player.readings[text] += 1

    def _settle(self, coloured: bool, playing: list[int]) -> list[str]:
        """Fixes the teams once they're clear. Returns what to tell the user about it."""
        if self.team_size == FREE_FOR_ALL:
            return []
        if self.settled:
            self._place_newcomers()
            return []
        players = [self.players[index] for index in playing]
        if coloured and self.could_have_colours:
            teams = _teams_by_colour(players)
        else:
            teams = _teams_by_tag(players, TEAM_SIZES if self.team_size is None else (self.team_size,))
        if teams is not None:
            for tag, members in teams.items():
                for player in members:
                    player.tag = tag
            self.settled = True
            return [f"{INDENT}Team {tag}: {self._describe(tag, members)}" for tag, members in teams.items()]

        likeness = _likeness(players, use_readings=True)
        paired = sum(max(np.delete(row, own), default=0) >= SAME_LETTER for own, row in enumerate(likeness))
        might_be_free_for_all = self.team_size is None and paired < TAGGED_NEEDED
        if might_be_free_for_all or len(self._races) < 2 or self._asked:
            return []  # a free for all, or a name that may read better next race
        self._asked = True
        listed = [f"{ordinal(place)}: {self.players[index].name}" for place, index in self._places.items()]
        return [
            f"{INDENT}The teams aren't clear. This is what it read in this race:",
            f"{INDENT}  {', '.join(listed)}",
            f"{INDENT}To set someone's team, type it here and press Enter, like: Warren = W or 7th = W",
        ]

    def _describe(self, tag: str, members: list[Player]) -> str:
        """The team's players, by place if their tag is a symbol, as their names won't read well either."""
        if not tag.startswith("#"):
            return ", ".join(player.name for player in members)
        places = [ordinal(place) for place, index in self._places.items() if self.players[index] in members]
        return f"{' and '.join([', '.join(places[:-1])] * (len(places) > 1) + places[-1:])} in this race"

    def _place_newcomers(self) -> None:
        """Puts anyone who joined since the teams were fixed in the team whose tag they have."""
        teams: dict[str, list[Player]] = {}
        for player in self.players:
            if player.tag is not None:
                teams.setdefault(player.tag, []).append(player)
        for player in self.players:
            if player.tag is None:
                scores = {
                    tag: float(np.mean([alike(player.first_letter, mate.first_letter) for mate in members]))
                    for tag, members in teams.items()
                }
                best = max(scores, key=lambda tag: scores[tag], default=None)
                if best is not None and scores[best] >= SAME_LETTER:
                    player.tag = best
                elif player.likely_tag in teams:
                    player.tag = player.likely_tag


def _teams_by_colour(players: list[Player]) -> dict[str, list[Player]] | None:
    """The game's own teams, named after their tags, or their colours if those can't be read."""
    by_colour: dict[str, list[Player]] = {}
    for player in players:
        if player.colours:
            by_colour.setdefault(player.colours.most_common(1)[0][0], []).append(player)
    if len(by_colour) < 2:
        return None
    return _name_teams(list(by_colour.values()), list(by_colour))


def _teams_by_tag(players: list[Player], sizes: tuple[int, ...]) -> dict[str, list[Player]] | None:
    """Even teams of players with the same first letter. None if there's no clear way to make them."""
    typed = [player.tag for player in players]
    for use_readings in (False, True):
        likeness = _likeness(players, use_readings)
        best: tuple[float, list[list[int]]] | None = None
        for size in sizes:
            groups = _group(likeness, size)
            lead = _lead(likeness, groups, size)
            if lead is not None and (best is None or lead > best[0]):
                best = lead, groups
        if best is not None:
            groups = [sorted(group) for group in sorted(best[1], key=min)]
            fallbacks = [
                next((typed[index] for index in group if typed[index]), f"#{number}")
                for number, group in enumerate(groups, 1)
            ]
            return _name_teams([[players[index] for index in group] for group in groups], fallbacks)
    return None


def _likeness(players: list[Player], use_readings: bool) -> np.ndarray:
    """How alike every two players' tags are, from 0 to 1. Teams set by the user count for everything."""
    likeness = np.eye(len(players))
    for first, one in enumerate(players):
        for second, other in enumerate(players[:first]):
            if one.tag is not None and other.tag is not None:
                score = float(one.tag == other.tag)
            elif one.tag is not None or other.tag is not None:
                score = 0.9 if one.likely_tag == other.likely_tag else 0.0  # moved from who they look like
            else:
                score = alike(one.first_letter, other.first_letter)
                if use_readings and one.likely_tag == other.likely_tag != "?":
                    score = max(score, 0.9)
            likeness[first, second] = likeness[second, first] = score
    return likeness


def _group(likeness: np.ndarray, size: int) -> list[list[int]]:
    """Puts players in teams of up to `size`, joining the most alike first."""
    groups = [[index] for index in range(len(likeness))]
    while len(groups) > PLAYERS // size:
        options = [
            (float(likeness[np.ix_(one, other)].mean()), first, second)
            for first, one in enumerate(groups)
            for second, other in enumerate(groups[:first])
            if len(one) + len(other) <= size
        ]
        if not options:
            break
        _, first, second = max(options)
        groups[second] += groups.pop(first)
    return groups


def _lead(likeness: np.ndarray, groups: list[list[int]], size: int) -> float | None:
    """How clear these teams are: the smallest gap between how alike a player is to their own team and to the next
    closest. None if they aren't right."""
    if len(groups) != PLAYERS // size or max(map(len, groups)) != size:
        return None
    leads = []
    unlike = 0
    for group in groups:
        others = [other for other in groups if other is not group]
        if len(group) == 1:
            continue  # their teammate has left
        own = [_mean_to(likeness, index, group) for index in group]
        if min(own) < SAME_LETTER:
            # When every other team is clear, whoever is left is together even if their tags don't match. They can't
            # look like they're from another team though.
            unlike += 1
            outside = [index for other in others for index in other]
            if unlike > 1 or len(groups) < 3 or len(group) != size or likeness[np.ix_(group, outside)].max() >= SAME_LETTER:
                return None
            continue
        leads += [score - max(_mean_to(likeness, index, other) for other in others) for index, score in zip(group, own)]
    return min(leads) if leads and min(leads) >= CLEAR_LEAD else None


def _mean_to(likeness: np.ndarray, index: int, group: list[int]) -> float:
    return float(np.mean([likeness[index, other] for other in group if other != index]))


def _name_teams(teams: list[list[Player]], fallbacks: list[str]) -> dict[str, list[Player]]:
    """Names each team after its tag, if most of its players' read the same and no other team has it."""
    named: dict[str, list[Player]] = {}
    for members, fallback in zip(teams, fallbacks):
        tag, times = Counter(player.likely_tag for player in members).most_common(1)[0]
        readable = tag != "?" and tag.isascii() and times * 2 > len(members)
        named[tag if readable and tag not in named else fallback] = members
    return named


def parse_format(text: str) -> int | None:
    """The team size from text like "2v2", "2" or "ffa", or None if it isn't a format."""
    text = text.strip().lower()
    if text == "ffa":
        return FREE_FOR_ALL
    match = re.fullmatch(r"(\d)(?:v\1)*", text)
    size = int(match.group(1)) if match else None
    return size if size in (FREE_FOR_ALL, *TEAM_SIZES) else None


def format_name(team_size: int | None) -> str:
    if team_size is None:
        return "worked out from the names"
    return "FFA" if team_size == FREE_FOR_ALL else f"{team_size}v{team_size}"


def ordinal(place: int) -> str:
    suffix = "th" if 10 <= place <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(place % 10, "th")
    return f"{place}{suffix}"


def alike(first: np.ndarray, second: np.ndarray) -> float:
    """How alike two pictures of names are, allowing for them being a couple of pixels apart."""
    first, second = first[:COMPARED_HEIGHT], second[:COMPARED_HEIGHT]
    second = second - second.mean()
    padded = np.pad(first, 2)
    height, width = first.shape
    best = 0.0
    for down in range(5):
        for across in range(5):
            moved = padded[down : down + height, across : across + width]
            moved = moved - moved.mean()
            size = float(np.linalg.norm(moved) * np.linalg.norm(second))
            if size:
                best = max(best, float((moved * second).sum()) / size)
    return best


def _has_name(pictures: list[np.ndarray]) -> bool:
    """Whether a row has a player. Without one, it's the race behind it, which keeps moving."""
    return pictures[0].sum() > 40 and all(alike(pictures[0], other) > SAME_NAME for other in pictures[1:])


def _clean(text: str) -> str:
    text = text.replace("\ufffd", "").strip(" _.-'\"|:;,")
    return text if any(letter.isalnum() for letter in text) else ""

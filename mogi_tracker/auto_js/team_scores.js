// Works out who's in which team from the tags in their names, and adds up each team's points.
//
// A name looks the same every race, so players are recognised by a picture of their name. Teammates' names start with the same tag, so
// teams are found by comparing pictures of the first letter. That works for symbols too, which can't be read. Reading is for
// showing names, and for tags that mix capitals and small letters.
import { DISCONNECTED_POINTS, MOST_TOTAL_CHANGE, POINTS, areSwapped, countedAlready, hasMissedInNewRoom, hasMissedRaces, workOutMissed } from "./missed_races.js";
import { NAME, TEAM_COLOURS } from "./recognise.js";

export const FREE_FOR_ALL = 1;
// The game has its own teams, with colours, for all sizes but 2v2.
const PLAYERS = 12, TEAM_SIZES = [2, 3, 4, 6], COLOURED_TEAM_SIZES = [3, 4, 6], TEAM_ROWS_NEEDED = 8;
// Lounge scores a race as if the room was full: finishers get the usual points, and whoever disconnected gets 1. Someone who was gone
// before this page first saw the room has theirs under UNSEEN in `races`.
const UNSEEN = null;
// How wide the first letter can be, in pixels, and how alike two pictures have to be (0 to 1) to be the same player or the same
// letter. Different names can score up to 0.76, so the best match always goes first. Teammates' letters are usually over 0.9, and
// different ones under 0.75.
export const LETTER_WIDTH = 20, SAME_NAME = 0.65, SAME_LETTER = 0.77;
// How much of a name's height is compared, as an overlay can cover the rest in 12th. More new players than MOST_NEW_PLAYERS in one
// race means it's another room. Names are read in a few races, as some readings are wrong.
const COMPARED_HEIGHT = 25, MOST_NEW_PLAYERS = 5, RACES_TO_READ = 4;
const STROKES = ["I", "L", "1"];
// Letters that read differently have to look this alike to be the same one, as the game's E and F score 0.77.
const MISREAD_LETTER = 0.85;
// How much more alike each player has to be to their own team than to any other.
const CLEAR_LEAD = 0.02;
// When a player is back while whoever took over from them is still in the room, their spot is theirs again.
const BACK_BONUS = 0.1;
const { width: WIDTH, height: HEIGHT } = NAME;

export const sum = (values) => values.reduce((total, value) => total + value, 0);
export const mean = (values) => sum(values) / values.length;
const add = (counts, key, times = 1) => counts.set(key, (counts.get(key) || 0) + times);
// [key, times], or undefined. The first one added wins a tie.
export const mostCommon = (counts) => [...counts].sort((a, b) => b[1] - a[1])[0];
// The same for first letters, where the reader can miss the small marks on a Japanese one, like こ for ご. So those count as one
// letter, with its marks if they were ever seen.
const withoutMarks = (letter) => (/[\u3040-\u30ff]/.test(letter) ? letter.normalize("NFD")[0] : letter);
function mostCommonLetter(counts) {
  const together = new Map();
  for (const [letter, times] of counts) add(together, withoutMarks(letter), times);
  const [plain, times] = mostCommon(together) || [];
  if (!plain) return undefined;
  const marked = new Map([...counts].filter(([letter]) => letter !== plain && withoutMarks(letter) === plain));
  return [mostCommon(marked)?.[0] ?? plain, times];
}

// What's known about one player: how their name looks and reads, their team and their colour.
export class Player {
  readings = new Map();
  colours = new Map();
  racesRead = 0;
  lastRace = 0;
  // Their total on the screen after their latest race, which isn't always what they have: the game takes points off some who leave.
  shown = 0;
  // Set once the teams are known, or by the user.
  tag = null;
  // The name of the CPU or substitute playing in their place.
  standIn = null;
  // In 24p, what's known about the name they came back with, as a Player, until the teams are clear (see `RoomScores.settle`).
  newName = null;

  constructor(picture) {
    this.picture = picture;
    this.firstLetter = firstLetter(picture);
  }
  get likelyTag() {
    if (this.tag !== null) return this.tag;
    const letters = new Map();
    for (const [reading, times] of this.readings) add(letters, [...reading][0].toUpperCase(), times);
    return mostCommonLetter(letters)?.[0] ?? "?";
  }
}

// `readText(picture, repeat)` gives the text in a name, with its first `repeat` columns three times over if it's set.
export class TeamScores {
  teamSize = null;  // players in each team, FREE_FOR_ALL, or null to work it out

  constructor(readText) {
    this.readText = readText;
    this.reset();
  }
  reset() {
    this.players = [];
    this.settled = this.coloured = false;
    this.races = [];  // each player's points, by their position in `players`
    this.racesSeen = 0;
    // Where races were missed, for `fillGaps`: everyone's totals in the race after them, which is race `at` in `races`.
    this.gaps = [];
    this.guessed = false;  // whether some points in the missed races aren't certain
    this.own = null;
    this.places = new Map();  // who finished where in the latest race
    // Newcomers who could have replaced any of `choices`. They were put in `seat`, for the races before `to` (null if they're
    // still there).
    this.swaps = [];
  }
  // Everything so far as plain data, for `restore` to carry on from after the page is reloaded.
  save() {
    const { teamSize, settled, coloured, own, racesSeen, gaps, guessed } = this;
    return {
      teamSize, settled, coloured, own, racesSeen, gaps, guessed,
      places: [...this.places],
      races: this.races.map((points) => [...points]),
      swaps: this.swaps.map(({ name, ...swap }) => ({ ...swap, name: packed(name) })),
      players: this.players.map(({ picture, standIn, readings, colours, racesRead, lastRace, shown, tag }) => (
        { picture: packed(picture), standIn: standIn && packed(standIn), readings: [...readings], colours: [...colours], racesRead, lastRace, shown, tag }
      )),
    };
  }
  restore({ players, races, places, swaps = [], ...rest }) {
    Object.assign(this, rest, { places: new Map(places), races: races.map((points) => new Map(points)) });
    this.swaps = swaps.map(({ name, ...swap }) => ({ ...swap, name: unpacked(name) }));
    this.players = players.map(({ picture, standIn, readings, colours, ...others }) => (
      Object.assign(new Player(unpacked(picture)), others, { standIn: standIn ? unpacked(standIn) : null, readings: new Map(readings), colours: new Map(colours) })
    ));
  }
  get raceCount() {
    return this.races.length;
  }
  // Who was in the latest race, or has points from it.
  get playing() {
    return this.races.length ? [...this.races.at(-1).keys()].filter((index) => index !== UNSEEN) : [];
  }
  get couldHaveColours() {
    return this.teamSize === null || COLOURED_TEAM_SIZES.includes(this.teamSize);
  }

  // The races so far are kept, and the teams are worked out again.
  setFormat(teamSize) {
    this.teamSize = teamSize;
    this.settled = false;
    for (const player of this.players) player.tag = null;
    if (this.races.length) this.settle(this.coloured, this.playing);
  }

  // Adds a race from a few pictures of its results, each as `readRows` gives it.
  async addRace(pictures, ownPlace) {
    const rows = Array.from({ length: PLAYERS }, (_, row) => row);
    const names = rows.map((row) => middle(pictures.map((picture) => picture[row].name)));
    const there = rows.filter((row) => hasName(pictures.map((picture) => picture[row].name)));
    let found = this.match(names, there);
    if (this.players.length && there.length - found.size > MOST_NEW_PLAYERS) {
      this.reset();
      found = new Map();
    }
    const before = this.totalsBefore(pictures, found);
    this.splitSameNames(found, before);
    for (const [row, index] of found) {
      const player = this.players[index];
      if (!player.standIn || alike(player.picture, names[row]) + BACK_BONUS < alike(player.standIn, names[row])) continue;
      player.standIn = null;
      this.closeSwaps(index);
    }
    this.seatNewcomers(names, there.filter((row) => !found.has(row)), found);
    const rowsSeen = there.map((row) => {
      const index = found.get(row);
      return { index, place: row + 1, total: before[row], shown: this.players[index].shown, last: this.races.at(-1)?.get(index) ?? 0 };
    });
    const sameRoom = hasMissedRaces(rowsSeen);
    if (sameRoom || hasMissedInNewRoom(rowsSeen)) {
      const unsure = sameRoom && this.splitAfterMissed(rowsSeen, found);
      const absent = [...this.players.keys()].filter((index) => !rowsSeen.some((row) => row.index === index));
      this.gaps.push({ at: this.races.length, own: found.get(ownPlace - 1) ?? null, rows: rowsSeen, absent, unsure });
    }
    const counted = countedAlready(rowsSeen);
    const points = new Map();
    for (const row of there) {
      const player = this.players[found.get(row)], { colour } = pictures.at(-1)[row];
      points.set(found.get(row), POINTS[row]);
      player.lastRace = this.races.length + 1;
      player.shown = (before[row] === null ? player.shown : before[row] - Math.min(counted, POINTS[row])) + POINTS[row];
      if (colour) add(player.colours, colour);
      if (!player.standIn) await this.readName(player, names[row]);
    }
    this.places = new Map([...found].sort((a, b) => a[0] - b[0]).map(([row, index]) => [row + 1, index]));
    const gone = this.disconnected(points);
    for (const index of gone) points.set(index, DISCONNECTED_POINTS);
    if (points.size < PLAYERS) points.set(UNSEEN, DISCONNECTED_POINTS * (PLAYERS - points.size));
    this.races.push(points);
    this.racesSeen++;
    this.placeUnseen();
    this.own = found.get(ownPlace - 1) ?? null;
    this.coloured = pictures.at(-1).filter((row) => row.colour).length >= TEAM_ROWS_NEEDED;
    this.settle(this.coloured, this.playing);
  }

  // Takes a race out again, because it was deleted.
  removeRace(at) {
    this.races.splice(at, 1);
    if (!this.races.length) return this.reset();
    for (const gap of this.gaps) if (gap.at > at) gap.at--;
    for (const player of this.players) if (player.lastRace > at) player.lastRace--;
    const moved = (race) => (race > at ? race - 1 : race);
    this.swaps = this.swaps.map((swap) => Object.assign(swap, { from: moved(swap.from), to: swap.to === null ? null : moved(swap.to) }))
      .filter(({ from, to }) => (to ?? this.races.length) > from);
  }

  // Adds the races this page missed, if it's clear what everyone got. `missed` has an { id, placement } for each, in order. Returns
  // where they went in `races`, as { at, ids }, last first. That's nowhere if it isn't clear.
  fillGaps(missed) {
    const fill = (number, left) => {
      if (number === this.gaps.length) return left.length ? null : [];
      for (let count = 1; count <= left.length; count++) {
        const found = workOutMissed(this.gaps[number], left.slice(0, count).map(({ placement }) => placement));
        const rest = found && fill(number + 1, left.slice(count));
        if (rest) return [...rest, { ...found, at: this.gaps[number].at, ids: left.slice(0, count).map(({ id }) => id) }];
      }
      return null;
    };
    const filled = missed.length ? fill(0, missed) ?? [] : [];
    for (const { at, ids, points, guessed } of filled) {
      // Only what they add up to is known, so each race gets an even share.
      const races = ids.map((_, n) => {
        const race = new Map();
        for (const [index, gain] of points) add(race, index, Math.floor((gain + n) / ids.length));
        return race;
      });
      this.races.splice(at, 0, ...races);
      for (const player of this.players) if (player.lastRace > at) player.lastRace += ids.length;
      for (const swap of this.swaps) {
        if (swap.from >= at) swap.from += ids.length;
        if (swap.to !== null && swap.to > at) swap.to += ids.length;
      }
      if (guessed) this.guessed = true;
    }
    if (filled.length) this.gaps = [];
    this.placeUnseen();
    return filled.map(({ at, ids }) => ({ at, ids }));
  }
  // Once all 12 players are known, the points of anyone who hadn't been seen are theirs.
  placeUnseen() {
    if (this.players.length < PLAYERS) return;
    for (const race of this.races) {
      if (!race.has(UNSEEN)) continue;
      const late = [...this.players.keys()].filter((index) => !race.has(index)), points = race.get(UNSEEN);
      race.delete(UNSEEN);
      late.forEach((index, n) => race.set(index, Math.floor((points + n) / late.length)));
    }
  }

  // Puts everyone new in the room. Once all 12 players are known, they take over from someone who's missing: a CPU or a
  // substitute, whose points go to the player they replaced, or the same player with another name.
  seatNewcomers(names, rows, found) {
    const taken = new Set(found.values()), waiting = [...rows];
    // Whoever has been away longest is replaced first.
    const free = [...this.players.keys()].filter((index) => !taken.has(index)).sort((a, b) => this.players[a].lastRace - this.players[b].lastRace);
    while (waiting.length && this.players.length < PLAYERS) {
      this.players.push(new Player(names[waiting[0]]));
      found.set(waiting.shift(), this.players.length - 1);
    }
    const take = (row, index) => {
      found.set(row, index);
      waiting.splice(waiting.indexOf(row), 1);
      free.splice(free.indexOf(index), 1);
      this.closeSwaps(index);
      this.players[index].standIn = names[row];
    };
    if (this.settled && free.length > 1) {
      // Substitutes have the same tag as the player they're in for.
      const pairs = waiting.flatMap((row) => {
        const letter = firstLetter(names[row]);
        return free.filter((index) => this.players[index].tag !== null).map((index) => {
          const team = this.players.filter((player) => player.tag === this.players[index].tag);
          return { row, index, score: mean(team.map((player) => alike(letter, player.firstLetter, LETTER_WIDTH))) };
        });
      });
      pairs.sort((a, b) => b.score - a.score);
      for (const { row, index, score } of pairs) if (score >= SAME_LETTER && waiting.includes(row) && free.includes(index)) take(row, index);
    }
    const unsure = [...free];
    for (const row of [...waiting]) {
      const seat = free[0], player = this.players[seat];
      const choices = unsure.filter((index) => this.players[index].lastRace === player.lastRace);
      take(row, seat);
      if (choices.length > 1) this.swaps.push({ seat, choices, from: this.races.length, to: null, name: names[row] });
      else if (this.addedTag(seat)) {
        this.players[seat] = Object.assign(new Player(names[row]), { colours: player.colours });
      }
    }
  }
  // Whether the name now in this spot shows a tag that the one before it didn't have, before the teams are clear.
  addedTag(seat) {
    const player = this.players[seat];
    if (this.settled || this.teamSize === FREE_FOR_ALL || player.tag !== null) return false;
    const hasTag = (letter) => this.players.some((other) => other !== player && alike(letter, other.firstLetter, LETTER_WIDTH) >= SAME_LETTER);
    return hasTag(firstLetter(player.standIn)) && !hasTag(player.firstLetter);
  }

  // Someone else is in this spot from the next race on, so an answer only changes the races before it.
  closeSwaps(index) {
    for (const swap of this.swaps) if (swap.to === null && swap.from < this.races.length && swap.choices.includes(index)) swap.to = this.races.length;
  }
  // The newcomers to ask about: when it changes a team's points, or anyone's in a free for all.
  openSwaps() {
    return this.settled ? this.swaps.filter(({ choices }) => new Set(choices.map((index) => this.players[index].tag)).size > 1) : this.swaps;
  }
  // The user says who the newcomer replaced.
  answerSwap(swap, seat) {
    const { seat: before, from, to } = swap;
    if (seat === before || !swap.choices.includes(seat)) return;
    const other = (index) => (index === before ? seat : index === seat ? before : index);
    const swapped = (points) => new Map([...points].map(([index, value]) => [other(index), value]));
    this.races = this.races.map((points, race) => (race >= from && (to === null || race < to) ? swapped(points) : points));
    if (to === null) {
      const one = this.players[before], two = this.players[seat];
      [one.standIn, two.standIn, one.lastRace, two.lastRace] = [two.standIn, one.standIn, two.lastRace, one.lastRace];
      this.places = new Map([...this.places].map(([place, index]) => [place, other(index)]));
    }
    for (const same of this.swaps) if (same.from === from) same.seat = other(same.seat);
  }

  // Who is missing from a race. Once someone has been replaced the room is full again, so they don't count.
  disconnected(finished) {
    return this.playing
      .filter((index) => !finished.has(index))
      .sort((a, b) => this.players[b].lastRace - this.players[a].lastRace)
      .slice(0, PLAYERS - finished.size);
  }

  // Puts the player in a team, and works out the rest again if they weren't clear.
  movePlayer(index, tag) {
    this.players[index].tag = tag;
    if (!this.settled && this.races.length) this.settle(false, this.playing);
  }
  renameTeam(from, to) {
    for (const player of this.players) if (player.tag === from) player.tag = to;
  }

  // Each team's { tag, points, own }, most points first. Null if the teams aren't known, or someone has none.
  teams() {
    if (!this.settled) return null;
    const totals = new Map();
    let unseen = 0;
    for (const race of this.races) {
      for (const [index, points] of race) {
        if (index === UNSEEN) {
          unseen += points;
          continue;
        }
        if (this.players[index].tag === null) return null;
        add(totals, this.players[index].tag, points);
      }
    }
    if (this.own === null) return null;
    if (unseen) {
      // Whoever this page never saw is in the team that's a player short. With two of them, the teams could be wrong: if they're
      // teammates, another pair was split up to make enough teams.
      const size = PLAYERS / totals.size, short = [...totals.keys()].filter((tag) => this.players.filter((player) => player.tag === tag).length < size);
      if (this.players.length < PLAYERS - 1 || short.length !== 1) return null;
      add(totals, short[0], unseen);
    }
    const own = this.players[this.own].tag;
    return [...totals].sort((a, b) => b[1] - a[1]).map(([tag, points]) => ({ tag, points, own: tag === own }));
  }

  // Each player's { index, points, own }, most points first and the player before anyone tied with them, for a free for all.
  playerScores() {
    const totals = new Map();
    for (const race of this.races) for (const [index, points] of race) if (index !== UNSEEN) add(totals, index, points);
    return this.ranked([...totals]);
  }
  ranked(totals) {
    return totals.sort((a, b) => b[1] - a[1] || (b[0] === this.own) - (a[0] === this.own)).map(([index, points]) => ({ index, points, own: index === this.own }));
  }

  // Which known player each row is, best matches first so nobody is used twice.
  match(names, there) {
    const scores = there.flatMap((row) => this.players.map((player, index) => [
      Math.max(alike(player.picture, names[row]) + (player.standIn ? BACK_BONUS : 0), player.standIn ? alike(player.standIn, names[row]) : 0), row, index,
    ]));
    scores.sort((a, b) => b[0] - a[0] || b[1] - a[1] || b[2] - a[2]);
    const found = new Map(), used = new Set();
    for (const [score, row, index] of scores) {
      if (score < SAME_NAME || found.has(row) || used.has(index)) continue;
      found.set(row, index);
      used.add(index);
    }
    return found;
  }

  // Players with the same name are told apart by their totals on the screen, which have to be close to what they were last time.
  // `before` has each row's total from before the race, or null.
  splitSameNames(found, before) {
    const left = new Set(this.players.keys());
    const name = (index) => this.players[index].standIn ?? this.players[index].picture;
    for (const first of left) {
      const same = [...left].filter((index) => index === first || alike(name(first), name(index)) >= SAME_NAME);
      for (const index of same) left.delete(index);
      const rows = [...found.keys()].filter((row) => same.includes(found.get(row)));
      if (same.length < 2 || !rows.length) continue;
      const change = (row, index) => Math.abs(before[row] - this.players[index].shown);
      if (rows.every((row) => before[row] !== null && change(row, found.get(row)) === 0)) continue;
      // Someone who left and came back starts from 0 again, so they're whoever is left once the others are found. The same
      // goes for a total that can't be read.
      const isLost = (row) => before[row] === null || (before[row] === 0 && same.every((index) => change(row, index) > MOST_TOTAL_CHANGE));
      const lost = rows.filter(isLost), known = rows.filter((row) => !isLost(row));
      if (lost.length > 1 || (lost.length && rows.length < same.length)) continue;
      // Everyone's total can be a point or two lower after someone disconnects, so what counts is who has more.
      known.sort((a, b) => before[a] - before[b]);
      const seats = same.length === known.length
        ? same.sort((a, b) => this.players[a].shown - this.players[b].shown)
        : known.map((row) => same.reduce((best, index) => (change(row, index) < change(row, best) ? index : best), found.get(row)));
      if (new Set(seats).size < known.length || known.some((row, i) => change(row, seats[i]) > MOST_TOTAL_CHANGE)) continue;
      known.forEach((row, i) => found.set(row, seats[i]));
      for (const row of lost) found.set(row, same.find((index) => !seats.includes(index)));
    }
  }
  // The same after a missed race, where their totals have gone up. Changes `rows` and `found`, and returns whether any are unsure.
  splitAfterMissed(rows, found) {
    const name = ({ index }) => this.players[index].standIn ?? this.players[index].picture;
    let unsure = false;
    rows.forEach((one, i) => rows.slice(0, i).forEach((other, j) => {
      if (alike(name(one), name(other)) < SAME_NAME) return;
      const swapped = areSwapped(rows, i, j);
      if (!swapped) unsure = true;
      if (swapped <= 0) return;
      [one.index, other.index, one.shown, other.shown] = [other.index, one.index, other.shown, one.shown];
      for (const { place, index } of [one, other]) found.set(place - 1, index);
    }));
    return unsure;
  }
  // Each row's total from before the race. The game adds the race's points soon after, so it takes the lowest one seen, and
  // takes the points off again if they were already on.
  totalsBefore(pictures, found) {
    const lowest = pictures[0].map((_, row) => {
      const seen = pictures.map((picture) => picture[row].before ?? null).filter((total) => total !== null);
      return seen.length ? Math.min(...seen) : null;
    });
    const added = lowest.map((total, row) => (total === null ? null : total - POINTS[row]));
    const isClose = (less) => less >= 0 && less <= MOST_TOTAL_CHANGE;  // the game takes points off, but never adds any
    const fits = (totals) => [...found].filter(([row, index]) => totals[row] !== null && isClose(this.players[index].shown - totals[row])).length;
    // After a missed race hardly any fit, so a few that happen to don't count.
    return fits(added) > fits(lowest) && fits(added) * 3 >= found.size * 2 ? added : lowest;
  }

  // Reads a player's name, in their first few races only. The reads are compared to find their tag.
  async readName(player, picture) {
    if (player.racesRead >= RACES_TO_READ) return;
    player.racesRead++;
    let text = clean(await this.readText(picture));
    if (!text) {
      // A single letter reads better when it's repeated.
      let end = 20;
      for (let i = 0; i < picture.length; i++) if (picture[i] > 0.5) end = Math.max(end, i % WIDTH);
      text = clean(await this.readText(picture, Math.min(WIDTH, end + 8)));
      text = text.slice(0, Math.max(1, Math.floor(text.length / 3))).trim();
    }
    if (text) add(player.readings, text);
  }

  // Fixes the teams once they're clear.
  settle(coloured, playing) {
    if (this.teamSize === FREE_FOR_ALL) return;
    if (this.settled) {
      this.placeNewcomers();
      return this.nameUnread();
    }
    const players = playing.map((index) => this.players[index]);
    // Scenery can look like team colours, but in most races only if they really are.
    const seen = sum(players.map((player) => sum([...player.colours.values()])));
    const byColour = coloured && this.couldHaveColours && seen * 2 > players.length * this.racesSeen;
    const teams = byColour ? teamsByColour(players, this.teamSize === null ? COLOURED_TEAM_SIZES : [this.teamSize]) : teamsByTag(players, this.teamSize === null ? TEAM_SIZES : [this.teamSize]);
    if (!teams) return;
    for (const [tag, members] of teams) for (const player of members) player.tag = tag;
    this.settled = true;
    this.placeNewcomers();  // anyone who left before the teams were clear
    this.nameUnread();
  }

  // Teams called "#3", or "Red" after their colour, get their tag once enough of their players' names read the same.
  nameUnread() {
    for (const tag of new Set(this.players.map((player) => player.tag))) {
      if (!/^#\d+$/.test(tag) && !TEAM_COLOURS.includes(tag)) continue;
      const letters = new Map();
      for (const player of this.players) {
        if (player.tag === tag) for (const [reading, times] of player.readings) add(letters, [...reading][0].toUpperCase(), times);
      }
      const taken = new Set(this.players.map((player) => player.tag));
      let [letter, times] = mostCommonLetter(letters) || ["", 0], total = sum([...letters.values()]);
      // If the reads don't agree, another team's tag is a wrong read: "1 VC" was read as "TVC" with a T team in the room.
      if (times * 2 <= total) {
        for (const read of [...letters.keys()]) if (taken.has(read)) letters.delete(read);
        [letter, times] = mostCommonLetter(letters) || ["", 0];
        total = sum([...letters.values()]);
      }
      // I, l and 1 look the same in the game's font, so together they can be one tag. An I on its own is often read as 1,
      // so 1 only counts as how many there are.
      const strokes = new Map([...letters].filter(([read]) => STROKES.includes(read))), strokeTimes = sum([...strokes.values()]);
      strokes.delete("1");
      if (times * 2 <= total && strokes.size) [letter, times] = [mostCommon(strokes)[0], strokeTimes];
      if (letter === "L" && !taken.has("I") && isReallyI(this.players.filter((player) => player.tag === tag))) letter = "I";
      if (/^[\p{L}\p{N}]$/u.test(letter) && !taken.has(letter) && times * 2 > total) this.renameTeam(tag, letter);
    }
  }

  // Puts anyone without a team in the one whose tag they have.
  placeNewcomers() {
    const teams = new Map();
    for (const player of this.players) if (player.tag !== null) teams.set(player.tag, [...(teams.get(player.tag) || []), player]);
    for (const player of this.players) {
      if (player.tag !== null) continue;
      const [best, score] = [...teams]
        .map(([tag, members]) => [tag, mean(members.map((mate) => alike(player.firstLetter, mate.firstLetter, LETTER_WIDTH)))])
        .sort((a, b) => b[1] - a[1])[0];
      if (score >= SAME_LETTER) player.tag = best;
      else if (teams.has(player.likelyTag)) player.tag = player.likelyTag;
    }
  }
}

// A picture as text, with a byte for each pixel.
export const packed = (picture) => btoa(String.fromCharCode(...Array.from(picture, (ink) => Math.round(ink * 255))));
export const unpacked = (text) => Float32Array.from(atob(text), (byte) => byte.charCodeAt(0) / 255);

// The picture of just the first letter, up to the gap after it if there is one.
export function firstLetter(picture) {
  const ink = Array.from({ length: LETTER_WIDTH }, (_, x) => {
    for (let y = 0; y < COMPARED_HEIGHT; y++) if (picture[y * WIDTH + x] > 0.3) return true;
    return false;
  });
  const start = Math.max(0, ink.indexOf(true)), gap = ink.indexOf(false, start + 4), end = gap < 0 ? LETTER_WIDTH : gap;
  const letter = new Float32Array(LETTER_WIDTH * HEIGHT);
  for (let y = 0; y < HEIGHT; y++) for (let x = 0; x < end; x++) letter[y * LETTER_WIDTH + x] = picture[y * WIDTH + x];
  return letter;
}

// The game's own teams, named after their tags, or their colours if those can't be read. Null if they aren't even, apart
// from players who left.
function teamsByColour(players, sizes) {
  const colours = new Map();
  for (const player of players) {
    const colour = mostCommon(player.colours)?.[0];
    if (colour) colours.set(colour, [...(colours.get(colour) || []), player]);
  }
  const largest = Math.max(...[...colours.values()].map((members) => members.length));
  if (!sizes.some((size) => colours.size * size === PLAYERS && largest <= size)) return null;
  return nameTeams([...colours.values()], [...colours.keys()]);
}

// Even teams of players with the same first letter. Null if there's no clear way to make them.
// `room` is how many players there are when nobody's missing.
export function teamsByTag(players, sizes, room = PLAYERS, compare = likenesses) {
  const typed = players.map((player) => player.tag);
  for (const useReadings of [false, true]) {
    const likeness = compare(players, useReadings);
    let best = null;
    for (const size of sizes) {
      const groups = group(likeness, size, room), lead = leadOf(likeness, groups, size, room);
      if (lead !== null && (!best || lead > best.lead)) best = { lead, groups };
    }
    if (!best) continue;
    const groups = best.groups.map((members) => members.sort((a, b) => a - b)).sort((a, b) => a[0] - b[0]);
    const fallbacks = groups.map((members, number) => members.map((index) => typed[index]).find(Boolean) || `#${number + 1}`);
    return nameTeams(groups.map((members) => members.map((index) => players[index])), fallbacks);
  }
  return null;
}

// How alike every two players' tags are, from 0 to 1. Teams set by the user count for everything.
export function likenesses(players, useReadings) {
  const likeness = players.map((_, row) => players.map((_, column) => (row === column ? 1 : 0)));
  players.forEach((one, first) => players.slice(0, first).forEach((other, second) => {
    let score;
    if (one.tag !== null && other.tag !== null) score = one.tag === other.tag ? 1 : 0;
    else if (one.tag !== null || other.tag !== null) score = one.likelyTag === other.likelyTag ? 0.9 : 0;
    else {
      score = alike(one.firstLetter, other.firstLetter, LETTER_WIDTH);
      if (useReadings && withoutMarks(one.likelyTag) === withoutMarks(other.likelyTag) && one.likelyTag !== "?") score = Math.max(score, 0.9);
    }
    likeness[first][second] = likeness[second][first] = score;
  }));
  return likeness;
}

// Puts players in teams of up to `size`, joining the most alike first.
function group(likeness, size, room) {
  const groups = likeness.map((_, index) => [index]);
  while (groups.length > Math.floor(room / size)) {
    let best = null;
    for (let first = 0; first < groups.length; first++) {
      for (let second = 0; second < first; second++) {
        if (groups[first].length + groups[second].length > size) continue;
        const score = mean(groups[first].flatMap((one) => groups[second].map((other) => likeness[one][other])));
        if (!best || score >= best.score) best = { score, first, second };
      }
    }
    if (!best) break;
    groups[best.second].push(...groups.splice(best.first, 1)[0]);
  }
  return groups;
}

// How clear these teams are: the smallest gap between how alike a player is to their own team and to the next closest.
// Null if they aren't right.
function leadOf(likeness, groups, size, room) {
  if (groups.length !== Math.floor(room / size) || Math.max(...groups.map((members) => members.length)) !== size) return null;
  const meanTo = (index, members) => mean(members.filter((other) => other !== index).map((other) => likeness[index][other]));
  const leads = [];
  let unlike = 0;
  for (const members of groups) {
    if (members.length === 1) continue;  // their teammate has left
    const others = groups.filter((other) => other !== members), own = members.map((index) => meanTo(index, members));
    if (Math.min(...own) < SAME_LETTER) {
      // When every other team is clear, whoever is left is together even if their tags don't match. They can't look like
      // they're from another team though.
      unlike++;
      const closest = Math.max(...others.flat().flatMap((other) => members.map((index) => likeness[index][other])));
      if (unlike > 1 || groups.length < 3 || members.length !== size || closest >= SAME_LETTER) return null;
      continue;
    }
    members.forEach((index, i) => leads.push(own[i] - Math.max(...others.map((other) => meanTo(index, other)))));
  }
  const lead = Math.min(...leads);
  return leads.length && lead >= CLEAR_LEAD ? lead : null;
}

// Whether a team that reads as L is really I: a small l reads as an L too, but only a capital L has a foot.
const isReallyI = (members) => members.some((player) => [...player.readings.keys()].some((text) => /^i/i.test(text)))
  && !members.some((player) => hasFoot(player.firstLetter));

// Whether a letter is much wider at the bottom than in the middle, like an L. Each row is measured up to its first gap, as the
// next letter can be in the picture too.
export function hasFoot(letter) {
  const widths = [];
  for (let y = 0; y < COMPARED_HEIGHT; y++) {
    const row = [...letter.subarray(y * LETTER_WIDTH, (y + 1) * LETTER_WIDTH)], start = row.findIndex((ink) => ink > 0.5);
    if (start < 0) continue;
    const end = row.findIndex((ink, x) => x > start && ink <= 0.5);
    widths.push((end < 0 ? LETTER_WIDTH : end) - start);
  }
  const third = Math.floor(widths.length / 3);
  return third > 0 && Math.max(...widths.slice(-third)) >= mean(widths.slice(third, -third)) * 1.8;
}

// Whether a letter's ink joins its top to its bottom, like in a Z. こ and ご have separate strokes.
export function isJoined(letter) {
  const inked = (at) => letter[at] > 0.5, size = LETTER_WIDTH * COMPARED_HEIGHT;
  let top = 0, bottom = size - 1;
  while (top < size && !inked(top)) top++;
  while (bottom > top && !inked(bottom)) bottom--;
  const lastRow = Math.floor(bottom / LETTER_WIDTH), seen = new Set([top]);
  for (const at of seen) {  // it also goes through the ones added on the way
    const x = at % LETTER_WIDTH, y = Math.floor(at / LETTER_WIDTH);
    if (inked(at) && y === lastRow) return true;
    for (const [toX, toY] of [[x - 1, y], [x + 1, y], [x, y - 1], [x, y + 1]]) {
      const to = toY * LETTER_WIDTH + toX;
      if (toX >= 0 && toX < LETTER_WIDTH && toY >= 0 && toY <= lastRow && inked(to)) seen.add(to);
    }
  }
  return false;
}

// Names each team after its tag, if most of its players' read the same and no other team has it.
function nameTeams(teams, fallbacks) {
  const named = new Map();
  teams.forEach((members, i) => {
    const tags = new Map();
    for (const player of members) add(tags, player.likelyTag);
    let [tag, times] = mostCommon(tags);
    if (tag === "L" && !named.has("I") && isReallyI(members)) tag = "I";
    const readable = tag !== "?" && /^[\x00-\x7f]+$/.test(tag) && times * 2 > members.length;
    named.set(readable && !named.has(tag) ? tag : fallbacks[i], members);
  });
  return named;
}

// Whether this could be a team event, when the teams aren't clear: for one of the sizes, the first letters make teams of everyone
// but one team, which could be misread. Names in a free for all can share letters too, but rarely that evenly.
export function looksLikeTeams(scores) {
  if (scores.teamSize !== null) return scores.teamSize !== FREE_FOR_ALL;
  if (scores.players.length > PLAYERS) return false;  // with 24 players, plenty share a letter anyway
  const players = [...scores.places.values()].map((index) => scores.players[index]);
  const likeness = likenesses(players, true), missing = PLAYERS - players.length;
  players.forEach((one, first) => players.forEach((other, second) => {
    const differ = one.likelyTag !== "?" && other.likelyTag !== "?" && withoutMarks(one.likelyTag) !== withoutMarks(other.likelyTag);
    if (differ && likeness[first][second] < MISREAD_LETTER) likeness[first][second] = 0;
  }));
  const isTeam = (members, size) => members.length >= Math.max(2, size - missing)
    && members.every((index) => mean(members.filter((other) => other !== index).map((other) => likeness[index][other])) >= SAME_LETTER);
  return TEAM_SIZES.some((size) => {
    const inTeams = group(likeness, size, PLAYERS).filter((members) => isTeam(members, size)).flat();
    return inTeams.length >= players.length - size;
  });
}

// How alike two pictures are, allowing for them being a couple of pixels apart.
export function alike(first, second, width = WIDTH) {
  const size = width * COMPARED_HEIGHT;
  let average = 0, squares = 0;
  for (let i = 0; i < size; i++) average += second[i] / size;
  for (let i = 0; i < size; i++) squares += (second[i] - average) ** 2;
  if (!squares) return 0;
  let best = 0;
  for (let down = -2; down <= 2; down++) {
    for (let across = -2; across <= 2; across++) {
      let total = 0, square = 0, product = 0;
      for (let y = Math.max(0, -down); y < Math.min(COMPARED_HEIGHT, COMPARED_HEIGHT - down); y++) {
        for (let x = Math.max(0, -across); x < Math.min(width, width - across); x++) {
          const value = first[(y + down) * width + x + across];
          total += value;
          square += value * value;
          product += value * (second[y * width + x] - average);
        }
      }
      const spread = square - (total * total) / size;
      if (spread > 1e-9) best = Math.max(best, product / Math.sqrt(spread * squares));
    }
  }
  return best;
}

// Whether a row has a player. Without one, it's the race behind it, which keeps moving.
function hasName(pictures) {
  return sum([...pictures[0]]) > 40 && pictures.slice(1).every((other) => alike(pictures[0], other) > SAME_NAME);
}

// The middle value of every pixel.
export function middle(pictures) {
  const half = pictures.length >> 1;
  return pictures[0].map((_, i) => {
    const values = pictures.map((picture) => picture[i]).sort((a, b) => a - b);
    return pictures.length % 2 ? values[half] : (values[half - 1] + values[half]) / 2;
  });
}

function clean(text) {
  const trimmed = text.replaceAll("\ufffd", "").replace(/^[ _.\-'"|:;,]+|[ _.\-'"|:;,]+$/g, "");
  return /[\p{L}\p{N}]/u.test(trimmed) ? trimmed : "";
}

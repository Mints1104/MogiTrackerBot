// Team scores for a 24p mogi, from everyone's totals on the map before each race and on the final screen (standings.js).
//
// Every race gives out 144 points, which shows what the game leaves out: it keeps nothing for someone who quits a race, and
// starts a player who comes back to the lobby from 0. A CPU takes over from anyone who leaves, and its points are theirs. A
// substitute can take over too. So each of the 24 players here is a seat: it keeps its team and its points whoever is in it.
import {
  LETTER_WIDTH, Player, SAME_LETTER, SAME_NAME, FREE_FOR_ALL, TeamScores, alike, firstLetter, likenesses, mean, mostCommon, sum, teamsByTag,
} from "./team_scores.js";

export const ROOM = 24;
const RACES = 12, TEAM_SIZES = [2, 3, 4, 6];
const POINTS = [15, 12, 10, 9, 9, 8, 8, 7, 7, 6, 6, 6, 5, 5, 5, 4, 4, 4, 3, 3, 3, 2, 2, 1], RACE_POINTS = sum(POINTS), MOST_POINTS = POINTS[0];
// The same name in the same spot as last time. Anyone else is looked for in the whole list.
const SAME_SPOT = 0.8;
const MOST_NEW_PLAYERS = 12, LONGEST_TAG = 4;
// How much less alike a name counts as when its total can't be that player's, unless they left and came back from 0. The list
// can change order when someone leaves, and one letter can look like another: C and E are 0.8 alike.
const WRONG_TOTAL = 0.2;
// Two names this close could each be the other: two teammates can both be called "T".
const MOST_ALIKE = 0.1;
// How alike a name in the race's results has to be when the total from before the race is the same too. Long names look less
// alike there, as the letters are another size: "RRRRRRRRRR" is only 0.6 like itself.
const LIKELY_NAME = 0.5;

export class RoomScores extends TeamScores {
  reset() {
    super.reset();
    this.counted = 0;  // races in everyone's totals so far
    // Points nobody can be sure about, when two players are missing some from the same race: `values[i]` went to the player `seats[i]`.
    this.doubts = [];
    this.guessed = false;  // whether some points had to be shared out without knowing the values
  }
  get raceCount() {
    return this.counted;
  }
  get couldHaveColours() {
    return false;
  }
  save() {
    const { counted, doubts, guessed } = this, saved = super.save();
    this.players.forEach(({ total, shown, spot, wasCpu, gained }, i) => Object.assign(saved.players[i], { total, shown, spot, wasCpu, gained }));
    return { ...saved, counted, doubts, guessed };
  }

  // Adds what `readMapStandings` or `readFinalStandings` gave. Returns "added", "same" if there's been no race since the last
  // one, "covered" if there are totals it couldn't read, or "unclear" if they don't add up. Only "added" changes anything.
  async addStandings(rows, final = false) {
    if (rows.some((row) => row.total === null)) return "covered";
    let seats = null, gains = null;
    // There's usually been one race. If that can't be right, some were missed.
    for (const races of this.players.length ? [1, RACES - this.counted] : []) {
      seats = this.findSeats(rows, final, races);
      gains = this.workOutGains(rows, seats);
      if (!gains || gains.races > races) gains = this.swapAlike(rows, seats, races) ?? gains;
      if (gains && gains.races <= races) break;
    }
    if (seats && seats.filter((seat) => seat.isNew).length > MOST_NEW_PLAYERS) {
      if (final) return "unclear";
      seats = null;
    }
    if (!seats) {
      // A new room, or the first time it's seen.
      this.reset();
      this.players = rows.map((row, spot) => Object.assign(new Player(row.name), { total: 0, shown: 0, spot, standIn: null, wasCpu: row.cpu }));
      seats = rows.map((_, index) => ({ index, isSame: true }));
      gains = this.workOutGains(rows, seats);
    }
    const changed = rows.some((row, i) => !seats[i].isSame || row.total !== this.players[seats[i].index].shown);
    if (!changed) {
      await this.readNames(rows, seats);
      return "same";
    }
    if (!gains) return "unclear";
    rows.forEach((row, i) => {
      const player = this.players[seats[i].index];
      player.total += gains.points[i];
      player.shown = row.total;
      if (!final) player.spot = i;
      const isOther = seats[i].isNew || (player.standIn && !seats[i].isBack);
      if (!row.cpu && ((seats[i].isNew && player.wasCpu) || (isOther && !this.settled))) {
        // Someone who was away when this page first saw the room, or who isn't in a team yet and came back with another
        // name, maybe to add their tag. A substitute has the tag too. So it's this name that shows the team.
        Object.assign(player, { picture: row.name, firstLetter: firstLetter(row.name), readings: new Map(), racesRead: 0, standIn: null, wasCpu: false });
        seats[i].isNew = false;
      } else if (seats[i].isNew) player.standIn = row.name;
      else if (seats[i].isBack) player.standIn = null;
    });
    for (const player of this.players) player.gained = null;
    this.counted += gains.races;
    if (gains.doubt) this.doubts.push(gains.doubt);
    if (gains.guessed) this.guessed = true;
    const own = rows.flatMap((row, i) => (row.own ? [seats[i].index] : []));
    if (own.length === 1) [this.own] = own;
    this.places = new Map(this.players.map((_, index) => index).sort((a, b) => this.players[b].total - this.players[a].total).map((index, i) => [i + 1, index]));
    await this.readNames(rows, seats);
    this.settle();
    return "added";
  }

  // Adds what `readRaceList` read in every picture of a race's results. They show what everyone got, even someone who's gone by
  // the next map, so they settle who got what. The next standings use them, if there's only been that race since the last ones.
  addRaceList(rows) {
    const reads = this.players.map(() => []);
    for (const { name, before, gain } of rows) {
      const could = this.players
        .map((player, index) => ({ index, score: player.shown === before ? alike(player.standIn || player.picture, name) : 0 }))
        .filter(({ score }) => score >= LIKELY_NAME);
      const best = Math.max(...could.map(({ score }) => score));
      for (const { index, score } of could) if (best - score <= MOST_ALIKE) reads[index].push(gain);
    }
    this.players.forEach((player, i) => {
      player.gained = new Set(reads[i]).size === 1 ? reads[i][0] : null;
    });
  }

  async readNames(rows, seats) {
    for (const [i, { index, isNew }] of seats.entries()) {
      const player = this.players[index];
      if (!isNew && !player.standIn) await this.readName(player, rows[i].name);
    }
  }

  // Whose seat each row is. `isSame` if it's who was there last time, `isBack` if it's the seat's first player again, and
  // `isNew` if it's someone else: a CPU or a substitute. `races` is the most there can have been since then.
  findSeats(rows, final, races) {
    const seats = rows.map(() => null), free = new Set(this.players.keys());
    const fits = (row, index) => {
      const gain = rows[row].total - this.players[index].shown;
      return gain >= 0 && gain <= MOST_POINTS * races;
    };
    const likeness = (row, index) => {
      const { picture, standIn } = this.players[index], first = alike(picture, rows[row].name), now = standIn ? alike(standIn, rows[row].name) : 0;
      return { row, index, score: Math.max(first, now), isSame: !standIn || now > first, isBack: Boolean(standIn) && now <= first };
    };
    const take = ({ row, index, score, ...seat }) => {
      seats[row] = { index, ...seat };
      free.delete(index);
    };
    if (!final) {
      for (const index of [...free]) {
        const found = likeness(this.players[index].spot, index);
        if (found.score >= SAME_SPOT && !seats[found.row] && fits(found.row, index)) take(found);
      }
    }
    const missing = () => rows.flatMap((_, row) => (seats[row] ? [] : [row]));
    const pairs = missing().flatMap((row) => [...free].map((index) => likeness(row, index))).filter((pair) => pair.score >= SAME_NAME);
    const rank = ({ row, index, score }) => score - (fits(row, index) ? 0 : WRONG_TOTAL);
    pairs.sort((a, b) => rank(b) - rank(a));
    for (const pair of pairs) if (!seats[pair.row] && free.has(pair.index)) take(pair);
    // Substitutes have the same tag as the player they're in for.
    if (this.settled) {
      const newcomers = missing().filter((row) => !rows[row].cpu).flatMap((row) => {
        const letter = firstLetter(rows[row].name);
        return [...free].map((index) => {
          const team = this.players.filter((player) => player.tag === this.players[index].tag);
          return { row, index, score: mean(team.map((player) => alike(letter, player.firstLetter, LETTER_WIDTH))), isNew: true };
        });
      });
      newcomers.sort((a, b) => b.score - a.score);
      for (const pair of newcomers) if (pair.score >= SAME_LETTER && !seats[pair.row] && free.has(pair.index)) take(pair);
    }
    for (const row of missing()) {
      const index = [...free].find((seat) => !final && this.players[seat].spot === row) ?? [...free][0];
      take({ row, index, isNew: true });
    }
    return seats;
  }

  // When the points don't add up, tries players with nearly the same name the other way round. Changes `seats` if that works.
  swapAlike(rows, seats, races) {
    const like = (row, { index, isNew }) => (isNew ? 0 : alike(this.players[index].picture, rows[row].name));
    for (let one = 0; one < rows.length; one++) {
      for (let other = one + 1; other < rows.length; other++) {
        const now = like(one, seats[one]) + like(other, seats[other]), swapped = like(one, seats[other]) + like(other, seats[one]);
        if (swapped < 2 * SAME_SPOT || now - swapped > MOST_ALIKE) continue;
        [seats[one], seats[other]] = [seats[other], seats[one]];
        const gains = this.workOutGains(rows, seats);
        if (gains && gains.races <= races) return gains;
        [seats[one], seats[other]] = [seats[other], seats[one]];
      }
    }
    return null;
  }

  // What each row has gained since the last standings, over how many races. Null if it can't be right, so a total was misread.
  workOutGains(rows, seats) {
    const points = rows.map((row, i) => row.total - this.players[seats[i].index].shown);
    // Every place gives at least 1 point.
    const unknown = rows.flatMap((_, i) => (seats[i].isSame && points[i] > 0 ? [] : [i]));
    const known = sum(points.filter((_, i) => !unknown.includes(i)));
    let races = 1;
    while (races * RACE_POINTS < known + unknown.length * races) races++;
    if (this.counted + races > RACES) return null;
    let rest = races * RACE_POINTS - known, guessed = false;
    if (points.some((gain, i) => !unknown.includes(i) && gain > MOST_POINTS * races)) return null;
    // Over several races, gaining less than one a race means missing some of them.
    if (races > 1) points.forEach((gain, i) => { if (!unknown.includes(i) && gain < races) { unknown.push(i); rest += gain; } });
    if (!unknown.length && rest) {
      // Someone lost a race's points while this page wasn't looking. It's most likely whoever gained the least.
      if (races === 1) return null;
      const least = points.indexOf(Math.min(...points));
      unknown.push(least);
      rest += points[least];
      guessed = true;
    }
    if (rest > unknown.length * MOST_POINTS * races) return null;
    if (races > 1) {
      unknown.forEach((i, n) => { points[i] = Math.floor((rest + n) / unknown.length); });
      return { points, races, doubt: null, guessed: guessed || unknown.length > 1 };
    }
    const left = [...POINTS];
    for (const [i, gain] of points.entries()) {
      if (unknown.includes(i)) continue;
      const at = left.indexOf(gain);
      if (at < 0) return null;
      left.splice(at, 1);
    }
    // A CPU that has just taken over starts from 0, or from the player's total if they left after the race. So it can show
    // what it got, unless both could be right.
    const unsure = unknown.filter((i) => {
      const at = left.indexOf(this.players[seats[i].index].gained);
      if (at >= 0) [points[i]] = left.splice(at, 1);
      return at < 0;
    }).filter((i) => {
      const { total } = rows[i], could = new Set([total, total - this.players[seats[i].index].shown].filter((gain) => left.includes(gain)));
      const at = seats[i].isNew && rows[i].cpu && could.size === 1 ? left.indexOf([...could][0]) : -1;
      if (at >= 0) [points[i]] = left.splice(at, 1);
      return at < 0;
    });
    unsure.forEach((i, n) => { points[i] = left[n]; });
    const doubt = new Set(left).size > 1 ? { seats: unsure.map((i) => seats[i].index), values: left, race: this.counted + 1 } : null;
    return { points, races, doubt, guessed: false };
  }

  playerScores() {
    return this.ranked(this.players.map((player, index) => [index, player.total]));
  }

  // The doubts that matter: ones between different teams, or all of them in a free for all.
  openDoubts() {
    if (this.teamSize === FREE_FOR_ALL) return this.doubts;
    return this.settled ? this.doubts.filter(({ seats }) => new Set(seats.map((index) => this.players[index].tag)).size > 1) : [];
  }
  // The player says who got what. Whoever had those points gets theirs.
  answerDoubt(doubt, at, value) {
    const { seats, values } = doubt, other = values.indexOf(value);
    if (other < 0 || values[at] === value) return;
    this.players[seats[at]].total += value - values[at];
    this.players[seats[other]].total += values[at] - value;
    [values[at], values[other]] = [value, values[at]];
  }

  setFormat(teamSize) {
    this.teamSize = teamSize;
    this.settled = false;
    for (const player of this.players) player.tag = null;
    this.settle();
  }
  movePlayer(index, tag) {
    this.players[index].tag = tag;
    if (!this.settled) this.settle();
  }
  teams() {
    if (!this.settled || !this.counted || this.own === null || this.players.some((player) => player.tag === null)) return null;
    if (sum(this.players.map((player) => player.total)) !== this.counted * RACE_POINTS) return null;
    const totals = new Map(), own = this.players[this.own].tag;
    for (const { tag, total } of this.players) totals.set(tag, (totals.get(tag) || 0) + total);
    return [...totals].sort((a, b) => b[1] - a[1]).map(([tag, points]) => ({ tag, points, own: tag === own }));
  }

  settle() {
    if (this.teamSize === FREE_FOR_ALL || this.players.length !== ROOM) return;
    if (this.settled) return this.nameUnread();
    const teams = teamsByTag(this.players, this.teamSize === null ? TEAM_SIZES : [this.teamSize], ROOM, tagLikenesses);
    if (!teams) return;
    const typed = new Set(this.players.map((player) => player.tag));
    for (const [tag, members] of teams) for (const player of members) player.tag = tag;
    this.settled = true;
    this.nameAlikeTeams(typed);
    this.nameUnread();
  }

  // With this many teams, some start with the same letter. Those get as much of their tag as it takes to tell them apart.
  nameAlikeTeams(typed) {
    const teams = new Map();
    for (const player of this.players) teams.set(player.tag, [...(teams.get(player.tag) || []), player]);
    const letters = new Map();
    for (const [tag, members] of teams) {
      const prefix = typed.has(tag) ? "" : sharedStart(members);
      if (prefix) letters.set(prefix[0], [...(letters.get(prefix[0]) || []), [tag, prefix]]);
    }
    for (const alikeTeams of letters.values()) {
      if (alikeTeams.length < 2) continue;
      for (const [tag, prefix] of alikeTeams) {
        const others = alikeTeams.filter(([other]) => other !== tag).map(([, other]) => other);
        let length = 1;
        while (length < prefix.length && others.some((other) => other.startsWith(prefix.slice(0, length)))) length++;
        const name = prefix.slice(0, length);
        if (length > 1 && !teams.has(name) && !this.players.some((player) => player.tag === name)) this.renameTeam(tag, name);
      }
    }
  }
}

const mainReading = (player) => (mostCommon(player.readings)?.[0] ?? "").toUpperCase();
function sharedLength(first, second) {
  let length = 0;
  while (length < LONGEST_TAG && first[length] && first[length] === second[length]) length++;
  return length;
}
function sharedStart(members) {
  const [first, ...others] = members.map(mainReading).map((text) => [...text]);
  return first.slice(0, Math.min(LONGEST_TAG, ...others.map((other) => sharedLength(first, other)))).join("");
}

// Like `likenesses`, but players who only share their first letter are less alike, since some teams' tags start the same.
function tagLikenesses(players, useReadings) {
  const likeness = likenesses(players, useReadings), texts = players.map((player) => [...mainReading(player)]);
  players.forEach((one, first) => players.slice(0, first).forEach((other, second) => {
    const score = likeness[first][second], length = sharedLength(texts[first], texts[second]);
    if (one.tag !== null || other.tag !== null || score < SAME_LETTER) return;
    likeness[first][second] = likeness[second][first] = length > 2 ? 1 : length > 1 ? 0.95 : Math.max(SAME_LETTER, score * 0.9);
  }));
  return likeness;
}

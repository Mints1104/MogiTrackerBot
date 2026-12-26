// Team scores for a 24p mogi, from everyone's totals on the map before each race and on the final screen (standings.js). Until
// those show, the latest race's points come from its own results, which scroll past (`addRaceList`).
//
// Every race gives out 144 points, which shows what the game leaves out: it keeps nothing for someone who quits a race, and
// starts a player who comes back to the lobby from 0. A CPU takes over from anyone who leaves, and its points are theirs. A
// substitute can take over too. So each of the 24 players here is a seat: it keeps its team and its points whoever is in it.
import {
  LETTER_WIDTH, Player, SAME_LETTER, SAME_NAME, FREE_FOR_ALL, TeamScores, alike, firstLetter, likenesses, mean, mostCommon, packed, sum, teamsByTag, unpacked,
} from "./team_scores.js";

export const ROOM = 24;
const RACES = 12, TEAM_SIZES = [2, 3, 4, 6];
export const POINTS = [15, 12, 10, 9, 9, 8, 8, 7, 7, 6, 6, 6, 5, 5, 5, 4, 4, 4, 3, 3, 3, 2, 2, 1];
const RACE_POINTS = sum(POINTS), MOST_POINTS = POINTS[0];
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
// The scores wait for the next standings if there are more players than this whose points aren't clear.
const MOST_MISSING = 5;

export class RoomScores extends TeamScores {
  reset() {
    super.reset();
    this.counted = 0;  // races in everyone's totals so far
    this.early = null;  // what each player got in the race after those, once its results have been read
    // Points nobody can be sure about, when two players are missing some from the same race: `values[i]` went to the player `seats[i]`.
    this.doubts = [];
    this.guessed = false;  // whether some points had to be shared out without knowing the values
    // What each player got, for taking a race out again: { races, points }. Races this page missed are together in one.
    this.history = [];
    this.skipNext = false;  // whether the next standings only have a new race that was deleted
  }
  get raceCount() {
    return this.counted + (this.early ? 1 : 0);
  }
  pointsOf(index) {
    return this.players[index].total + (this.early ? this.early[index] : 0);
  }
  get couldHaveColours() {
    return false;
  }
  save() {
    const { counted, early, doubts, guessed, history, skipNext } = this, saved = super.save();
    this.players.forEach(({ total, shown, spot, wasCpu, gained }, i) => Object.assign(saved.players[i], { total, shown, spot, wasCpu, gained }));
    this.players.forEach(({ newName }, i) => {
      saved.players[i].newName = newName && { picture: packed(newName.picture), readings: [...newName.readings], racesRead: newName.racesRead };
    });
    return { ...saved, counted, early, doubts, guessed, history, skipNext };
  }
  restore(saved) {
    super.restore(saved);
    for (const player of this.players) {
      const { picture, readings, racesRead } = player.newName ?? {};
      player.newName = picture ? Object.assign(new Player(unpacked(picture)), { readings: new Map(readings), racesRead }) : null;
    }
    // Scores kept before there was a history.
    if (!saved.history && this.counted) this.history = [{ races: this.counted, points: this.players.map(({ total }) => total) }];
  }

  // Counts the race whose results were read, without waiting for the standings.
  countEarly() {
    this.players.forEach((player, i) => { player.total += this.early[i]; player.shown += this.early[i]; });
    this.history.push({ races: 1, points: this.early });
    this.counted++;
    this.early = null;
  }

  // Takes race `number` out again, because it was deleted. The game may still have it in everyone's totals.
  removeRace(number) {
    if (number > this.raceCount) {
      this.skipNext = true;
      return;
    }
    if (number > this.counted) {
      this.players.forEach((player, i) => { player.shown += this.early[i]; });
      this.early = null;
      this.skipNext = true;  // in case someone left, so their total isn't what's expected
      for (const player of this.players) player.gained = null;
    } else {
      let last = 0;
      const at = this.history.findIndex(({ races }) => (last += races) >= number), { races, points } = this.history[at];
      const taken = races === 1 ? points : shareOf(points, races);
      this.players.forEach((player, i) => { player.total -= taken[i]; });
      if (races === 1) this.history.splice(at, 1);
      else {
        this.history[at] = { races: races - 1, points: points.map((gain, i) => gain - taken[i]) };
        this.guessed = true;
      }
      this.counted--;
      this.doubts = this.doubts.filter(({ race }) => race !== number);
      for (const doubt of this.doubts) if (doubt.race > number) doubt.race--;
    }
    this.findPlaces();
  }

  // Adds what `readMapStandings` or `readFinalStandings` gave. Returns "added", "same" if there's been no race since the last
  // one, "covered" if there are totals it couldn't read, or "unclear" if they don't add up. Only "added" changes anything.
  async addStandings(rows, final = false) {
    if (rows.some((row) => row.total === null)) return "covered";
    const allZero = !final && rows.every((row) => row.total === 0), hasGained = () => this.players.some((player) => player.gained != null);
    // When a race doesn't count, everyone makes a new room, where the game starts again from 0. The mogi carries on.
    const restarted = allZero && (this.early !== null || hasGained() || this.players.some((player) => player.shown > 0));
    if (restarted) {
      if (this.early) {
        this.countEarly();
        for (const player of this.players) player.gained = null;
      }
      for (const player of this.players) player.shown = 0;
    }
    // Without results from the last room, there's no race to add.
    const noRace = (allZero && !hasGained()) || this.skipNext;
    const nothing = { points: rows.map(() => 0), races: 0, doubt: null, guessed: false };
    let seats = null, gains = null;
    if (noRace && this.players.length) {
      seats = this.findSeats(rows, final, 1);
      gains = nothing;
      // Nobody has any points yet, so anyone new is just another player.
      if (allZero && !this.counted && seats.some((seat) => seat.isNew)) seats = null;
    }
    // There's usually been one race. If that can't be right, some were missed.
    for (const races of this.players.length && !noRace ? [1, RACES - this.counted] : []) {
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
      gains = allZero ? nothing : this.workOutGains(rows, seats);
    }
    const isOwn = rows.flatMap((row, i) => (row.own ? [seats[i].index] : []));
    if (isOwn.length === 1 && (gains || this.own === null)) [this.own] = isOwn;
    const changed = restarted || rows.some((row, i) => !seats[i].isSame || row.total !== this.players[seats[i].index].shown);
    if (!changed) {
      this.early = null;
      this.skipNext = false;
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
      if (!row.cpu && seats[i].isNew && player.wasCpu) {
        // Someone who was away when this page first saw the room.
        Object.assign(player, { picture: row.name, firstLetter: firstLetter(row.name), readings: new Map(), racesRead: 0, standIn: null, wasCpu: false });
        seats[i].isNew = false;
      } else if (seats[i].isNew) [player.standIn, player.newName] = [row.name, null];
      else if (seats[i].isBack) player.standIn = null;
      // Someone who isn't in a team yet can come back with another name, maybe to add their tag. A substitute has the tag too.
      // It could also be a CPU that wasn't recognised, so `settle` only uses this name if it shows the teams.
      if (!player.standIn || row.cpu || this.settled) player.newName = null;
      else player.newName ??= new Player(row.name);
    });
    for (const player of this.players) player.gained = null;
    this.early = null;
    this.skipNext = false;
    this.counted += gains.races;
    if (gains.races) {
      const points = this.players.map(() => 0);
      seats.forEach(({ index }, i) => { points[index] = gains.points[i]; });
      this.history.push({ races: gains.races, points });
    }
    if (gains.doubt) this.doubts.push(gains.doubt);
    if (gains.guessed) this.guessed = true;
    this.findPlaces();
    await this.readNames(rows, seats);
    this.settle();
    return "added";
  }

  // Adds what `readRaceList` read in every picture of a race's results. They show what everyone got, even someone who's gone by
  // the next map. So the scores have this race straight away, if it's clear what everyone got. The next standings replace
  // that, and use this for anyone whose points they don't show.
  addRaceList(rows) {
    this.settle();  // after race 1, only the map before it has been seen
    const likely = (points) => rows.map(({ name, before }) => this.players.flatMap((player, index) => {
      const score = player.shown + (points ? points[index] : 0) === before ? alike(player.standIn || player.picture, name) : 0;
      return score >= LIKELY_NAME ? [{ index, score }] : [];
    }));
    const known = (found) => found.filter((could) => could.length).length;
    let found = likely(null);
    if (known(found)) this.skipNext = false;  // everyone's totals are already as expected, so the next ones have this race
    if (this.early) {
      // Either these are the same results again, or the standings in between couldn't be read.
      const after = likely(this.early);
      if (known(after) > known(found)) {
        this.countEarly();
        found = after;
        this.correctShown(rows, found);
      }
    }
    this.early = null;
    const reads = this.players.map(() => []);
    found.forEach((could, row) => {
      const best = Math.max(...could.map(({ score }) => score));
      for (const { index, score } of could) if (best - score <= MOST_ALIKE) reads[index].push({ gain: rows[row].gain, score });
    });
    // Someone else can have the same total and a name that's a bit like it, so only the names most like theirs count.
    const gains = reads.map((read) => {
      const best = Math.max(...read.map(({ score }) => score));
      return [...new Set(read.filter(({ score }) => best - score <= MOST_ALIKE).map(({ gain }) => gain))];
    });
    this.players.forEach((player, i) => { player.gained = gains[i].length === 1 ? gains[i][0] : null; });
    if (this.counted < RACES) this.early = this.earlyPoints(gains);
    this.findPlaces();
  }

  // Someone who left in a race whose standings couldn't be read has less than expected now, or 0. `found` is who each row could be.
  correctShown(rows, found) {
    const seen = new Set(found.flatMap((could) => could.map(({ index }) => index)));
    rows.forEach(({ name, before }, row) => {
      if (found[row].length) return;
      const [best] = this.players.map((player, index) => ({ index, score: seen.has(index) ? 0 : alike(player.standIn || player.picture, name) }))
        .sort((a, b) => b.score - a.score);
      if (best.score < SAME_NAME || before > this.players[best.index].shown) return;
      this.players[best.index].shown = before;
      found[row] = [best];
    });
  }

  // What each player got, from what was read for them, or null if it isn't clear. A few can be missing: every race gives out the
  // same points, and it doesn't matter which teammate got which.
  earlyPoints(gains) {
    const left = [...POINTS], points = gains.map((read) => (read.length === 1 ? read[0] : null));
    for (const gain of points) {
      if (gain === null) continue;
      const at = left.indexOf(gain);
      if (at < 0) return null;
      left.splice(at, 1);
    }
    const missing = points.flatMap((gain, i) => (gain === null ? [i] : []));
    if (missing.length > MOST_MISSING) return null;
    const inTeams = this.settled && this.teamSize !== FREE_FOR_ALL, answers = new Map();
    const tryAll = (n, values, given) => {
      if (n === missing.length) {
        const totals = new Map();
        given.forEach((gain, i) => {
          const who = inTeams ? this.players[missing[i]].tag : missing[i];
          totals.set(who, (totals.get(who) || 0) + gain);
        });
        answers.set(JSON.stringify([...totals]), given);
        return;
      }
      const could = gains[missing[n]];
      for (const gain of new Set(values)) {
        if (could.length && !could.includes(gain)) continue;
        const at = values.indexOf(gain);
        tryAll(n + 1, values.filter((_, i) => i !== at), [...given, gain]);
      }
    };
    tryAll(0, left, []);
    if (answers.size !== 1) return null;
    [...answers.values()][0].forEach((gain, i) => { points[missing[i]] = gain; });
    return points;
  }

  // Puts the players in order of points.
  findPlaces() {
    this.places = new Map(this.players.map((_, index) => index).sort((a, b) => this.pointsOf(b) - this.pointsOf(a)).map((index, i) => [i + 1, index]));
  }

  // Reads the names of players who are in their own seat, to work out their tags.
  async readNames(rows, seats) {
    for (const [i, { index, isNew }] of seats.entries()) {
      const player = this.players[index];
      if (player.newName) await this.readName(player.newName, rows[i].name);
      else if (!isNew && !player.standIn) await this.readName(player, rows[i].name);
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
    return this.ranked(this.players.map((_, index) => [index, this.pointsOf(index)]));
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
    let last = 0;
    const { points } = this.history.find(({ races }) => (last += races) >= doubt.race);
    points[seats[at]] += value - values[at];
    points[seats[other]] += values[at] - value;
    [values[at], values[other]] = [value, values[at]];
  }

  setFormat(teamSize) {
    this.teamSize = teamSize;
    this.settled = false;
    for (const player of this.players) player.tag = null;
    this.settle();
  }
  // The player picked someone's team.
  movePlayer(index, tag) {
    this.players[index].tag = tag;
    if (!this.settled) this.settle();
  }
  teams() {
    if (!this.settled || !this.raceCount || this.own === null || this.players.some((player) => player.tag === null)) return null;
    if (sum(this.players.map((_, index) => this.pointsOf(index))) !== this.raceCount * RACE_POINTS) return null;
    const totals = new Map(), own = this.players[this.own].tag;
    this.players.forEach(({ tag }, index) => totals.set(tag, (totals.get(tag) || 0) + this.pointsOf(index)));
    return [...totals].sort((a, b) => b[1] - a[1]).map(([tag, points]) => ({ tag, points, own: tag === own }));
  }

  settle() {
    if (this.teamSize === FREE_FOR_ALL || this.players.length !== ROOM) return;
    if (this.settled) return this.nameUnread();
    const findTeams = () => teamsByTag(this.players, this.teamSize === null ? TEAM_SIZES : [this.teamSize], ROOM, tagLikenesses);
    const before = this.players.flatMap((player) => (player.newName ? [[player, { ...player }]] : []));
    for (const [player] of before) {
      const { picture, firstLetter, readings, racesRead } = player.newName;
      Object.assign(player, { picture, firstLetter, readings, racesRead, standIn: null });
    }
    let teams = findTeams();
    if (!teams && before.length) {
      for (const [player, old] of before) Object.assign(player, old);
      teams = findTeams();
    }
    if (!teams) return;
    for (const player of this.players) player.newName = null;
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

// One race's worth of what everyone got over a few, as whole points that add up to a race.
function shareOf(points, races) {
  const shares = points.map((gain) => Math.floor(gain / races)), left = RACE_POINTS - sum(shares);
  points.map((gain, i) => [gain % races, i]).sort((a, b) => b[0] - a[0]).slice(0, left).forEach(([, i]) => { shares[i]++; });
  return shares;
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

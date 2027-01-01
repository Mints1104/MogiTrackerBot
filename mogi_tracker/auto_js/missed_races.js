// Works out 12p races this page didn't see, like when auto mode is started after race 1. The results of the next race it sees have
// everyone's total from before that race, so what they've gained since is what they got in the missed ones.
//
// The game keeps nothing for someone who quits a race, and starts them from 0 if they come back. It also scores a race for fewer
// players once someone has left, so a player's gain can be lower than what Lounge gives. Then the order of the gains shows who came where.
export const POINTS = [15, 12, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1], DISCONNECTED_POINTS = 1;
// The most a total on the screen can be off by and still be the same player's.
export const MOST_TOTAL_CHANGE = 3;
const RACE_POINTS = 82, MOST_POINTS = POINTS[0];
// How many players have to have gained points for it to be a missed race, and not just a few totals that were read wrong. And how many
// gains have to be what they got in this race for it to be this one's points.
const FEWEST_GAINED = 6, SAME_AS_THIS_RACE = 8;

const sum = (values) => values.reduce((total, value) => total + value, 0);
// The game counts this race's points up one by one, so some can already be in the totals: `counted` for each player, or all they got.
const gainOf = ({ total, shown, place }, counted) => total - Math.min(counted, POINTS[place - 1]) - shown;

// How many of this race's points are already in the totals, when nothing was missed. `rows` has a { index, place, total, shown } for each
// player in the results, where `total` is from before the race, or null if it couldn't be read, and `shown` is what it should be.
export function countedAlready(rows) {
  for (let counted = 1; counted <= MOST_POINTS; counted++) {
    if (rows.filter((row) => row.total !== null && gainOf(row, counted) === 0).length >= SAME_AS_THIS_RACE) return counted;
  }
  return 0;
}
// Whether races were missed before these results.
export const hasMissedRaces = (rows) => !countedAlready(rows) && rows.filter((row) => row.total !== null && gainOf(row, 0) > 0).length >= FEWEST_GAINED;
// The same when the room was remade too, where everyone started from 0 again. `rows` has to be from a race that `hasMissedRaces` is
// false for, with what each player got in the race before as `last`.
export function hasMissedInNewRoom(rows) {
  const asExpected = rows.filter(({ total, shown }) => total !== null && total <= shown && total >= shown - MOST_TOTAL_CHANGE).length;
  if (countedAlready(rows) || asExpected >= FEWEST_GAINED) return false;
  // After a missed race, it isn't known if that race's points were on already. If they were, `shown` has them twice.
  for (let counted = 1; counted <= MOST_POINTS; counted++) {
    if (rows.filter(({ total, shown, last }) => total !== null && total === shown - Math.min(counted, last)).length >= SAME_AS_THIS_RACE) return false;
  }
  return hasMissedRaces(fromZero(rows));
}
const fromZero = (rows) => rows.map((row) => ({ ...row, shown: 0 }));

// How well these two players fit their rows: both have to have gained points, and everyone's gains should make up a race.
function howLikely(rows, one, other) {
  const gains = rows.map((row) => (row.total === null ? 0 : gainOf(row, 0)));
  return Number(gains[one] > 0 && gains[other] > 0) + Number(pointsLeft(gains.map((gain) => (gain > 0 ? gain : null))) !== null);
}
// Two players with the same name can't be told apart by their usual totals after a missed race. Returns 1 if the players in rows `one`
// and `other` are the other way round, -1 if they're right, or 0 if it isn't clear.
export function areSwapped(rows, one, other) {
  const swapped = [...rows];
  swapped[one] = { ...rows[one], shown: rows[other].shown };
  swapped[other] = { ...rows[other], shown: rows[one].shown };
  return rows[one].shown === rows[other].shown ? -1 : Math.sign(howLikely(swapped, one, other) - howLikely(rows, one, other));
}

// What everyone got in the missed races, whether or not the room was remade before them. A certain answer goes before a guess.
export function workOutMissed(gap, places) {
  const found = [gap, { ...gap, rows: fromZero(gap.rows) }].map((one) => workOut(one, places));
  return found.find((answer) => answer && !answer.guessed) ?? found.find(Boolean) ?? null;
}
// That's { points, guessed }, where `points` has an [index, points] for all 12. The index is null
// for anyone who hasn't been seen yet. `places` is where the user came in each race, which has to match. Null if it isn't clear.
function workOut({ rows, absent, own, unsure }, places) {
  const seats = [...rows.map(({ index }) => index), ...absent];
  while (seats.length < POINTS.length) seats.push(null);
  const ownPoints = sum(places.map((place) => POINTS[place - 1])), ownSeat = seats.indexOf(own);
  const gainsAt = (counted) => seats.map((_, i) => {
    const gain = rows[i] && rows[i].total !== null ? gainOf(rows[i], counted) : 0;
    return gain > 0 ? gain : null;
  });
  const isOneRace = places.length === 1, ways = isOneRace ? [everyone, missingPoints, byOrder] : [everyone, sharedOut];
  for (const way of ways) {
    for (let counted = 0; counted <= MOST_POINTS; counted++) {
      if (rows.some(({ total, place }) => total !== null && total < Math.min(counted, POINTS[place - 1]))) break;
      const gains = gainsAt(counted), ownLeft = ownSeat >= 0 && gains[ownSeat] === null;
      if (ownLeft) gains[ownSeat] = ownPoints;  // the user disconnected, but told the bot where they came
      const found = way(gains, { races: places.length, ownPoints, ownSeat, ownLeft, counted });
      if (found) return { points: seats.map((index, i) => [index, found.points[i]]), guessed: found.guessed || unsure };
    }
  }
  return null;
}

// Nobody is missing any points.
function everyone(gains, { races, ownPoints, ownSeat }) {
  if (gains.includes(null) || sum(gains) !== races * RACE_POINTS || (ownSeat >= 0 && gains[ownSeat] !== ownPoints)) return null;
  return races > 1 || pointsLeft(gains) ? { points: gains, guessed: false } : null;
}

// Whoever is missing theirs got what nobody else did.
function missingPoints(gains, { ownPoints, ownSeat }) {
  const left = pointsLeft(gains);
  if (!left?.length || (ownSeat >= 0 && gains[ownSeat] !== ownPoints)) return null;
  // The last places are for whoever disconnected.
  const allQuit = left[0] === left.length, rest = [...left];
  return { points: gains.map((gain) => gain ?? (allQuit ? DISCONNECTED_POINTS : rest.shift())), guessed: left.length > 1 && !allQuit };
}

// The game gave fewer points because someone disconnected, so this goes by who got more.
function byOrder(gains, { ownPoints, ownSeat, ownLeft, counted }) {
  const finished = gains.filter((gain, i) => gain !== null && !(ownLeft && i === ownSeat)).sort((a, b) => b - a), quit = gains.filter((gain) => gain === null).length;
  if (counted || new Set(finished).size < finished.length || (!quit && !ownLeft)) return null;
  if (finished.some((gain, i) => gain > POINTS[i] || POINTS[i] - gain > MOST_TOTAL_CHANGE)) return null;
  const points = gains.map((gain, i) => (gain === null ? DISCONNECTED_POINTS : ownLeft && i === ownSeat ? ownPoints : POINTS[finished.indexOf(gain)]));
  return ownSeat >= 0 && points[ownSeat] !== ownPoints ? null : { points, guessed: quit > 1 };
}

// Over several races it isn't clear which ones someone missed, so the points nobody got are shared out between whoever is missing some.
function sharedOut(gains, { races, ownPoints, ownSeat, counted }) {
  if (counted || (ownSeat >= 0 && Math.abs(gains[ownSeat] - ownPoints) > MOST_TOTAL_CHANGE * races)) return null;
  const points = [...gains];
  if (ownSeat >= 0) points[ownSeat] = ownPoints;
  let missing = points.flatMap((gain, i) => (gain === null ? [i] : []));
  const rest = races * RACE_POINTS - sum(points.map((gain) => gain ?? 0));
  // Someone left and came back in between. It's most likely whoever gained the least.
  if (!missing.length) missing = [points.reduce((least, gain, i) => (i !== ownSeat && (least < 0 || gain < points[least]) ? i : least), -1)];
  if (rest < missing.length || rest > missing.length * MOST_POINTS * races) return null;
  missing.forEach((i, n) => { points[i] = (points[i] ?? 0) + Math.floor((rest + n) / missing.length); });
  return { points, guessed: true };
}

// The points nobody has in one race, most first, or null if these can't be from one race.
function pointsLeft(gains) {
  const left = [...POINTS];
  for (const gain of gains) {
    if (gain === null) continue;
    const at = left.indexOf(gain);
    if (at < 0) return null;
    left.splice(at, 1);
  }
  return left;
}

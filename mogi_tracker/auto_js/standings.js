// Reads all 24 players' names and totals in a 24p mogi: from the map before each race, and from the screen after the last
// one. Also what each player got in a race, while the game scrolls through its results. A picture is 1280x720 RGBA, as canvas
// gives it.
import { FIRST_ROW_Y, NAME, readRows as readResultRows } from "./recognise.js";
import { POINTS } from "./room_scores.js";

const WIDTH = 1280, ROWS = 12;
// Where the first row of each column is. `scale` is how big the letters are next to the race results', which is the size
// `NAME` pictures have. Totals and stickers are given from the start of the names.
const MAP = { top: 82, height: 50.67, names: [92.2, 427.6], scale: 0.852, totals: [205, 260], digits: 13, stickers: [-21, -8] };
const FINAL = { top: 160, height: 42.67, names: [123.7, 471], scale: 0.757, totals: [180, 227], digits: 11, stickers: [-14, -7] };
// Between names and totals on the final screen, where the player's own row is plain yellow.
const PLAIN = [135, 165];
// A digit is at least this tall, and its shape has to be this close to one of DIGITS and this much closer than to the next.
const SHORTEST_DIGIT = 11, CLOSE_DIGIT = 0.2, CLEAR_DIGIT = 0.03;
// The race's results, which scroll from 24th up to 1st. Each row has a name, "+8" in yellow, and the total from before the race.
const RACE = { height: 51.4, names: 850, gains: [1120, 1156], totals: [1160, 1216], digits: [15, 23], within: 2 };
const TOTALS_NEEDED = 8;
// How much the colours next to a character's icon vary. It's plain without a sticker, which only CPUs don't have.
const PLAIN_STICKER = 6;

const sorted = (values) => Float32Array.from(values).sort();
const darkest = (data, x, y) => {
  const i = (y * WIDTH + x) * 4;
  return Math.min(data[i], data[i + 1], data[i + 2]);
};

const green = (data, x, y) => data[(y * WIDTH + x) * 4 + 1];
const darkness = (data, x, y) => {
  const i = (y * WIDTH + x) * 4;
  return 255 - (data[i] + data[i + 1] + data[i + 2]) / 3;
};

// Each digit's average shape: 10 across and 14 down, each from 0 to f. Then how wide it is for its height.
export const DIGIT = { width: 10, height: 14 };
const DIGITS = {
  0: [0.80, "0038bb8410", "03aeffeb40", "18effffe92", "3cffddefd5", "5efc65bee7", "8ee9217ee9", "9fe7106dfa", "9fe6005dfb", "8fe8117efa", "6efb55bee8", "3cfeddefd5", "18effffea2", "03aeffeb40", "0137aa8300"],
  1: [0.52, "00126acca6", "0027ceffd8", "037cefffd8", "37ceffffc8", "8cefffffc7", "7acddeffc7", "13458cffc7", "00127cffc6", "00027cffc6", "00027cfeb5", "00028dfeb5", "00028dfeb5", "00028dfeb5", "000159bb83"],
  2: [0.72, "026acca720", "28dffffe92", "6effedefe7", "affb55aefa", "8cc4006efb", "1451018efa", "000016dfd5", "00038dfe81", "015befd820", "17dfec6100", "5dffd84332", "afffecccb9", "cffffffffb", "abbbbbbbb9"],
  3: [0.70, "036abcb840", "4aeffffeb4", "5dfeddefe8", "2ab744affa", "0331129fe9", "00158adfd5", "001aeffe81", "0019defea3", "000357dfe8", "132002affb", "6ca547dffb", "cffddeffe7", "7defffed82", "148aba8510"],
  4: [0.78, "000016ab50", "00004bfe60", "00029efe70", "0016dffe70", "004beefe70", "018edbee70", "05cea7de70", "2aec56de70", "6dea36de71", "bfecabefc7", "cffffffffa", "7ddddeffe8", "244448ee82", "000005bc50"],
  5: [0.72, "18cccccc71", "2bffffff81", "3cfdbaaa60", "4dfb432210", "5dfd998510", "6effffed71", "5dfeddffd5", "179645aef9", "0111005dfb", "1100005dfb", "574225bfe8", "aedbbdffc3", "9eefffec50", "269bba7300"],
  6: [0.70, "00148bca50", "016cfffe81", "05dfeccb40", "2bfe954310", "6efd998510", "9fffeeed71", "bfffddefd4", "cffc649ef9", "cfe7104dfb", "bfe6004dfa", "8eea449ee7", "4cfeccefc3", "16ceffec50", "0148aa8300"],
  7: [0.70, "8cccccccb5", "affffffffa", "9ccccdfffb", "344449efe7", "000029efa2", "00005dfd60", "00019efb30", "0004cfe710", "0017efc300", "003bfe9100", "005dfd6100", "018efc3000", "02bff92000", "029bb61000"],
  8: [0.73, "0159aa7300", "18deffeb40", "5dfebcefa2", "8fe935cfd3", "9fe712bfe4", "6efb68dfb2", "2affeefe71", "4cffeefe81", "affb78dfd5", "dfd612aff9", "dfe724bff9", "affdabefe6", "4beffffe92", "038abba620"],
  9: [0.71, "0159bb9410", "16cfffec50", "4cfecdefa2", "8ee955bfe5", "afd5017ee8", "afd5128ef9", "7eea68cff8", "4ceeddefe7", "16bccdefd5", "025889deb3", "02557aed71", "05bbcdda30", "18dddca410", "159a973000"],
};
const SHAPES = Object.entries(DIGITS).map(([digit, [ratio, ...rows]]) => (
  { digit, ratio, shape: Float32Array.from(rows.join(""), (ink) => parseInt(ink, 16) / 15) }
));

// The digits in an area, from left to right: each one's shape at the size of DIGIT, and how wide it is for its height.
export function findDigits(data, left, right, top, bottom, brightness = darkest) {
  const width = right - left, height = bottom - top, ink = new Float32Array(width * height);
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) ink[y * width + x] = brightness(data, left + x, top + y);
  const order = sorted(ink), plain = order[order.length >> 1], white = order[Math.floor(order.length * 0.98)];
  if (white - plain < 20) return [];
  for (let i = 0; i < ink.length; i++) ink[i] = Math.min(1, Math.max(0, (ink[i] - plain) / (white - plain)));
  const filled = (x, y) => ink[y * width + x] > 0.4, digits = [];
  let start = -1;
  for (let x = 0; x <= width; x++) {
    let any = false;
    for (let y = 0; x < width && y < height; y++) if (filled(x, y)) any = true;
    if (any && start < 0) start = x;
    if (any || start < 0) continue;
    let first = height, last = -1;
    for (let y = 0; y < height; y++) for (let across = start; across < x; across++) if (filled(across, y)) { first = Math.min(first, y); last = y; }
    const wide = x - start, tall = last - first + 1;
    if (tall >= SHORTEST_DIGIT) digits.push({ ratio: wide / tall, shape: resize(ink, width, height, start, first, wide / DIGIT.width, tall / DIGIT.height, DIGIT) });
    start = -1;
  }
  return digits;
}

// Part of a picture at another size, each value taken from between the four nearest.
function resize(from, width, height, left, top, across, down, size) {
  const to = new Float32Array(size.width * size.height);
  const at = (x, y) => from[Math.min(height - 1, Math.max(0, y)) * width + Math.min(width - 1, Math.max(0, x))];
  for (let row = 0; row < size.height; row++) {
    for (let column = 0; column < size.width; column++) {
      const x = left + (column + 0.5) * across - 0.5, y = top + (row + 0.5) * down - 0.5;
      const x0 = Math.floor(x), y0 = Math.floor(y), dx = x - x0, dy = y - y0;
      to[row * size.width + column] = (at(x0, y0) * (1 - dx) + at(x0 + 1, y0) * dx) * (1 - dy) + (at(x0, y0 + 1) * (1 - dx) + at(x0 + 1, y0 + 1) * dx) * dy;
    }
  }
  return to;
}

// Reads a number by comparing each digit with known ones. Null if any of them isn't clear.
function readTotal(data, left, right, top, bottom, brightness) {
  const digits = findDigits(data, left, right, top, bottom, brightness);
  if (!digits.length || digits.length > 3) return null;
  let text = "";
  for (const { shape, ratio } of digits) {
    const [best, next] = SHAPES
      .map((known) => [known.shape.reduce((sum, ink, i) => sum + Math.abs(ink - shape[i]), 0) / shape.length + 0.3 * Math.abs(known.ratio - ratio), known.digit])
      .sort((a, b) => a[0] - b[0]);
    if (best[0] > CLOSE_DIGIT || next[0] - best[0] < CLEAR_DIGIT) return null;
    text += best[1];
  }
  return Number(text);
}

// The letters from 0 to 1, whether they're white, grey, or on yellow.
function readName(data, left, middle, scale) {
  const x0 = Math.floor(left), y0 = middle - 16, width = Math.ceil(NAME.width * scale) + 2, height = 33;
  const ink = new Float32Array(width * height);
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) ink[y * width + x] = darkest(data, x0 + x, y0 + y);
  const order = sorted(ink), plain = order[order.length >> 1], bright = order[Math.floor(order.length * 0.995)];
  if (bright - plain < 20) return { name: new Float32Array(NAME.width * NAME.height), bright };
  const name = resize(ink, width, height, left - x0, 16.5 - (NAME.height / 2) * scale, scale, scale, NAME);
  for (let i = 0; i < name.length; i++) name[i] = Math.min(1, Math.max(0, ((name[i] - plain) / (bright - plain) - 0.25) / 0.6));
  return { name, bright };
}

export function stickerVariation(data, left, right, middle) {
  const greens = [];
  for (let y = middle; y < middle + 12; y++) for (let x = left; x < right; x++) greens.push(data[(y * WIDTH + x) * 4 + 1]);
  const mean = greens.reduce((sum, value) => sum + value, 0) / greens.length;
  return Math.sqrt(greens.reduce((sum, value) => sum + (value - mean) ** 2, 0) / greens.length);
}

// All 24 rows of a list with this `layout`. `isOwn` says whether a row is the player's.
function readRows(data, layout, isOwn) {
  return layout.names.flatMap((left, column) => Array.from({ length: ROWS }, (_, row) => {
    const middle = Math.round(layout.top + layout.height * row), start = Math.round(left);
    const { name, bright } = readName(data, left, middle, layout.scale);
    return {
      name,
      total: readTotal(data, start + layout.totals[0], start + layout.totals[1], middle - layout.digits, middle + layout.digits + 1),
      own: isOwn(bright, column * ROWS + row),
      cpu: stickerVariation(data, start + layout.stickers[0], start + layout.stickers[1], middle) < PLAIN_STICKER,
    };
  }));
}

// The list on the map, down the first column and then the second: each player's { name, total, own, cpu }. A total is null if
// it can't be read. Null if there's no list. Call it only when the map is up.
export function readMapStandings(data) {
  const rows = readRows(data, MAP, (bright) => bright > 200);
  return rows.filter((row) => row.total !== null).length >= 16 ? rows : null;
}

// The final standings after the last race, in the same way. Null if this isn't them.
export function readFinalStandings(data) {
  const yellow = [];
  FINAL.names.forEach((left, column) => {
    for (let row = 0; row < ROWS; row++) {
      const y = Math.round(FINAL.top + FINAL.height * row);
      let count = 0;
      for (let x = Math.round(left) + PLAIN[0]; x < left + PLAIN[1]; x++) {
        const i = (y * WIDTH + x) * 4;
        if (data[i] > 215 && data[i + 1] > 140 && data[i + 2] < 90) count++;
      }
      if (count > (PLAIN[1] - PLAIN[0]) * 0.7) yellow.push(column * ROWS + row);
    }
  });
  if (yellow.length !== 1) return null;
  const rows = readRows(data, FINAL, (_, index) => index === yellow[0]);
  return rows.filter((row) => row.total !== null).length >= 16 ? rows : null;
}

// The first 12 rows of a race's results, each with that player's total from before the race, or null if it can't be read. With
// team colours the numbers are dark, besides the player's own.
export function readResults(data) {
  return readResultRows(data).map((result, row) => {
    const middle = Math.round(FIRST_ROW_Y + RACE.height * row), area = [...RACE.totals, middle - 13, middle + 14];
    return { ...result, before: readTotal(data, ...area) ?? (result.colour ? readTotal(data, ...area, darkness) : null) };
  });
}
// Whether these are really results. Something yellow in a race can look like the player's row, but has no totals to read:
// in 12 recorded mogis, real results had at least 9 that could be read and everything else had none.
export const hasTotals = (rows) => rows.filter(({ before }) => before !== null).length >= TOTALS_NEEDED;

// The rows of a race's results that are in this picture, wherever they've scrolled to: each one's { name, before, gain, place, middle }. Empty
// if there aren't any. Rows that can't be read are left out.
//
// "+8" is small and can be hard to read, but the rows are in the order everyone finished. So the ones that can be read show which
// places these are, and that gives the rest.
export function readRaceList(data) {
  const middles = [];
  let start = -1;
  for (let y = 0; y <= 720; y++) {
    let white = 0;
    for (let x = RACE.totals[0]; y < 720 && x < RACE.totals[1]; x++) if (darkest(data, x, y) > 200) white++;
    if (white > 1) {
      if (start < 0) start = y;
      continue;
    }
    if (start >= 0 && y - start >= RACE.digits[0] && y - start <= RACE.digits[1]) middles.push((start + y - 1) / 2);
    start = -1;
  }
  // Rows are evenly spaced, unlike other white things.
  const inLine = (one) => middles.filter((other) => {
    const rows = (other - one) / RACE.height;
    return Math.abs(rows - Math.round(rows)) * RACE.height <= RACE.within;
  });
  const rows = middles.map(inLine).reduce((most, line) => (line.length > most.length ? line : most), []);
  if (rows.length < 2) return [];
  const read = rows.map((y) => ({ middle: Math.round(y), row: Math.round((y - rows[0]) / RACE.height) })).filter(({ middle }) => middle >= 16 && middle < 704)
    .map(({ middle, row }) => ({ middle, row, gain: readTotal(data, ...RACE.gains, middle - 13, middle + 14, green) }));
  const gains = gainsInOrder(read), tops = topsThatFit(read);
  return read.flatMap(({ middle }, i) => {
    const before = gains[i] === null ? null : readTotal(data, ...RACE.totals, middle - 13, middle + 14);
    const place = tops.length === 1 ? tops[0] + read[i].row + 1 : null;
    return before === null ? [] : [{ name: readName(data, RACE.names, middle, 1).name, before, gain: gains[i], place, middle }];
  });
}

// What each row got, from the ones that could be read. `row` is how far down the list each is. All null if they don't fit
// the points any places give, like once they're being added to the totals.
export function gainsInOrder(read) {
  const tops = topsThatFit(read);
  return read.map(({ row }) => {
    const could = new Set(tops.map((top) => POINTS[top + row]));
    return could.size === 1 ? [...could][0] : null;
  });
}
// How many players could be above the first of these rows, going by what they got.
function topsThatFit(read) {
  const known = read.filter(({ gain }) => gain !== null).length, fits = [];
  for (let top = 0; top + Math.max(...read.map(({ row }) => row)) < POINTS.length; top++) {
    const right = read.filter(({ row, gain }) => gain === POINTS[top + row]).length;
    if (right >= 2 && right >= (known - right) * 4) fits.push({ top, right });
  }
  const most = Math.max(...fits.map(({ right }) => right));
  return fits.filter(({ right }) => right === most).map(({ top }) => top);
}

// The fewest pictures of the results that show everyone who doesn't fit on the last one, which has 1st to 12th. `shots` are
// { places, picture }, and it gives [{ places: [first, last], picture }], from the top of the results down.
const FIRST_LEFT_OUT = 13, MOST_LIST_PICTURES = 3;
export function chooseListPictures(shots) {
  const left = new Set(POINTS.map((_, i) => i + 1).slice(FIRST_LEFT_OUT - 1)), chosen = [];
  while (left.size && chosen.length < MOST_LIST_PICTURES) {
    const shows = ({ places }) => places.filter((place) => left.has(place)).length;
    const best = shots.reduce((most, shot) => (!most || shows(shot) > shows(most) ? shot : most), null);
    if (!best || !shows(best)) break;
    for (const place of best.places) left.delete(place);
    chosen.push({ places: [Math.min(...best.places), Math.max(...best.places)], picture: best.picture });
  }
  return chosen.sort((a, b) => a.places[0] - b.places[0]);
}

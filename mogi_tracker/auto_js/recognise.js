// Finds the player's place, the map's names and everyone's row in pictures of the game. A picture is 1280x720 RGBA, as canvas gives it.
const WIDTH = 1280;
// The results list: where its first row is, and the gap between rows. ROW_TOLERANCE is how far, in rows, the yellow bar may be from
// a row's exact spot. Anything further is the list still moving, or something else that's yellow.
export const FIRST_ROW_Y = 52;
const ROW_HEIGHT = 51.4, ROW_TOLERANCE = 0.12;
// The columns with the names, the plain part of each row, and the totals.
const NAMES = [850, 1006], PLAIN = [1050, 1084], TOTALS = [1172, 1214];
// In team events every row has its team's colour, so yellow can be a whole team. The player's row is the only one with its name
// and total in white. These are the hues in degrees. Red goes past 360 and starts again at 0.
const TEAM_HUES = { Red: [350, 374], Yellow: [30, 52], Green: [150, 175], Blue: [208, 232] };
export const TEAM_COLOURS = Object.keys(TEAM_HUES);
// The fewest rows that count as a team event's results, as players who left have none, and the fewest with a white total around the
// player's yellow one. At most 3 have looked like that during a race, and results had 10 or more.
const TEAM_ROWS_NEEDED = 8, SCORES_NEEDED = 5;
// In 24p, a player who's 13th or lower gets an extra row under the first 12, with their real place on it.
export const EXTRA_ROW = 13;
export const EXTRA_ROW_NUMBER = { left: 735, top: 650, width: 65, height: 38 };
// Where the map's label can be. It's higher for Rainbow Road, whose icon is very tall.
export const LABEL = { tops: [236, 212], height: 28, left: 840, right: 1172 };

// Halves go to the nearest even number.
function round(value) {
  const whole = Math.floor(value);
  return value - whole === 0.5 ? whole + (whole % 2) : Math.round(value);
}
function median(values) {
  const sorted = Float64Array.from(values).sort(), half = sorted.length >> 1;
  return sorted.length % 2 ? sorted[half] : (sorted[half - 1] + sorted[half]) / 2;
}
// Calls use(red, green, blue) for every pixel in the area, whose bottom and right edges aren't included.
function each(data, top, bottom, [left, right], use) {
  for (let y = top; y < bottom; y++) {
    for (let i = (y * WIDTH + left) * 4, end = (y * WIDTH + right) * 4; i < end; i += 4) use(data[i], data[i + 1], data[i + 2]);
  }
}

// 1 to 12, or EXTRA_ROW for 13th or lower.
export function findPlace(data, teamColours = true) {
  return (teamColours ? findTeamPlace(data) : null) || findYellowPlace(data);
}

// The player's place in a team mogi, where rows have their team's colour. Only the player's own row has white letters.
function findTeamPlace(data) {
  const own = [], colours = [];
  let named = 0;
  for (let place = 1; place <= 12; place++) {
    const middle = round(FIRST_ROW_Y + ROW_HEIGHT * (place - 1)), top = middle - 10, bottom = middle + 11;
    const colour = teamColour(data, top, bottom);
    if (!colour) continue;
    colours.push(colour);
    if (hasDarkLetters(data, top, bottom)) named++;
    if (whiteShare(data, top, bottom, TOTALS) > 0.04 && whiteShare(data, top, bottom, NAMES) > 0.015) own.push(place);
  }
  // A plain wall can look like rows of one colour, with the mini-map as the white text. It has no second team, and no other names.
  if (own.length !== 1 || colours.length < TEAM_ROWS_NEEDED || new Set(colours).size < 2 || named < TEAM_ROWS_NEEDED - 2) return null;
  return own[0];
}

// Whether a row has a name in dark letters, like everyone's but the player's.
function hasDarkLetters(data, top, bottom) {
  const brightness = [];
  each(data, top, bottom, NAMES, (r, g, b) => brightness.push((r + g + b) / 3));
  const limit = median(brightness) * 0.8;
  const dark = brightness.filter((value) => value < limit).length / brightness.length;
  return dark > 0.01 && dark < 0.6;
}

// The name of a row's team colour, or null if it isn't one plain, strong colour.
function teamColour(data, top, bottom) {
  const parts = [[], [], []];
  each(data, top, bottom, PLAIN, (r, g, b) => { parts[0].push(r); parts[1].push(g); parts[2].push(b); });
  for (const part of parts) {
    const mean = part.reduce((sum, value) => sum + value, 0) / part.length;
    if (Math.sqrt(part.reduce((sum, value) => sum + (value - mean) ** 2, 0) / part.length) > 20) return null;
  }
  const [r, g, b] = parts.map(median), high = Math.max(r, g, b), range = high - Math.min(r, g, b);
  if (!high || range / high <= 0.5) return null;
  const sector = high === r ? (g - b) / range : high === g ? 2 + (b - r) / range : 4 + (r - g) / range;
  const degrees = (sector * 60 + 360) % 360;
  for (const [name, [low, top]] of Object.entries(TEAM_HUES)) {
    if ((low <= degrees && degrees <= top) || (low <= degrees + 360 && degrees + 360 <= top)) return name;
  }
  return null;
}

// How much of part of a row is white, from 0 to 1.
function whiteShare(data, top, bottom, columns) {
  let white = 0;
  each(data, top, bottom, columns, (r, g, b) => { if (r > 200 && g > 200 && b > 200) white++; });
  return white / ((bottom - top) * (columns[1] - columns[0]));
}

// The player's place without team colours, where their row is yellow.
function findYellowPlace(data) {
  const rows = [];
  for (let y = 20; y < 700; y++) {
    let yellow = 0;
    each(data, y, y + 1, [1090, 1150], (r, g, b) => { if (r > 215 && g > 140 && b < 90) yellow++; });
    if (yellow / 60 > 0.8) rows.push(y);
  }
  if (rows.length < 28 || rows.length > 60 || rows[rows.length - 1] - rows[0] >= 60) return null;
  const place = ((rows[0] + rows[rows.length - 1]) / 2 - FIRST_ROW_Y) / ROW_HEIGHT + 1, nearest = round(place);
  if (nearest < 1 || nearest > EXTRA_ROW || Math.abs(place - nearest) >= ROW_TOLERANCE) return null;
  return scoresShown(data) >= (nearest < EXTRA_ROW ? SCORES_NEEDED : 8) ? nearest : null;
}
// How many of the first 12 rows have a white total. Sand or a handrail can be as yellow as the player's row, but has no list
// around it. The extra row is only there when the list is full.
function scoresShown(data) {
  let rows = 0;
  for (let place = 1; place <= 12; place++) {
    const middle = round(FIRST_ROW_Y + ROW_HEIGHT * (place - 1)), white = whiteShare(data, middle - 10, middle + 11, TOTALS);
    if (white > 0.03 && white < 0.5) rows++;
  }
  return rows;
}

// The top of the label with the next track's name, or null if this doesn't look like the map.
export function findMapLabel(data) {
  let sum = 0;
  each(data, 60, 560, [20, 690], (r, g, b) => { sum += r + g + b; });
  if (sum / (500 * 670 * 3) >= 80) return null;
  for (const top of LABEL.tops) {
    let dark = 0, bright = 0;
    each(data, top + 7, top + 21, [965, 1047], (r, g, b) => {
      const most = Math.max(r, g, b);
      if (most < 60) dark++;
      if (most > 190) bright++;
    });
    const size = 14 * 82;
    if (dark / size > 0.25 && bright / size > 0.05 && bright / size < 0.6) return top;
  }
  return null;
}

// Some spots of the picture OBS sends while its virtual camera is off, a blue background with its logo: [x, y, red, green, blue].
const CAMERA_OFF = [
  [60, 40, 33, 42, 84], [1200, 60, 33, 42, 84], [1100, 330, 33, 42, 84], [60, 300, 34, 49, 109], [250, 400, 34, 49, 109], [900, 420, 34, 49, 109],
  [60, 690, 24, 26, 48], [1100, 650, 24, 26, 48], [640, 97, 255, 255, 255], [640, 407, 255, 255, 255], [610, 580, 143, 143, 143],
];
const MOST_COLOUR_CHANGE = 16;  // browsers and OBS's settings change the colours a little
export const isCameraOff = (data) => CAMERA_OFF.every(([x, y, ...colour]) => (
  colour.every((value, i) => Math.abs(data[(y * 1280 + x) * 4 + i] - value) <= MOST_COLOUR_CHANGE)
));

// Where a route's name could be: like a track's, but anywhere on the map. Best first, because dark parts of the map can look
// more like a name than the name does. Empty if there isn't one, or the best is in a track's spot.
// It starts below the top right corner, where the game names the track while everyone waits for the next race. No route's name
// is that high.
const MAP_AREA = { left: 730, right: 1270, top: 80, bottom: 620 };
const MOST_LABELS = 3;
const TRACK_NAME = { x: 1006, ys: [250, 226], within: 12 };
// Whether a name's middle is where a track's is. No route's name comes within 40 pixels of it.
export const isTrackSpot = (x, y) => Math.abs(x - TRACK_NAME.x) <= TRACK_NAME.within && TRACK_NAME.ys.some((at) => Math.abs(y - at) <= TRACK_NAME.within);
export function findRouteLabels(data) {
  let sum = 0;
  each(data, 60, 560, [20, 690], (r, g, b) => { sum += r + g + b; });
  if (sum / (500 * 670 * 3) >= 80) return [];
  const width = MAP_AREA.right - MAP_AREA.left;
  const spots = [];
  for (let top = MAP_AREA.top; top < MAP_AREA.bottom; top += 2) {
    const dark = new Uint8Array(width), bright = new Uint8Array(width), edge = new Uint8Array(width);
    for (let x = 0; x < width; x++) {
      for (let y = top + 1; y < top + 21; y++) {
        const i = (y * WIDTH + MAP_AREA.left + x) * 4, most = Math.max(data[i], data[i + 1], data[i + 2]);
        if (y < top + 3) { if (most < 70) edge[x]++; continue; }
        if (most < 60) dark[x]++;
        if (most > 190) bright[x]++;
      }
    }
    const consider = (start, end, from, to) => {
      let total = 0, white = 0, edges = 0;
      for (let x = start; x < end; x++) { total += dark[x]; white += bright[x]; edges += edge[x]; }
      const size = 18 * (end - start);
      if (end - start < 60 || end - start >= 330 || white / size <= 0.08 || white / size >= 0.5 || total / size <= 0.35) return;
      spots.push({ score: (total + white) / size + edges / (2 * (end - start)), top, left: from + MAP_AREA.left, right: to + MAP_AREA.left });
    };
    // Each stretch of black, which letters can hide for a few columns.
    for (let start = 0; start < width; start++) {
      if (dark[start] <= 5) continue;
      let end = start + 1;
      for (let x = start + 1; x < width && x < end + 6; x++) if (dark[x] > 5) end = x + 1;
      // The letters in it, because the black can run on into dark ground. The widest gap between words is about 10.
      const words = [];
      for (let x = start; x < end; x++) {
        if (bright[x] < 2) continue;
        if (words.length && x - words.at(-1)[1] <= 16) words.at(-1)[1] = x;
        else words.push([x, x]);
      }
      const wide = words.filter(([from, to]) => to - from >= 40).sort((a, b) => b[1] - b[0] - (a[1] - a[0]));
      if (end - start < 330) {
        if (wide.length) consider(start, end, ...wide[0]);
      } else {  // too much black to be only a name, so just what's around the letters
        for (const [from, to] of wide) consider(Math.max(start, from - 12), Math.min(end, to + 13), from, to);
      }
      start = end;
    }
  }
  const labels = [];
  for (const { top, left, right } of spots.sort((a, b) => b.score - a.score)) {
    const x = (left + right) / 2, y = top + 12;
    if (labels.some((label) => Math.abs(label.y - y) < 24 && left < label.right && right > label.left)) continue;
    if (!labels.length && isTrackSpot(x, y)) return [];
    labels.push({ x, y, top: top - 3, left: Math.max(MAP_AREA.left, left - 30), right: right + 30 });
    if (labels.length === MOST_LABELS) break;
  }
  return labels;
}

// The 12 rows of a results screen, from 1st to 12th: each name's letters, from 0 (background) to 1, in the same spot
// whatever the row's colours are, and its team's colour or null. Rows without a player have whatever is behind them.
export const NAME = { width: NAMES[1] - NAMES[0], height: 33 };
export function readRows(data) {
  const rows = [];
  for (let place = 1; place <= 12; place++) {
    const top = round(FIRST_ROW_Y + ROW_HEIGHT * (place - 1)) - 16, bottom = top + NAME.height;
    const name = new Float32Array(NAME.width * NAME.height);
    let i = 0, letters;
    if (whiteShare(data, top + 6, top + 27, NAMES) > 0.015) {
      letters = (r, g, b) => (Math.min(r, g, b) - 150) / 80;
    } else {  // dark letters on a team's colour
      const brightness = [];
      each(data, top, bottom, NAMES, (r, g, b) => brightness.push((r + g + b) / 3));
      const plain = Math.max(median(brightness), 1);
      letters = (r, g, b) => (plain - (r + g + b) / 3) / (plain * 0.4) - 0.2;
    }
    each(data, top, bottom, NAMES, (r, g, b) => { name[i++] = Math.min(1, Math.max(0, letters(r, g, b))); });
    rows.push({ name, colour: teamColour(data, top + 6, top + 27) });
  }
  return rows;
}

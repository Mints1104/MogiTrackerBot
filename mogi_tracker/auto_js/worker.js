// Reads the camera's pictures away from the page, because browsers slow a hidden page's own timers down.
import { EXTRA_ROW, EXTRA_ROW_NUMBER, LABEL, findMapLabel, findPlace, findRouteLabels, isCameraOff } from "./recognise.js";
import { chooseListPictures, hasTotals, readFinalStandings, readMapStandings, readRaceList, readResults } from "./standings.js";
import { middle } from "./team_scores.js";

const MS_BETWEEN_PICTURES = 250;
// The results stay up for about 5 seconds before the overall standings, which have an extra row too.
const EXTRA_ROW_PICTURES = 8;
// Names are read from this many pictures of the results, as the race behind them shows through.
const RESULTS_PICTURES = 3;
const canvas = new OffscreenCanvas(1280, 720);
const context = canvas.getContext("2d", { willReadFrequently: true });
let last = -Infinity, lastSpots = [];
// Between a map and its result. True at first, so a results screen from the gallery works too.
// The page says when there's a new map, since only its name tells it from other dark pictures.
let racing = true, place = null, reads = 0, extraRows = 0;
// No race is over this soon after its map shows up, which stays for about 10 seconds. Before the countdown the camera
// stays still, so something yellow where the results go can look like one: DK Pass has a wall there.
const EARLIEST_RESULT_MS = 55000;
let mapAt = -Infinity, mapPhotoWanted = false;
// The latest results' rows, while there are still pictures of them to collect, and whether to look for team colours.
let results = null, teamColours = true;

// Everyone's totals in a 24p mogi. The map's list has to stay the same for a few pictures, as it fades in. The final
// screen's has confetti falling in front of it, so each total comes from the pictures that agree on it.
const STANDINGS_PICTURES = 3, MOST_FINAL_PICTURES = 12;
let mapLists = [], finalLists = [], finalSent = false;
const totals = (rows) => rows.map((row) => row.total).join();
function postStandings(lists, rows, final) {
  const recent = lists.slice(-5);
  postMessage({ type: "standings", final, rows: rows.map((row, i) => ({ ...row, name: middle(recent.map((list) => list[i].name)) })) });
}
// Sends the totals once a few pictures of the map in a row agree on them.
function lookAtMapStandings(data) {
  const rows = readMapStandings(data);
  if (!rows || (mapLists.length && totals(rows) !== totals(mapLists[0]))) mapLists = [];
  if (rows && mapLists.push(rows) === STANDINGS_PICTURES) postStandings(mapLists, rows, false);
}
// Sends the final totals once every one has been read the same at least twice.
function lookAtFinalStandings(data) {
  const rows = finalSent ? null : readFinalStandings(data);
  if (!rows) return;
  finalLists = [...finalLists, rows].slice(-MOST_FINAL_PICTURES);
  if (finalLists.length < STANDINGS_PICTURES) return;
  const agreed = rows.map((row, i) => {
    const counts = new Map();
    for (const list of finalLists) if (list[i].total !== null) counts.set(list[i].total, (counts.get(list[i].total) || 0) + 1);
    const [total, times] = [...counts].sort((a, b) => b[1] - a[1])[0] || [null, 0];
    return { ...row, total: times >= 2 ? total : null };
  });
  if (agreed.some((row, i) => row.total === null || (i && row.total > agreed[i - 1].total))) return;
  finalSent = true;
  postPhoto("final");
  postStandings(finalLists, agreed, true);
}

// What everyone got in a race, for 24p. The game scrolls through all 24 for about 1.5 seconds, just before the player's own
// result can be read. The pictures from around then are kept until a moment after it is.
const LIST_PICTURES = 16, LIST_PICTURES_AFTER = 4;
let raceLists = [], listShots = [], listEnds = 0;
// The player's row stays at the bottom while the others scroll, so in 13th or lower their result can be read before the list gets
// to 1st. Then this is how many more pictures can replace the race's one, once they show 1st.
const TOP_PICTURES = 12;
let topPictures = 0;
function lookAtRaceList(data, seen) {
  if (!racing && !listEnds && !topPictures) return;
  const rows = readRaceList(data);
  // The player's row can be where another place would be, so it doesn't count as that one.
  const isExtra = ({ middle }) => seen === EXTRA_ROW && middle > EXTRA_ROW_NUMBER.top;
  const places = rows.flatMap((row) => (row.place === null || isExtra(row) ? [] : [row.place]));
  if (topPictures) {
    topPictures--;
    if (places.includes(1)) {
      topPictures = 0;
      postPhoto("result");
    }
  }
  if (!racing && !listEnds) return;
  raceLists = [...raceLists, rows].slice(-LIST_PICTURES);
  listShots = [...listShots, { places, picture: places.length ? takePhoto() : null }].slice(-LIST_PICTURES);
  if (listEnds && !--listEnds) {
    postMessage({ type: "raceList", rows: raceLists.flat() });
    postListPhotos(chooseListPictures(listShots));
    raceLists = [];
    listShots = [];
  }
}
async function postListPhotos(chosen) {
  const list = await Promise.all(chosen.map(async ({ places, picture }) => ({ places, picture: await picture })));
  postMessage({ type: "photo", kind: "list", picture: list.filter(({ picture }) => picture) });
}

// A few pixels of the last picture, and when they last changed: OBS keeps sending one picture when its camera is off.
let sample = null, changed = 0, cameraOff = false;
function checkMoving(data, now) {
  const next = new Uint8Array(400);
  for (let i = 0; i < next.length; i++) next[i] = data[((i * 2311) % (1280 * 720)) * 4 + 1];
  if (!sample || next.some((value, i) => Math.abs(value - sample[i]) > 6)) {
    sample = next;
    changed = now;
  }
}

// Looks at one picture for everything: the map, the totals, and the player's result.
function look(frame, now) {
  context.drawImage(frame, 0, 0, 1280, 720);
  const { data } = context.getImageData(0, 0, 1280, 720);
  checkMoving(data, now);
  cameraOff = isCameraOff(data);
  if (mapPhotoWanted) postPhoto("map");
  mapPhotoWanted = false;
  const spots = findRouteLabels(data), top = spots.length ? null : findMapLabel(data);
  // The map stays still, unlike the many things in a race that look like a name for one picture.
  const still = spots.filter((spot) => lastSpots.some((other) => Math.hypot(spot.x - other.x, spot.y - other.y) < 4));
  lastSpots = spots;
  const picture = (left, right, from) => context.getImageData(left, from, right - left, LABEL.height);
  if (still.length) {
    postMessage({ type: "map", labels: still.map((spot) => ({ label: picture(spot.left, spot.right, spot.top), spot: [spot.x, spot.y] })) });
  } else if (top !== null) {
    postMessage({ type: "map", labels: [{ label: picture(LABEL.left, LABEL.right, top) }] });
  }
  if (spots.length || top !== null) lookAtMapStandings(data);
  else {
    mapLists = [];
    lookAtFinalStandings(data);
  }
  const seen = findPlace(data, teamColours);
  lookAtRaceList(data, seen);
  if (results) {
    // The list changes to overall standings soon after, usually with the player in another place.
    if (seen === results.place) results.pictures.push(readResults(data));
    if (seen !== results.place || results.pictures.length === RESULTS_PICTURES) {
      postMessage({ type: "results", ...results });
      results = null;
    }
  }
  if (extraRows) {
    extraRows--;
    if (seen === EXTRA_ROW) postExtraRow();
    if (!extraRows) postMessage({ type: "extraRowsEnd" });
  }
  reads = seen !== null && seen === place ? reads + 1 : 1;
  place = seen;
  if (seen !== null && racing && reads >= 2 && now - mapAt >= EARLIEST_RESULT_MS) {
    const rows = readResults(data);
    if (!hasTotals(rows)) return;
    racing = false;
    listEnds = LIST_PICTURES_AFTER;
    postMessage({ type: "finished" });
    const { places } = listShots.at(-1);
    postPhoto("result", places);
    if (seen === EXTRA_ROW) {
      if (!places.includes(1)) topPictures = TOP_PICTURES;
      extraRows = EXTRA_ROW_PICTURES;
      postExtraRow();
    } else {
      postMessage({ type: "place", place: seen });
      results = { place: seen, pictures: [rows] };
    }
  }
}
// A picture for the race's screenshots and "Report a problem": "map", "result", "final" (the final scoreboard), or "list" for the
// ones from the scrolling results. `places` are the ones it shows, if they could be read.
const takePhoto = () => canvas.convertToBlob({ type: "image/jpeg", quality: 0.7 }).catch(() => null);
function postPhoto(kind, places = []) {
  takePhoto().then((picture) => { if (picture) postMessage({ type: "photo", kind, picture, places }); });
}
function postExtraRow() {
  const { left, top, width, height } = EXTRA_ROW_NUMBER;
  postMessage({ type: "extraRow", number: context.getImageData(left, top, width, height) });
}

// Looks at a picture, then tells the page it's done.
function take(frame, now) {
  try {
    last = now;
    look(frame, now);
    postMessage({ type: "picture", still: now - changed, cameraOff });
  } catch (error) {
    postMessage({ type: "error", message: String(error) });
  } finally {
    frame.close();  // the camera stops sending if they pile up
  }
}

onmessage = async ({ data: { readable, frame, askForPictures, newMap, ago = 0, finalAgain, lookForColours } }) => {
  if (askForPictures) {
    // Firefox: the page takes the pictures, but the timer is here because the page's own is slowed down in a background tab.
    setInterval(() => postMessage({ type: "next" }), MS_BETWEEN_PICTURES);
    return;
  }
  if (frame) {
    take(frame, performance.now());
    return;
  }
  if (lookForColours !== undefined) {
    teamColours = lookForColours;
    return;
  }
  if (finalAgain) {
    // The final standings didn't add up, so something was misread. They stay up for a while.
    finalLists = [];
    finalSent = false;
    return;
  }
  if (newMap) {
    racing = true;
    mapAt = performance.now() - ago;  // `ago` is for a map from before the page was refreshed
    mapPhotoWanted = !ago;
    extraRows = 0;
    raceLists = [];
    listShots = [];
    listEnds = topPictures = 0;
    finalLists = [];
    finalSent = false;
    return;
  }
  const reader = readable.getReader();
  while (true) {
    const { value: picture, done } = await reader.read();
    if (done) break;
    const now = performance.now();
    // A little early is fine: waiting for the next one would drop below 4 a second.
    if (now - last < MS_BETWEEN_PICTURES - 10) picture.close();
    else take(picture, now);
  }
  postMessage({ type: "ended" });
};

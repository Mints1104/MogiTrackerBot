// Turns what the worker sees into races: a track or route from the map, then the first result that follows it.
import { createNumberReader, createTrackReader } from "./track_reader.js";
import { isTrackSpot } from "./recognise.js";
import { findStart } from "./routes.js";

// The same rule as auto_mode/races.py: enough reads that agree, and at least twice as many as for anything else.
const READS_NEEDED = 3;
// The map stays up for about 10 seconds. A sighting this long after the last one is a new map.
const SAME_MAP_MS = 30000;

function mostRead(names) {
  const [first, second] = [...names].sort((a, b) => b[1] - a[1]);
  return first && first[1] >= READS_NEEDED && first[1] >= 2 * (second ? second[1] : 0) ? first[0] : null;
}
const count = (names, name) => names.set(name, (names.get(name) || 0) + 1);

// Kept between connections, because they take a second to load.
let readers;

// `on` has map(), track(name, spot), results(rows, place), standings(rows, final) and place(number, or null if it couldn't be
// read). `newMap` tells the worker to expect a result. A route whose start isn't clear is named "? → Acorn Heights",
// and `spot` is where its name was.
export async function createRaceReader(on, newMap) {
  readers ??= Promise.all([createNumberReader(), createTrackReader()]);
  let readNumber, readTrack;
  try {
    [readNumber, readTrack] = await readers;
  } catch (error) {
    readers = undefined;  // so the next try loads them again
    throw error;
  }
  let map = null, busy = false, extraRows = [];

  async function seeMap(labels, now) {
    if (busy || (map && map.done && now - map.last <= SAME_MAP_MS)) return;
    busy = true;
    let track, spot;
    try {
      for (const found of labels) {
        ({ track } = await readTrack(found.label));
        // Part of the map can look more like a name than a track's own does, like the lava at Bowser's Castle.
        spot = found.spot && isTrackSpot(...found.spot) ? undefined : found.spot;
        if (track) break;
      }
    } finally {
      busy = false;
    }
    if (!track) return;
    if (!map || now - map.last > SAME_MAP_MS) {
      map = { names: new Map(), done: false };
      newMap();
      on.map();
    }
    map.last = now;
    count(map.names, spot ? `${findStart(track, ...spot) || "?"} → ${track}` : track);
    const name = mostRead(map.names);
    if (!name) return;
    map.done = true;
    on.track(name, spot);
  }

  async function finishExtraRows(reads) {
    const places = new Map();
    for (const place of await Promise.all(reads)) if (place) count(places, place);
    on.place(mostRead(places));
  }

  return (message) => {
    if (message.type === "map") {
      return seeMap(message.labels, performance.now());
    } else if (message.type === "place") {
      on.place(message.place);
    } else if (message.type === "results") {
      return on.results(message.pictures, message.place);
    } else if (message.type === "standings") {
      return on.standings(message.rows, message.final);
    } else if (message.type === "extraRow") {
      extraRows.push(readNumber(message.number).catch(() => null));
    } else if (message.type === "extraRowsEnd") {
      const reads = extraRows;
      extraRows = [];
      return finishExtraRows(reads);
    }
  };
}

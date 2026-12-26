// Turns what the worker sees into races: a track or route from the map, then the first result that follows it.
import { createNumberReader, createTrackReader } from "./track_reader.js";
import { isTrackSpot } from "./recognise.js";
import { findStart } from "./routes.js";

// Enough reads that agree, and at least twice as many as for anything else.
const READS_NEEDED = 3;
// The map stays up for about 10 seconds. A sighting this long after the last one is a new map.
const SAME_MAP_MS = 30000;
// Before race 1 the player can open the map themselves, and it names whatever they point at. So then every sighting after a
// gap this long is a new map, and so is another name on the same one.
const REOPENED_MAP_MS = 3000;

// The name that was read most, or null if it isn't clear yet.
function mostRead(names) {
  const [first, second] = [...names].sort((a, b) => b[1] - a[1]);
  return first && first[1] >= READS_NEEDED && first[1] >= 2 * (second ? second[1] : 0) ? first[0] : null;
}
const count = (names, name) => names.set(name, (names.get(name) || 0) + 1);

// Kept between connections, because they take a second to load.
let readers;

// `on` has map(), track(name, spot), results(rows, place), raceList(rows), standings(rows, final) and place(number, or null if it couldn't be
// read), and beforeRace1(), whether race 1 is still to be saved. `newMap` tells the worker to
// expect a result. A route whose start isn't clear is named "? → Acorn Heights", and `spot` is where its name was. `load` is only for tests.
export async function createRaceReader(on, newMap, load = () => Promise.all([createNumberReader(), createTrackReader()])) {
  readers ??= load();
  let readNumber, readTrack;
  try {
    [readNumber, readTrack] = await readers;
  } catch (error) {
    readers = undefined;  // so the next try loads them again
    throw error;
  }
  let map = null, busy = false, extraRows = [], sighted = -Infinity, reopened = false;

  function startMap(now) {
    map = { names: new Map(), name: null, others: [], last: now };
    reopened = false;
    newMap();
    on.map();
  }
  // Reads the names on a picture of the map. Once enough reads agree, that's the track.
  async function seeMap(labels, now) {
    // Counted even while a name is being read, which can take a while on a slow PC.
    if (now - sighted > REOPENED_MAP_MS) reopened = true;
    sighted = now;
    if (busy || (map && map.name && !on.beforeRace1() && now - map.last <= SAME_MAP_MS)) return;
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
    const read = spot ? `${findStart(track, ...spot) || "?"} → ${track}` : track;
    if (!map || now - map.last > SAME_MAP_MS || (reopened && on.beforeRace1())) startMap(now);
    map.last = now;
    if (map.name) {
      // Still before race 1. The same few reads in a row as for a new map mean the name has changed.
      map.others = read === map.name ? [] : [...map.others.filter((other) => other === read), read];
      if (map.others.length < READS_NEEDED) return;
      startMap(now);
      map.names.set(read, READS_NEEDED);
    } else {
      count(map.names, read);
    }
    map.name = mostRead(map.names);
    if (map.name) on.track(map.name, spot);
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
    } else if (message.type === "raceList") {
      return on.raceList(message.rows);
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

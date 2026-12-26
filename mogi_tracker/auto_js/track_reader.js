// Turns the map's label into a track's name.
import { NAME } from "./recognise.js";
import { SNES_COURSES, TRACK_NAMES, UK_NAMES } from "./tracks.js";

// The text reader, with the hash of each file. This page is logged in as the player, so the browser must refuse the
// files if they ever change.
const CDN = "https://cdn.jsdelivr.net/npm/";
const LIBRARY = [CDN + "tesseract.js@5.1.1/dist/tesseract.esm.min.js", "sha384-QQzZA46xA/VjjQvj6owZDvSOm5wwh/sb9wG3cf1XT2fC/4FT9H9BEhCur31NYnos"];
const WORKER = [CDN + "tesseract.js@5.1.1/dist/worker.min.js", "sha384-zxn+VqofFzXpH99dUb3fa4ywoSBQJPy6/6oEaJHPlblZXr53a0g1Jl6720vgSzB7"];
const CORE = [CDN + "tesseract.js-core@5.1.1/tesseract-core-simd-lstm.wasm.js", "sha384-YM1G+zaWYy9VSRP2C101LCgzh7n3Hqb6OEm9qDoZYgCADsni3nnECskC3WialQB7"];
let files;
async function checkedUrl([url, integrity]) {
  const code = await (await fetch(url, { integrity, credentials: "omit" })).blob();
  return URL.createObjectURL(new Blob([code], { type: "text/javascript" }));
}
// Starts Tesseract, which reads the text in pictures.
async function createWorker() {
  files ??= Promise.all([LIBRARY, WORKER, CORE].map(checkedUrl));
  let library, workerPath, core;
  try {
    [library, workerPath, core] = await files;
  } catch (error) {
    files = undefined;  // so the next try downloads them again
    throw error;
  }
  const { default: Tesseract } = await import(library);
  // It only takes a path that ends in "js" as the exact file to use.
  return Tesseract.createWorker("eng", 1, { workerPath, workerBlobURL: false, corePath: core + "#js" });
}
const BORDER = 40, CLOSE_ENOUGH = 0.7;
// How much to cut off the label's ends and to enlarge it. The second is only tried if the first can't be read.
// On the 240 saved maps, the first reads all of them and the second 236, and neither gives a wrong track.
const LOOKS = [{ edge: 6, scale: 2 }, { edge: 4, scale: 3 }];
const NAMES = [...TRACK_NAMES, ...Object.keys(UK_NAMES)];

// The label as large black text on white, without the map around it.
export function labelCanvas({ data, width, height }, { edge, scale }) {
  const brightness = new Float64Array(width * height);
  for (let i = 0; i < brightness.length; i++) brightness[i] = Math.max(data[i * 4], data[i * 4 + 1], data[i * 4 + 2]);
  const bar = Array.from({ length: width }, (_, x) => {
    let dark = 0;
    for (let y = 0; y < height; y++) if (brightness[y * width + x] < 60) dark++;
    return dark / height > 0.3;
  });
  // Letters can hide the black for a few columns, so the bar only ends after a longer gap.
  let start = width >> 1, end = start;
  while (start > 0 && bar.slice(Math.max(0, start - 6), start).some(Boolean)) start--;
  while (end < width && bar.slice(end, end + 6).some(Boolean)) end++;
  // The map shows at the bar's slanted ends, and gets read as an extra letter.
  if (end - start > 40) [start, end] = [start + edge, end - edge];
  else [start, end] = [0, width];

  const small = document.createElement("canvas");
  small.width = end - start; small.height = height;
  const image = new ImageData(small.width, height);
  for (let y = 0; y < height; y++) {
    for (let x = start; x < end; x++) {
      const i = (y * small.width + x - start) * 4;
      image.data[i] = image.data[i + 1] = image.data[i + 2] = 255 - Math.trunc(Math.min(255, Math.max(0, (brightness[y * width + x] - 90) * 2.3)));
      image.data[i + 3] = 255;
    }
  }
  small.getContext("2d").putImageData(image, 0, 0);
  const large = document.createElement("canvas");
  large.width = small.width * scale + BORDER * 2; large.height = height * scale + BORDER * 2;
  const context = large.getContext("2d");
  context.fillStyle = "#fff";
  context.fillRect(0, 0, large.width, large.height);
  context.imageSmoothingQuality = "high";
  context.drawImage(small, BORDER, BORDER, small.width * scale, height * scale);
  return large;
}

const lastNumber = (text) => (/\d$/.exec(text) || [""])[0];

// The track that some read text means, or null. The text can have mistakes.
export function matchTrack(raw) {
  let text = raw.trim().toLowerCase().replace(/(?<=\d)[ .!'|\])}-]+\w?$/, "");
  const snes = /^s\w?es\s/.exec(text);
  if (snes) text = text.slice(snes[0].length).replace(/\s[filt|!]$/, " 1");
  else if (/\s[^\d\s]$/.test(text)) {
    // A number that couldn't be read, or a speck. It's only safe to ignore if no track has this name with a number.
    const plain = closest(text.slice(0, -2), false);
    return plain && !NAMES.some((name) => name.startsWith(plain) && lastNumber(name)) ? UK_NAMES[plain] || plain : null;
  }
  const best = closest(text, Boolean(snes));
  return best && (UK_NAMES[best] || best);
}

// The track name most like the text. The numbers at the end have to match, as rMC1 and rMC2 are different tracks.
function closest(text, snes) {
  let best = null, score = CLOSE_ENOUGH;
  for (const name of NAMES) {
    if (lastNumber(name) !== lastNumber(text) || (snes && !SNES_COURSES.some((course) => name.startsWith(course)))) continue;
    const close = likeness(name.toLowerCase(), text);
    if (close >= score) [best, score] = [name, close];
  }
  return best;
}

// The same measure as Python's difflib: 2 x the letters in matching runs / all letters.
export function likeness(a, b) {
  const matching = (a0, a1, b0, b1) => {
    let size = 0, at = a0, bt = b0;
    for (let i = a0; i < a1; i++) {
      for (let j = b0; j < b1; j++) {
        let k = 0;
        while (i + k < a1 && j + k < b1 && a[i + k] === b[j + k]) k++;
        if (k > size) [size, at, bt] = [k, i, j];
      }
    }
    return size && size + matching(a0, at, b0, bt) + matching(at + size, a1, bt + size, b1);
  };
  return a.length + b.length ? (2 * matching(0, a.length, 0, b.length)) / (a.length + b.length) : 1;
}

// The place on the results' extra row, as black on white. Its white number is on yellow, which has almost no blue.
export function numberCanvas({ data, width, height }) {
  const blue = Array.from({ length: width * height }, (_, i) => Math.min(data[i * 4], data[i * 4 + 1], data[i * 4 + 2]));
  const sorted = [...blue].sort((a, b) => a - b), low = sorted[sorted.length >> 1], high = sorted[Math.floor(sorted.length * 0.99)];
  const small = document.createElement("canvas");
  small.width = width; small.height = height;
  const image = new ImageData(width, height);
  blue.forEach((value, i) => {
    image.data.fill(255 - (255 * (value - low)) / (high - low + 1), i * 4, i * 4 + 3);
    image.data[i * 4 + 3] = 255;
  });
  small.getContext("2d").putImageData(image, 0, 0);
  const large = document.createElement("canvas");
  large.width = width * 2 + BORDER * 2; large.height = height * 2 + BORDER * 2;
  const context = large.getContext("2d");
  context.fillStyle = "#fff";
  context.fillRect(0, 0, large.width, large.height);
  context.imageSmoothingQuality = "high";
  context.drawImage(small, BORDER, BORDER, width * 2, height * 2);
  return large;
}

// A name from `readRows` as large black text on white, or its first `repeat` columns three times over.
const NAME_SCALE = 3;
function nameCanvas(name, repeat) {
  const small = document.createElement("canvas");
  small.width = NAME.width; small.height = NAME.height;
  const image = new ImageData(NAME.width, NAME.height);
  name.forEach((ink, i) => { image.data.fill(255 - ink * 255, i * 4, i * 4 + 3); image.data[i * 4 + 3] = 255; });
  small.getContext("2d").putImageData(image, 0, 0);
  const width = repeat || NAME.width, times = repeat ? 3 : 1, large = document.createElement("canvas");
  large.width = width * times * NAME_SCALE + BORDER * 2; large.height = NAME.height * NAME_SCALE + BORDER * 2;
  const context = large.getContext("2d");
  context.fillStyle = "#fff";
  context.fillRect(0, 0, large.width, large.height);
  context.imageSmoothingQuality = "high";
  for (let i = 0; i < times; i++) context.drawImage(small, 0, 0, width, NAME.height, BORDER + i * width * NAME_SCALE, BORDER, width * NAME_SCALE, NAME.height * NAME_SCALE);
  return large;
}
export const nameUrl = (name) => nameCanvas(name).toDataURL();

// Gives a function that reads a player's name: with PaddleOCR, or with Tesseract if that can't be used.
const LONGEST_LOAD_MS = 60000, LONGEST_READ_MS = 10000;
export async function createNameReader() {
  let simple;
  const readSimply = async (...name) => (await (simple ??= createSimpleNameReader()))(...name);
  let better = await createBetterNameReader().catch((error) => { console.warn("Using the simpler name reader:", error); });
  return async (...name) => {
    if (!better) return readSimply(...name);
    try {
      return await better(...name);
    } catch (error) {
      console.warn("Using the simpler name reader:", error);
      better = null;
      return readSimply(...name);
    }
  };
}
// Reads names with PaddleOCR, in its own worker.
async function createBetterNameReader() {
  const worker = new Worker("/dashboard/auto/name_worker.js", { type: "module" }), waiting = new Map();
  let nextId = 0, timer;
  try {
    await new Promise((resolve, reject) => {
      timer = setTimeout(() => reject(new Error("it took too long to load")), LONGEST_LOAD_MS);
      worker.onerror = (event) => reject(new Error(event.message || "it couldn't start"));
      worker.onmessage = ({ data }) => (data.ready ? resolve() : reject(new Error(data.failed)));
    });
  } catch (error) {
    worker.terminate();
    throw error;
  } finally {
    clearTimeout(timer);
  }
  worker.onmessage = ({ data: { id, text, error } }) => {
    const { resolve, reject } = waiting.get(id) || {};
    waiting.delete(id);
    if (error) reject?.(new Error(error));
    else resolve?.(text);
  };
  return (name, repeat) => new Promise((resolve, reject) => {
    const id = nextId++, late = setTimeout(() => { worker.terminate(); reject(new Error("it took too long to read a name")); }, LONGEST_READ_MS);
    const done = (finish) => (value) => { clearTimeout(late); finish(value); };
    waiting.set(id, { resolve: done(resolve), reject: done(reject) });
    worker.postMessage({ id, name, repeat });
  });
}
// Reads names with Tesseract.
async function createSimpleNameReader() {
  const worker = await createWorker();
  await worker.setParameters({ tessedit_pageseg_mode: "7" });
  return async (name, repeat) => (await worker.recognize(nameCanvas(name, repeat).toDataURL())).data.text.trim();
}

// Gives a function that reads a place from 13 to 24, or null.
export async function createNumberReader() {
  const worker = await createWorker();
  await worker.setParameters({ tessedit_pageseg_mode: "7", tessedit_char_whitelist: "0123456789" });
  return async (number) => {
    const { data } = await worker.recognize(numberCanvas(number).toDataURL());
    const place = Number(data.text.trim());
    return place >= 13 && place <= 24 ? place : null;
  };
}

// Gives a function that reads a track's name from the map.
export async function createTrackReader() {
  const worker = await createWorker();
  await worker.setParameters({ tessedit_pageseg_mode: "7" });  // one line of text
  return async (label) => {
    // A data URL, because Tesseract turns a canvas into a blob, which browsers hold up for seconds while the tab is
    // hidden. Found in the fork of PFQNiet's mkw-lounge-tracker (MIT): github.com/Mints1104/mkw-lounge-tracker
    let found;
    for (const look of LOOKS) {
      const { data } = await worker.recognize(labelCanvas(label, look).toDataURL());
      found = { text: data.text.trim(), track: matchTrack(data.text) };
      if (found.track) break;
    }
    return found;
  };
}

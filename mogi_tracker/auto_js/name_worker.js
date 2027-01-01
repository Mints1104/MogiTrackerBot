// Reads players' names with PaddleOCR (Apache 2.0), which knows English, Japanese and Chinese. It takes about a second
// for 12 names, so it runs in this worker to keep the page smooth. The names never leave the PC.
import { NAME } from "./recognise.js";
import { alike, firstLetter, isJoined } from "./team_scores.js";

// Everything it downloads (28 MB), with the hash of each file. The model is kept, so that's only once per browser.
const RUNTIME = "https://cdn.jsdelivr.net/npm/onnxruntime-web@1.22.0/dist/";
const MODEL = "https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_rec_onnx/resolve/ed152b8b495f84de93cda5709d768548a9127622/";
const LIBRARY = [RUNTIME + "ort.wasm.min.mjs", "sha384-gnybD0DbcdbgochNJEKfs1JeM+0iPWzSESNavtMDLT/E34RAPtXngFE4AVdlcScw"];
const LOADER = [RUNTIME + "ort-wasm-simd-threaded.mjs", "sha384-LXMGGJ76ujT3yGw+OWQZVB6vBmJ7lqTO957Fh6ov3385aw3EncleBNFfYFAl3vXW"];
const PROGRAM = [RUNTIME + "ort-wasm-simd-threaded.wasm", "sha384-Eu/XUdOA62yl+TueG792KtrQlAGAMW3g10sY4G3LBYyYZUtM126Z4Gr3ljTlXUGG"];
const READER = [MODEL + "inference.onnx", "sha384-yMSNq1QGE4bEmh6KNALOrfO3BjMkxAHDHTXPOkFhAgvwDCM90n6ARnKzPKoIi6iE"];
const LETTERS = [MODEL + "inference.yml", "sha384-YCeWIU5VgPEMsGR8Bb4pifsmRZgJOx8NgF/j4uJKTms2QFeYdwmFwu0OMBVQ5qqI"];
const SAVED = "auto-mode-name-reader";

async function download([url, integrity]) {
  const answer = await fetch(url, { integrity, credentials: "omit" });
  if (!answer.ok) throw new Error(`${url} answered ${answer.status}`);
  return answer;
}
// Hugging Face's links change every time, so the browser wouldn't keep these files by itself.
async function saved(file) {
  const cache = await caches.open(SAVED).catch(() => null);
  const kept = await cache?.match(file[0]);
  if (kept) return kept;
  const answer = await download(file);
  await cache?.put(file[0], answer.clone()).catch(() => {});  // it still works without room to keep it
  return answer;
}
const asUrl = async (file, type) => URL.createObjectURL(new Blob([await (await download(file)).arrayBuffer()], { type }));

// The letters it knows, by their number. 0 means there's no letter.
function lettersFrom(text) {
  const lines = text.split(/\r?\n/), start = lines.findIndex((line) => line.trim() === "character_dict:") + 1;
  const letters = lines.slice(start).filter((line) => line.startsWith("  - ")).map((line) => {
    const letter = line.slice(4);
    if (letter === "''''") return "'";
    return /^(['"]).+\1$/.test(letter) ? letter.slice(1, -1) : letter;
  });
  return ["", ...letters, " "];
}

// Downloads PaddleOCR and its model, which takes a while the first time.
async function load() {
  const [library, mjs, wasm, model, letters] = await Promise.all([
    asUrl(LIBRARY, "text/javascript"), asUrl(LOADER, "text/javascript"), asUrl(PROGRAM, "application/wasm"),
    saved(READER).then((answer) => answer.arrayBuffer()), saved(LETTERS).then((answer) => answer.text()),
  ]);
  const ort = await import(library);
  Object.assign(ort.env.wasm, { wasmPaths: { mjs, wasm }, numThreads: 1 });
  return { ort, session: await ort.InferenceSession.create(model), letters: lettersFrom(letters) };
}
const loaded = load();

// What the reader wants: 48 pixels high, black on white, at least 320 wide.
const TALL = 48, WIDE = 320;
// The game's letters lean and are narrow, and it reads them best straighter, wider and without much space around them.
// Like this it gets the first letter of all 74 names in the recordings, and of 57 of 60 in screenshots with Japanese ones.
// Tesseract gets 67 of the 74.
const SLANT = 0.2, STRETCH = 1.2, SIDE = 6, CUT = 3;  // CUT is the empty rows above and below the letters
// Turns a name from `readRows` into the picture the reader wants.
function prepare(name, repeat) {
  const small = new OffscreenCanvas(NAME.width, NAME.height), image = new ImageData(NAME.width, NAME.height);
  name.forEach((ink, i) => { image.data.fill(255 - ink * 255, i * 4, i * 4 + 3); image.data[i * 4 + 3] = 255; });
  small.getContext("2d").putImageData(image, 0, 0);
  const width = repeat || NAME.width, times = repeat ? 3 : 1;
  const straight = new OffscreenCanvas(Math.round(width * times * STRETCH) + SIDE * 2 + 8, NAME.height - CUT * 2), context = straight.getContext("2d");
  context.fillStyle = "#fff";
  context.fillRect(0, 0, straight.width, straight.height);
  context.imageSmoothingQuality = "high";
  context.setTransform(STRETCH, 0, SLANT * STRETCH, 1, SIDE - SLANT * STRETCH * 6, -CUT);
  for (let i = 0; i < times; i++) context.drawImage(small, 0, 0, width, NAME.height, i * width, 0, width, NAME.height);
  const across = Math.round((straight.width * TALL) / straight.height), large = new OffscreenCanvas(across, TALL), final = large.getContext("2d");
  final.imageSmoothingQuality = "high";
  final.drawImage(straight, 0, 0, across, TALL);
  const { data } = final.getImageData(0, 0, across, TALL), wide = Math.max(WIDE, across), size = wide * TALL;
  const values = new Float32Array(size * 3);
  for (let y = 0; y < TALL; y++) {
    for (let x = 0; x < across; x++) {
      const value = data[(y * across + x) * 4] / 127.5 - 1;
      for (let colour = 0; colour < 3; colour++) values[colour * size + y * wide + x] = value;
    }
  }
  return { values, wide };
}

// Reads a name. At each step along it the reader scores every letter, and the best one is kept. The same letter twice in a
// row is one letter, unless there's a gap (0) in between.
async function read(name, repeat) {
  const { ort, session, letters } = await loaded, { values, wide } = prepare(name, repeat);
  const input = new ort.Tensor("float32", values, [1, 3, TALL, wide]);
  const { data, dims: [, steps, count] } = Object.values(await session.run({ [session.inputNames[0]]: input }))[0];
  let text = "", last = 0;
  for (let step = 0; step < steps; step++) {
    let best = 0;
    for (let i = 1; i < count; i++) if (data[step * count + i] > data[step * count + best]) best = i;
    if (best && best !== last) text += letters[best];
    last = best;
  }
  return text.normalize("NFKC").trim();
}

// The game's Q can look like an A or a G to the readers, so it's told by its shape: a few blurred pixels, each from 0 to f.
// The two Qs in the recordings score over 0.95 against it, and every other letter under 0.86.
const Q_SHAPE = [
  "00000000000000000000",
  "00000000000000000000",
  "00000000000000000000",
  "00000000000000000000",
  "00000000000000000000",
  "00000000000000000000",
  "00000000004100000000",
  "00000001aff203ca0000",
  "0000006ffff6bfff8000",
  "000006fffffffffff000",
  "00004ffffffafffff000",
  "0000fffff9008ffff000",
  "000affffa0000ffff000",
  "000fffff00000ffff000",
  "007ffff80000afffb000",
  "00fffff00000ffff8000",
  "00ffffb00fffffff0000",
  "00ffffa0ffffffff0000",
  "00ffff90bfffffff3000",
  "00ffffe00cffffffc000",
  "00fffff82effffff3000",
  "00afffffffffffff3000",
  "000effffffff62df0000",
  "0004efffffe400060000",
  "00000367500000000000",
];
const LOOKS_LIKE_Q = 0.9;
const shape = new Float32Array(Q_SHAPE[0].length * NAME.height);
Q_SHAPE.forEach((row, y) => [...row].forEach((ink, x) => { shape[y * row.length + x] = parseInt(ink, 16) / 15; }));
const startsWithQ = (name) => alike(shape, firstLetter(name), Q_SHAPE[0].length) >= LOOKS_LIKE_Q;

// A blurred Z can be read as こ, so that's told by its shape too. A repeated name has more than one.
const withZ = (name, text) => (/^こ/.test(text) && isJoined(firstLetter(name)) ? text.replace(/^こ+/, (read) => "Z".repeat(read.length)) : text);

loaded.then(() => postMessage({ ready: true }), (error) => postMessage({ failed: String(error) }));
onmessage = async ({ data: { id, name, repeat } }) => {
  try {
    const text = withZ(name, await read(name, repeat));
    postMessage({ id, text: startsWithQ(name) ? "Q" + [...text].slice(1).join("") : text });
  } catch (error) {
    postMessage({ id, error: String(error) });
  }
};

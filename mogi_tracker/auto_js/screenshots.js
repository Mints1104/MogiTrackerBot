// A screenshot of every race's results, so players can show them to anyone who asks. They show other players' names, so they're
// only ever kept in this browser (in IndexedDB), and never sent.

const MOGIS_KEPT = 20;
const COLUMNS = 2, GAP = 8;  // for races with more than one picture

// Storage

let opening;
function open() {
  return opening ??= new Promise((resolve, reject) => {
    const request = indexedDB.open("auto-screenshots", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("races", { keyPath: "race" }).createIndex("mogi", "mogi");
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => { opening = undefined; reject(request.error); };
  });
}
// Runs `use(store)`, and gives the result of the request it returns once everything is saved.
async function withStore(mode, use) {
  const transaction = (await open()).transaction("races", mode), request = use(transaction.objectStore("races"));
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve(request?.result);
    transaction.onerror = transaction.onabort = () => reject(transaction.error);
  });
}

// Keeps a race's pictures, [{ caption, picture }], in place of any it already has. `race` and `mogi` are the bot's IDs for them.
export async function keepShots(mogi, race, pictures) {
  await withStore("readwrite", (store) => { store.put({ race, mogi, pictures }); });
  await removeOldMogis();
}
async function removeOldMogis() {
  await withStore("readwrite", (store) => {
    const mogis = new Set();
    // Newest first. Mogi IDs only go up.
    store.index("mogi").openKeyCursor(null, "prev").onsuccess = ({ target: { result: cursor } }) => {
      if (!cursor) return;
      mogis.add(cursor.key);
      if (mogis.size > MOGIS_KEPT) store.delete(cursor.primaryKey);
      cursor.continue();
    };
  });
}
// The pictures of each race in a mogi, as a Map from the race's ID.
export async function shotsOf(mogi) {
  const found = await withStore("readonly", (store) => store.index("mogi").getAll(mogi));
  return new Map(found.map(({ race, pictures }) => [race, pictures]));
}
export const removeShots = (race) => withStore("readwrite", (store) => { store.delete(race); });
export async function removeMogiShots(mogi) {
  for (const race of (await shotsOf(mogi)).keys()) await removeShots(race);
}

// What to keep from the pictures the worker took of a race: { result, places, list, final }. `places` are the ones on
// `result`, if they could be read. In 24p, `list` has the players who don't fit on it, and `final` is the scoreboard after race 12.
export function shotsFrom({ result, places = [], list = [], final }, { gamemode, place, ordinal }) {
  if (!result) return [];
  if (gamemode !== 24) return [{ caption: "", picture: result }];
  // It usually starts at 1st, unless the list was still scrolling. Then the player's row is at the bottom.
  const first = Math.min(...places), scrolling = places.length > 0 && first > 1;
  const [from, to] = scrolling ? [first, Math.max(...places)] : [1, place > 12 ? 12 : 13];
  const shots = [{ caption: `${ordinal(from)} to ${ordinal(to)}${place > to ? `, and ${ordinal(place)}` : ""}`, picture: result }];
  for (const { places: [first, last], picture } of list) shots.push({ caption: `${ordinal(first)} to ${ordinal(last)}`, picture });
  if (final) shots.push({ caption: "Final scoreboard", picture: final });
  return shots;
}

// Files

// A race's pictures side by side, as one.
async function joined(shots, type) {
  const images = await Promise.all(shots.map(({ picture }) => createImageBitmap(picture))), [{ width, height }] = images;
  const across = Math.min(COLUMNS, images.length), down = Math.ceil(images.length / COLUMNS);
  const canvas = new OffscreenCanvas(across * (width + GAP) - GAP, down * (height + GAP) - GAP), context = canvas.getContext("2d");
  images.forEach((image, i) => context.drawImage(image, (i % COLUMNS) * (width + GAP), Math.floor(i / COLUMNS) * (height + GAP)));
  return canvas.convertToBlob({ type, quality: 0.9 });
}

// Windows doesn't allow some characters in a file's name, like the one in Great ? Block Ruins.
export const fileName = (race, ordinal) => (
  `Race ${String(race.number).padStart(2, "0")} - ${race.name.replace(" → ", " to ")} - ${ordinal(race.placement)}`.replace(/[\\/:*?"<>|]/g, "").replace(/ +/g, " ")
);

const CRC_TABLE = Uint32Array.from({ length: 256 }, (_, n) => {
  for (let bit = 0; bit < 8; bit++) n = n & 1 ? (n >>> 1) ^ 0xedb88320 : n >>> 1;
  return n;
});
function checksum(bytes) {
  let crc = 0xffffffff;
  for (const byte of bytes) crc = (crc >>> 8) ^ CRC_TABLE[(crc ^ byte) & 255];
  return ~crc >>> 0;
}
// A ZIP of `files`, [{ name, bytes }], as parts for a Blob. They're stored as they are, because JPEGs don't get any smaller.
export function zipParts(files) {
  const parts = [], index = [];
  let at = 0;
  const numbers = (...fields) => {
    const view = new DataView(new ArrayBuffer(fields.reduce((sum, [size]) => sum + size, 0)));
    let offset = 0;
    for (const [size, value] of fields) {
      if (size === 2) view.setUint16(offset, value, true);
      else view.setUint32(offset, value, true);
      offset += size;
    }
    return new Uint8Array(view.buffer);
  };
  for (const { name, bytes } of files) {
    const text = new TextEncoder().encode(name);
    // Version, names in UTF-8, not compressed, 1 January 1980, then the sizes.
    const about = [[2, 20], [2, 0x800], [2, 0], [2, 0], [2, 0x21], [4, checksum(bytes)], [4, bytes.length], [4, bytes.length], [2, text.length], [2, 0]];
    const header = numbers([4, 0x04034b50], ...about);
    parts.push(header, text, bytes);
    index.push(numbers([4, 0x02014b50], [2, 20], ...about, [2, 0], [2, 0], [2, 0], [4, 0], [4, at]), text);
    at += header.length + text.length + bytes.length;
  }
  const size = index.reduce((sum, part) => sum + part.length, 0);
  return [...parts, ...index, numbers([4, 0x06054b50], [2, 0], [2, 0], [2, files.length], [2, files.length], [4, size], [4, at], [2, 0])];
}

function download(blob, name) {
  const link = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}
// Downloads every screenshot of a mogi. `mogi` is as the bot gives it, and `shots` as `shotsOf` does.
export async function downloadAll(mogi, shots, ordinal) {
  const files = [];
  for (const race of mogi.races) {
    for (const { caption, picture } of shots.get(race.id) ?? []) {
      const name = fileName(race, ordinal) + (caption ? ` (${caption})` : "");
      files.push({ name: name + ".jpg", bytes: new Uint8Array(await picture.arrayBuffer()) });
    }
  }
  download(new Blob(zipParts(files), { type: "application/zip" }), `Mogi ${mogi.id} screenshots.zip`);
}

// The window that shows a race's screenshot

// Gives a function that opens it: open(mogi, shots, race ID).
export function createViewer({ esc, ordinal }) {
  const dialog = document.createElement("dialog");
  dialog.className = "shots";
  dialog.setAttribute("aria-labelledby", "shots-title");
  document.body.append(dialog);
  let mogi, shots, races, at, urls = [];

  const forget = () => { urls.forEach((url) => URL.revokeObjectURL(url)); urls = []; };
  const pictures = () => shots.get(races[at].id);
  function draw() {
    forget();
    const race = races[at], focused = dialog.contains(document.activeElement) ? document.activeElement.dataset.shots : null;
    urls = pictures().map(({ picture }) => URL.createObjectURL(picture));
    dialog.innerHTML = `<div class="shots-top"><h2 id="shots-title">Race ${race.number}: ${esc(race.name)}, ${ordinal(race.placement)}</h2><button type="button" data-shots="close">Close</button></div>
      <div class="shots-pictures${urls.length > 1 ? " many" : ""}">${pictures().map(({ caption }, i) => `<figure>${caption ? `<figcaption>${esc(caption)}</figcaption>` : ""}<a href="${urls[i]}" target="_blank"><img src="${urls[i]}" alt="The race's results"></a></figure>`).join("")}</div>
      <div class="actions"><button type="button" class="save" data-shots="save">Save</button><button type="button" data-shots="copy">Copy</button><button type="button" data-shots="all">Download all</button><span class="status" role="status"></span>
        <span class="shots-move"><button type="button" data-shots="back"${at ? "" : " disabled"}>◀ Previous</button><button type="button" data-shots="next"${at < races.length - 1 ? "" : " disabled"}>Next ▶</button></span></div>
      <p class="shots-note">Your last ${MOGIS_KEPT} mogis are kept, in this browser only.</p>`;
    if (focused) dialog.querySelector(`[data-shots="${focused}"]:enabled`)?.focus();
  }
  const actions = {
    close: () => dialog.close(),
    back: () => { at--; draw(); },
    next: () => { at++; draw(); },
    save: async () => download(pictures().length > 1 ? await joined(pictures(), "image/jpeg") : pictures()[0].picture, fileName(races[at], ordinal) + ".jpg"),
    // The browser needs it to start straight from the click, so it's given the picture as a promise. It only takes PNGs.
    copy: async () => {
      await navigator.clipboard.write([new ClipboardItem({ "image/png": joined(pictures(), "image/png") })]);
      return "Copied ✓";
    },
    all: () => downloadAll(mogi, shots, ordinal),
  };
  dialog.addEventListener("click", async ({ target }) => {
    if (target === dialog) return dialog.close();  // outside of it
    const action = actions[target.closest("[data-shots]")?.dataset.shots], race = races[at];
    if (!action) return;
    let message;
    try {
      message = await action();
    } catch (error) {
      console.error(error);
      message = "That didn't work. Please try again.";
    }
    if (race === races[at] && message) dialog.querySelector(".status").textContent = message;
  });
  dialog.addEventListener("keydown", (event) => {
    if (event.key === "ArrowLeft" && at) actions.back();
    else if (event.key === "ArrowRight" && at < races.length - 1) actions.next();
  });
  dialog.addEventListener("close", () => { forget(); dialog.replaceChildren(); });

  return (ofMogi, itsShots, race) => {
    [mogi, shots] = [ofMogi, itsShots];
    races = mogi.races.filter(({ id }) => shots.has(id));
    at = Math.max(0, races.findIndex(({ id }) => id === race));
    if (!races.length) return;
    draw();
    dialog.showModal();
  };
}

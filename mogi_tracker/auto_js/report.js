// "Report a problem" on the Auto mode page: sends what the page read for a race, and pictures of it, to the admin page.

const PROBLEMS = { track: "Wrong track", place: "Wrong place", missed: "A race was missed", scores: "Scores are wrong", obs: "OBS won't connect", other: "Something else" };
// The server refuses bigger pictures.
const MOST_PICTURE_BYTES = 350000;

async function asBase64(blob) {
  if (!blob || blob.size > MOST_PICTURE_BYTES) return null;
  let text = "";
  for (const byte of new Uint8Array(await blob.arrayBuffer())) text += String.fromCharCode(byte);
  return btoa(text);
}

// `mogi` gives the mogi on the page, or null, and `facts` anything else worth knowing. `draw` draws this part again.
export function createReport({ api, esc, ordinal, mogi, facts, draw }) {
  // The pictures of the latest race, { map, result, places, list, final }, and what was read for each race in the mogi, by its number.
  let photos = {}, finished = false, reads = new Map(), readsMogi = null;
  // What's being written: { problem, race, note, sending, failed }. `race` is a number, or "" for the latest race.
  let form = null, sent = false;

  function onPhoto(kind, picture, places) {
    if (kind === "map") [photos, finished] = [{}, false];
    photos[kind] = picture;
    if (kind === "result") photos.places = places;
  }
  // The result is on screen. Its picture follows.
  function onFinish() {
    if (finished) photos = {};  // the map wasn't seen
    finished = true;
  }
  function onSaved(race, saved) {
    if (saved.id !== readsMogi) reads = new Map();
    readsMogi = saved.id;
    reads.set(saved.races.length, race);
  }

  function open() {
    form = { problem: "track", race: String(mogi()?.races.at(-1)?.number ?? ""), note: "", sending: false, failed: "" };
    sent = false;
    draw();
  }
  function close() {
    form = null;
    sent = false;
    draw();
  }
  // The Send button. Sends the pictures of the race that was picked, or the latest ones.
  async function send() {
    const report = form, found = mogi(), number = Number(report.race) || null;
    const read = number && found?.id === readsMogi ? reads.get(number) : null;
    const pictures = number ? read?.photos : photos;
    Object.assign(report, { sending: true, failed: "" });
    draw();
    try {
      const details = {
        ...facts(), browser: navigator.userAgent, mogi: found && { id: found.id, gamemode: found.gamemode, races: found.races.length },
        saved: found?.races.find((race) => race.number === number) ?? null, read: read ? { track: read.track, place: read.place } : null,
      };
      const [map, result] = await Promise.all([asBase64(pictures?.map), asBase64(pictures?.result)]);
      await api("auto/report", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ problem: report.problem, note: report.note.trim(), race: number, details: JSON.stringify(details), map, result }),
      });
      if (form === report) [form, sent] = [null, true];
    } catch (error) {
      console.error(error);
      Object.assign(report, { sending: false, failed: error.message === "HTTP 429" ? "That's a lot of reports for one day. Try again tomorrow." : "Couldn't send it. Please try again." });
    }
    draw();
  }

  function html() {
    if (sent) return `<div class="panel strip" role="status"><b><span class="ok">●</span> Report sent, thanks!</b><span class="status">If a race is wrong, you can fix it with Edit.</span><button data-auto-do="report-close">OK</button></div>`;
    if (!form) return "";
    const off = form.sending ? " disabled" : "", option = (value, name, chosen) => `<option value="${esc(value)}"${value === chosen ? " selected" : ""}>${esc(name)}</option>`;
    const races = [...(mogi()?.races ?? [])].reverse().map((race) => option(String(race.number), `Race ${race.number}: ${race.name}, ${ordinal(race.placement)}`, form.race));
    return `<form class="panel" data-report><h2>What went wrong?</h2>
      <div class="fix"><select name="problem" aria-label="What went wrong"${off}>${Object.entries(PROBLEMS).map(([value, name]) => option(value, name, form.problem)).join("")}</select>
      <select name="race" aria-label="Which race"${off}>${races.join("")}${option("", races.length ? "A race that isn't listed" : "The latest race", form.race)}</select></div>
      <textarea name="note" rows="2" maxlength="500" placeholder="What should it have been? (optional)" aria-label="What should it have been?"${off}>${esc(form.note)}</textarea>
      <p class="status">This sends the race's details and a picture of it.</p>${form.failed ? `<p class="bad" role="alert">${esc(form.failed)}</p>` : ""}
      <div class="actions"><button class="save"${off}>${form.sending ? "Sending..." : "Send report"}</button><button type="button" data-auto-do="report-close"${off}>Cancel</button></div></form>`;
  }

  document.addEventListener("input", (event) => {
    if (form && event.target.closest("form[data-report]")) form[event.target.name] = event.target.value;
  });
  document.addEventListener("submit", (event) => {
    if (!event.target.closest("form[data-report]")) return;
    event.preventDefault();
    if (form && !form.sending) send();
  });

  return { html, open, close, onPhoto, onFinish, onSaved, photos: () => photos };
}

from __future__ import annotations

# The page behind /overlay/<token>/customise. It previews the real overlay page (?preview) in an
# iframe, sending it the current choices as they change; Save sends them to the bot, and the overlay
# in OBS picks them up on its next poll.
CUSTOMISE_PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Customise your overlay</title>
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; background: #16181c; color: #f2f3f5; line-height: 1.4;
    font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
  }
  main { max-width: 1200px; margin: 0 auto; padding: 24px 16px 40px; }
  h1 { margin: 0 0 16px; font-size: 24px; }
  .stage { overflow-x: auto; border-radius: 12px; background: #5d9e58; }
  iframe { display: block; width: 100%; min-width: 900px; height: auto; aspect-ratio: 1920 / 200; margin-top: 70px; border: 0; }
  .stage.compact #preview { aspect-ratio: 1920 / 280; margin-top: 0; }
  #teams-preview { width: 320px; min-width: 0; aspect-ratio: 420 / 450; margin: 16px 16px 0; }
  #teams-preview[hidden] { display: none; }
  .note { margin: 8px 0 0; padding-bottom: 12px; border-bottom: 1px solid #30343b; color: #a7abb3; font-size: 14px; }
  .controls { max-width: 640px; margin: 16px auto 0; }
  fieldset { margin: 0; padding: 0; border: 0; min-width: 0; }
  .row {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 16px;
    min-height: 60px; padding: 8px 0; border-bottom: 1px solid #30343b;
  }
  .choices { display: flex; flex-wrap: wrap; gap: 8px; }
  .choices label {
    position: relative; padding: 8px 14px; border: 1px solid #4a4e57; border-radius: 8px; cursor: pointer;
  }
  .choices input { position: absolute; opacity: 0; }
  .choices label:has(input:checked) { border-color: #8ab4ff; background: #26395c; }
  .choices label:has(input:focus-visible), button:focus-visible { outline: 3px solid #8ab4ff; outline-offset: 2px; }
  input[type=range] { width: 220px; accent-color: #8ab4ff; }
  input[type=checkbox] { width: 24px; height: 24px; accent-color: #8ab4ff; }
  .slider { display: flex; align-items: center; gap: 12px; }
  output { min-width: 48px; text-align: right; font-variant-numeric: tabular-nums; }
  .actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 20px; }
  button {
    padding: 10px 18px; border: 1px solid #4a4e57; border-radius: 8px;
    background: transparent; color: inherit; font: inherit; cursor: pointer;
  }
  #save { background: #8ab4ff; border-color: #8ab4ff; color: #10203d; font-weight: 600; }
  fieldset:disabled { opacity: 0.5; }
  #status { min-height: 24px; margin: 12px 0 0; color: #c9ccd1; }
  .hint { margin: 12px 0 0; color: #a7abb3; font-size: 14px; }
  #copy, .link { padding: 0; border: 0; border-radius: 2px; color: #8ab4ff; text-decoration: underline; }
  #status.error { color: #ff9a9a; }
</style>
</head>
<body>
<main>
  <h1>Customise your overlay</h1>
  <div class="stage" id="stage"><iframe id="teams-preview" title="Team scores preview" hidden></iframe><iframe id="preview" title="Overlay preview"></iframe></div>
  <div class="controls">
    <div class="row" role="radiogroup" aria-labelledby="backdrop-label">
      <span id="backdrop-label">Preview background</span>
      <div class="choices">
        <label><input type="radio" name="backdrop" value="#5d9e58" autocomplete="off" checked>Grass</label>
        <label><input type="radio" name="backdrop" value="#dce9f2" autocomplete="off">Snow</label>
        <label><input type="radio" name="backdrop" value="#1b1d2b" autocomplete="off">Night</label>
      </div>
    </div>
    <fieldset id="settings" disabled>
      <div class="row" role="radiogroup" aria-labelledby="style-label">
        <span id="style-label">Style</span>
        <div class="choices">
          <label><input type="radio" name="style" value="classic" autocomplete="off" checked>Classic</label>
          <label><input type="radio" name="style" value="hud" autocomplete="off">In-game HUD</label>
        </div>
      </div>
      <div class="row">
        <label for="opacity">Background opacity</label>
        <div class="slider">
          <input type="range" id="opacity" min="0" max="100" step="1" value="82" autocomplete="off">
          <output id="opacity-value" for="opacity">82%</output>
        </div>
      </div>
      <label class="row">
        <span>Show points per race</span>
        <input type="checkbox" id="points" autocomplete="off" checked>
      </label>
      <div id="teams-row" hidden>
        <div class="row" role="radiogroup" aria-labelledby="teams-label">
          <span id="teams-label">Team scores (12p, from Auto mode)</span>
          <div class="choices">
            <label><input type="radio" name="teams" value="off" autocomplete="off" checked>Off</label>
            <label><input type="radio" name="teams" value="compact" autocomplete="off">Compact</label>
            <label><input type="radio" name="teams" value="full" autocomplete="off">Full</label>
          </div>
        </div>
        <p class="note" id="compact-note" hidden>Compact needs a taller source. In OBS, set the browser source to 1920 × 280 (2560 × 374 for 1440p) and keep its bottom edge where it was.</p>
        <p class="note" id="full-note" hidden>Full goes in its own browser source, so you can put it anywhere. Add one that's 420 × 450 with <button type="button" class="link" id="copy-teams">this link</button>, which ends in ?teams. <span id="copy-teams-status" role="status"></span></p>
      </div>
      <div class="actions">
        <button type="button" id="save">Save</button>
        <button type="button" id="reset">Reset to defaults</button>
      </div>
    </fieldset>
    <p id="status" role="status">Loading your settings…</p>
    <p class="hint">OBS not changing? Refresh the browser source, and remove anything after the ? in its URL.<br>
      Or simply <button type="button" id="copy">copy link</button> and replace! <span id="copy-status" role="status"></span></p>
  </div>
</main>
<script>
const DEFAULTS = { style: "classic", opacity: null, show_points: true, teams: "off" };
const STYLE_OPACITY = { classic: 82, hud: 68 };
const DEAD_LINK = "This link no longer works. Run /overlay in Discord for a new one.";
const overlayPath = location.pathname.replace(/\/customise\/?$/, "");
const byId = (id) => document.getElementById(id);
const preview = byId("preview"), teamsPreview = byId("teams-preview");
let look = { ...DEFAULTS };

function showStatus(text, isError = false) {
  byId("status").textContent = text;
  byId("status").classList.toggle("error", isError);
}

// Sets every control from `look`. A null opacity means the style's own default.
function showLook() {
  document.querySelector(`input[name=style][value=${look.style}]`).checked = true;
  byId("opacity").value = look.opacity === null ? STYLE_OPACITY[look.style] : look.opacity;
  byId("opacity-value").textContent = byId("opacity").value + "%";
  byId("points").checked = look.show_points;
  document.querySelector(`input[name=teams][value=${look.teams}]`).checked = true;
  byId("compact-note").hidden = look.teams !== "compact";
  byId("full-note").hidden = teamsPreview.hidden = look.teams !== "full";
  byId("stage").classList.toggle("compact", look.teams === "compact");
  sendLook();
}

function sendLook() {
  for (const frame of [preview, teamsPreview]) frame.contentWindow.postMessage(look, location.origin);
}

function change(changes) {
  look = { ...look, ...changes };
  showLook();
  showStatus("Unsaved changes");
}

for (const input of document.querySelectorAll("input[name=style]")) {
  input.addEventListener("change", () => change({ style: input.value }));
}
for (const input of document.querySelectorAll("input[name=teams]")) {
  input.addEventListener("change", () => change({ teams: input.value }));
}
byId("opacity").addEventListener("input", (event) => change({ opacity: Number(event.target.value) }));
byId("points").addEventListener("change", (event) => change({ show_points: event.target.checked }));
byId("reset").addEventListener("click", () => change(DEFAULTS));
for (const input of document.querySelectorAll("input[name=backdrop]")) {
  input.addEventListener("change", () => { byId("stage").style.background = input.value; });
}

byId("save").addEventListener("click", async () => {
  const sent = look;
  byId("save").disabled = true;
  showStatus("Saving…");
  try {
    const response = await fetch(overlayPath + "/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(sent),
    });
    if (response.status === 404) showStatus(DEAD_LINK, true);
    else if (!response.ok) showStatus("Couldn't save. Try again.", true);
    // A control may have moved while this was saving.
    else showStatus(look === sent ? "Saved. OBS updates in a couple of seconds." : "Unsaved changes");
  } catch (error) {
    showStatus("Couldn't save. Try again.", true);
  }
  byId("save").disabled = false;
});

async function copyText(text) {
  // Browsers only offer navigator.clipboard over https or on localhost, and the bot is served over http.
  if (navigator.clipboard) return navigator.clipboard.writeText(text);
  const box = document.createElement("textarea");
  box.value = text;
  box.readOnly = true;
  box.style.cssText = "position: fixed; top: 0; opacity: 0";
  document.body.append(box);
  box.select();
  const copied = document.execCommand("copy");
  box.remove();
  byId("copy").focus();
  if (!copied) throw new Error("copy failed");
}

byId("copy").addEventListener("click", async () => {
  try {
    await copyText(location.origin + overlayPath);
    byId("copy-status").textContent = "Copied. Paste it as the URL in OBS.";
  } catch (error) {
    byId("copy-status").textContent = "Couldn't copy. Run /overlay in Discord to get the link.";
  }
});

byId("copy-teams").addEventListener("click", async () => {
  try {
    await copyText(location.origin + overlayPath + "?teams");
    byId("copy-teams-status").textContent = "Copied.";
  } catch (error) {
    byId("copy-teams-status").textContent = "Couldn't copy. Add ?teams to the end of your overlay link.";
  }
});

async function load() {
  try {
    const response = await fetch(overlayPath + "/state.json", { cache: "no-store" });
    if (response.status === 404) return showStatus(DEAD_LINK, true);
    if (!response.ok) throw new Error("status " + response.status);
    const state = await response.json();
    look = state.settings;
    byId("teams-row").hidden = !state.can_show_teams;
    showLook();
    byId("settings").disabled = false;
    showStatus("");
  } catch (error) {
    showStatus("Couldn't load your settings. Refresh to try again.", true);
  }
}

addEventListener("message", (event) => {
  if (event.origin === location.origin && event.data === "overlay-ready") {
    sendLook();
  }
});
preview.src = overlayPath + "?preview";
teamsPreview.src = overlayPath + "?preview&teams";
load();
</script>
</body>
</html>
"""

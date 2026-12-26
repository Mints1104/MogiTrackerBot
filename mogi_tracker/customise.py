"""The page where users change how their overlay looks."""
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
  .stage.taller #preview { aspect-ratio: 1920 / 280; margin-top: 0; }
  #teams-preview { width: 280px; min-width: 0; aspect-ratio: 280 / 300; margin: 16px 16px 0; }
  #teams-preview[hidden] { display: none; }
  .controls { max-width: 640px; margin: 16px auto 0; }
  fieldset { margin: 0; padding: 0; border: 0; min-width: 0; }
  .row {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 16px;
    min-height: 60px; padding: 8px 0; border-bottom: 1px solid #30343b;
  }
  .row[hidden] { display: none; }
  .row small { display: block; color: #a7abb3; font-size: 14px; }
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
  .links { margin-top: 16px; padding: 16px 18px 4px; border: 1px solid #30343b; border-radius: 12px; background: #1d2026; }
  .links h2 { margin: 0 0 12px; font-size: 18px; }
  .link-row {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 16px;
    padding: 14px 0; border-top: 1px solid #30343b; color: #a7abb3; font-size: 14px;
  }
  .link-row[hidden] { display: none; }
  .link-row h3 { margin: 0; color: #f2f3f5; font-size: 16px; }
  .link-row b { color: #f2f3f5; }
  .link-row p { margin: 0; }
  .link-row button { min-width: 120px; border-color: #8ab4ff; color: #8ab4ff; font-size: 16px; }
  .links .tip { margin: 0; padding: 12px 0; border-top: 1px solid #30343b; color: #a7abb3; font-size: 14px; }
  #copy-status { color: #c9ccd1; }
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
          <span id="teams-label">Team scores (from Auto mode)</span>
          <div class="choices">
            <label><input type="radio" name="teams" value="off" autocomplete="off" checked>Off</label>
            <label><input type="radio" name="teams" value="horizontal" autocomplete="off"><span>Horizontal</span></label>
            <label><input type="radio" name="teams" value="vertical" autocomplete="off"><span>Vertical</span></label>
          </div>
        </div>
        <label class="row" id="compact-row" hidden>
          <span>Compact team scores<small>Your team, and one other team at a time</small></span>
          <input type="checkbox" id="compact" autocomplete="off">
        </label>
      </div>
      <div class="actions">
        <button type="button" id="save">Save</button>
        <button type="button" id="reset">Reset to defaults</button>
      </div>
    </fieldset>
    <p id="status" role="status">Loading your settings…</p>
    <section class="links" aria-labelledby="links-label">
      <h2 id="links-label">OBS links</h2>
      <div class="link-row">
        <div>
          <h3>Race bar</h3>
          <p id="bar-size"><b>1920 × 200</b> (1440p: 2560 × 267)</p>
          <p id="taller-size" hidden><b>1920 × 280</b> (1440p: 2560 × 374)<br>Taller than before, so resize it in OBS</p>
        </div>
        <button type="button" id="copy" aria-label="Copy race bar link">Copy link</button>
      </div>
      <div class="link-row" id="teams-link" hidden>
        <div>
          <h3>Team table</h3>
          <p><b>280 × 300</b> (1440p: 373 × 400)<span id="scroll-note"><br>It shrinks to fit 6 teams, and scrolls if there are more</span><br>Add this as a new browser source</p>
        </div>
        <button type="button" id="copy-teams" aria-label="Copy team table link">Copy link</button>
      </div>
      <p class="tip">Not updating? Refresh the source in OBS. <span id="copy-status" role="status"></span></p>
    </section>
  </div>
</main>
<script>
const DEFAULTS = { style: "classic", opacity: null, show_points: true, teams: "off" };
// How team scores are saved, as [normal, compact].
const TEAM_STYLES = { off: ["off", "off"], horizontal: ["row", "compact"], vertical: ["full", "full_compact"] };
// Everyone but admins keeps the old choices, Compact and Full, while the new ones are being tried out.
let newTeamStyles = true;
function useOldTeamStyles() {
  newTeamStyles = false;
  TEAM_STYLES.horizontal = ["compact", "compact"];
  TEAM_STYLES.vertical = ["full", "full"];
  for (const [name, label] of [["horizontal", "Compact"], ["vertical", "Full"]]) {
    document.querySelector(`input[name=teams][value=${name}] + span`).textContent = label;
  }
}
const STYLE_OPACITY = { classic: 82, hud: 68 };
const DEAD_LINK = "This link no longer works. Run /overlay in Discord for a new one.";
const overlayPath = location.pathname.replace(/\/customise\/?$/, "");
const byId = (id) => document.getElementById(id);
const preview = byId("preview"), teamsPreview = byId("teams-preview");
let look = { ...DEFAULTS }, saved = look;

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
  const direction = Object.keys(TEAM_STYLES).find((name) => TEAM_STYLES[name].includes(look.teams));
  document.querySelector(`input[name=teams][value=${direction}]`).checked = true;
  // Off keeps the switch as it was, for when they're turned on again.
  if (direction !== "off") byId("compact").checked = look.teams.endsWith("compact");
  byId("compact-row").hidden = direction === "off" || !newTeamStyles;
  byId("scroll-note").hidden = look.teams === "full_compact";
  // Horizontal sits above the race bar, in the same source.
  const taller = direction === "horizontal";
  byId("bar-size").hidden = taller;
  byId("taller-size").hidden = !taller;
  byId("teams-link").hidden = teamsPreview.hidden = direction !== "vertical";
  byId("stage").classList.toggle("taller", taller);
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

function changeTeams() {
  change({ teams: TEAM_STYLES[document.querySelector("input[name=teams]:checked").value][Number(byId("compact").checked)] });
}

for (const input of document.querySelectorAll("input[name=style]")) {
  input.addEventListener("change", () => change({ style: input.value }));
}
for (const input of document.querySelectorAll("input[name=teams]")) {
  input.addEventListener("change", changeTeams);
}
byId("compact").addEventListener("change", changeTeams);
byId("opacity").addEventListener("input", (event) => change({ opacity: Number(event.target.value) }));
byId("points").addEventListener("change", (event) => change({ show_points: event.target.checked }));
byId("reset").addEventListener("click", () => change(DEFAULTS));
for (const input of document.querySelectorAll("input[name=backdrop]")) {
  input.addEventListener("change", () => { byId("stage").style.background = input.value; });
}

async function save() {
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
    else {
      saved = sent;
      // A control may have moved while this was saving.
      showStatus(look === sent ? "Saved. OBS updates in a couple of seconds." : "Unsaved changes");
    }
  } catch (error) {
    showStatus("Couldn't save. Try again.", true);
  }
  byId("save").disabled = false;
}
byId("save").addEventListener("click", save);

async function copyText(text, button) {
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
  button.focus();
  if (!copied) throw new Error("copy failed");
}

function setUpCopy(button, ending) {
  let timer;
  button.addEventListener("click", async () => {
    try {
      await copyText(location.origin + overlayPath + ending, button);
      byId("copy-status").textContent = "";
      button.textContent = "Copied";
      clearTimeout(timer);
      timer = setTimeout(() => { button.textContent = "Copy link"; }, 2000);
    } catch (error) {
      byId("copy-status").textContent = `Couldn't copy. Run /overlay in Discord to get the link${ending && `, then add ${ending} to the end`}.`;
    }
    // Someone adding the link to OBS expects it to look like the preview.
    if (look !== saved && !byId("save").disabled) await save();
  });
}
setUpCopy(byId("copy"), "");
setUpCopy(byId("copy-teams"), "?teams");

async function load() {
  try {
    const response = await fetch(overlayPath + "/state.json", { cache: "no-store" });
    if (response.status === 404) return showStatus(DEAD_LINK, true);
    if (!response.ok) throw new Error("status " + response.status);
    const state = await response.json();
    look = saved = state.settings;
    byId("teams-row").hidden = !state.can_show_teams;
    if (!state.new_team_styles) useOldTeamStyles();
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

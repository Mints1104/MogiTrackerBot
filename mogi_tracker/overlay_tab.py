"""CSS and JS for the dashboard's Overlay tab, which changes the same settings as the customise page (customise.py).

dashboard_page.py puts both into its page. The tab asks `/dashboard/api/overlay` for the user's own overlay link, then loads and
saves the settings through that link, like the customise page does. The link is secret, so the tab never shows it as text."""

OVERLAY_TAB_CSS = """
.ov-stage { position: relative; border-radius: 12px; background: #5d9e58; overflow: hidden; }
.ov-stage .scroll { overflow-x: auto; }
/* The overlay's page is light, and a dark page would give it a white background instead of a see-through one. */
.ov-stage iframe { display: block; border: 0; color-scheme: light; }
.ov-stage .race-bar { width: 100%; min-width: 760px; aspect-ratio: 1920 / 200; margin-top: 64px; }
.ov-stage.horizontal .race-bar { aspect-ratio: 1920 / 280; margin-top: 44px; }
.ov-stage.vertical .race-bar { margin-top: 18px; }
.ov-stage .teams { width: 250px; aspect-ratio: 280 / 300; margin: 16px 0 0 16px; }
.ov-backdrop { position: absolute; top: 12px; right: 12px; z-index: 1; display: flex; gap: 8px; align-items: center; padding: 6px 10px; border-radius: 999px; background: rgba(18, 19, 22, .72); font-size: 13px; }
.ov-backdrop input { appearance: none; width: 20px; height: 20px; margin: 0; border: 2px solid transparent; border-radius: 50%; box-shadow: 0 0 0 1px rgba(255, 255, 255, .35); cursor: pointer; }
.ov-backdrop input:checked { border-color: #fff; }
.ov-panels { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); gap: 12px; margin-top: 12px; align-items: start; }
.ov-panels fieldset { margin: 0; padding: 0; border: 0; min-width: 0; }
.ov-row { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px 16px; min-height: 54px; padding: 8px 0; border-bottom: 1px solid var(--line); }
.ov-row small, .ov-link small { display: block; color: var(--muted); font-size: 13px; }
.ov-row .seg { background: var(--ground); font-size: 14px; }
.ov-row .seg label { position: relative; padding: 5px 14px; border-radius: 6px; color: var(--muted); cursor: pointer; }
.ov-row .seg input { position: absolute; opacity: 0; }
.ov-row .seg label:has(:checked) { background: var(--line); color: var(--text); }
.ov-row .seg label:has(:focus-visible) { outline: 2px solid var(--text); outline-offset: 2px; }
.ov-row .switch { appearance: none; position: relative; flex: none; width: 42px; height: 24px; margin: 0; border-radius: 12px; background: var(--line); cursor: pointer; }
.ov-row .switch::after { content: ""; position: absolute; top: 3px; left: 3px; width: 18px; height: 18px; border-radius: 50%; background: #fff; }
.ov-row .switch:checked { background: var(--accent); }
.ov-row .switch:checked::after { left: 21px; }
.ov-slider { display: flex; align-items: center; gap: 12px; }
.ov-slider input { width: 180px; accent-color: var(--accent); }
.ov-slider output { min-width: 40px; text-align: right; font-variant-numeric: tabular-nums; }
.ov-link { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 12px 0; border-bottom: 1px solid var(--line); }
.ov-link b { font-weight: 600; }
.ov-link button { min-width: 96px; background: var(--line); border: 0; border-radius: 8px; padding: 7px 14px; white-space: nowrap; cursor: pointer; }
.ov-note { margin: 12px 0 0; color: var(--muted); font-size: 13px; }
.ov-note.wrong { color: var(--bad); }
@media (max-width: 760px) {
  .ov-panels { grid-template-columns: 1fr; }
  .ov-stage .teams { width: 210px; }
  .ov-slider input { width: 110px; }
}
"""

OVERLAY_TAB_JS = r"""
// The Overlay tab. Settings that aren't saved yet are kept while other tabs are open.
const overlayTab = (() => {
  const DEFAULTS = { style: "classic", opacity: null, show_points: true, teams: "off" }, STYLE_OPACITY = { classic: 82, hud: 68 };
  const BACKDROPS = [["#5d9e58", "Grass"], ["#dce9f2", "Snow"], ["#1b1d2b", "Night"]];
  let path = "", look = null, saved = null, backdrop = BACKDROPS[0][0], showTeams = false;
  // How team scores are saved: [value, label, saved as, saved as with Compact on].
  const TEAM_STYLES = [["off", "Off", "off", "off"], ["horizontal", "Horizontal", "row", "compact"], ["vertical", "Vertical", "full", "full_compact"]];
  const part = (name) => document.querySelector(`[data-ov="${name}"]`);

  async function html() {
    ({ path } = await api("overlay"));
    const response = await fetch(path + "/state.json", { cache: "no-store" });
    if (!response.ok) throw new Error("HTTP " + response.status);
    const current = await response.json();
    if (look === saved) look = saved = current.settings;
    showTeams = current.can_show_teams;
    const choices = (name, list) => `<div class="seg">${list.map(([value, label]) => `<label><input type="radio" name="ov-${name}" value="${value}" autocomplete="off">${label}</label>`).join("")}</div>`;
    return `<div class="ov-stage" data-ov="stage">
        <div class="ov-backdrop" role="radiogroup" aria-label="Preview background">Background ${BACKDROPS.map(([colour, name]) => `<input type="radio" name="ov-backdrop" value="${colour}" style="background:${colour}" aria-label="${name}" title="${name}" autocomplete="off">`).join("")}</div>
        <iframe class="teams" data-ov="teams-preview" title="Team scores preview" src="${esc(path)}?preview&amp;teams"></iframe>
        <div class="scroll"><iframe class="race-bar" data-ov="preview" title="Overlay preview" src="${esc(path)}?preview"></iframe></div>
      </div>
      <div class="ov-panels">
        <div class="panel"><h2>Look</h2><fieldset>
          <div class="ov-row" role="radiogroup" aria-label="Style"><span>Style</span>${choices("style", [["classic", "Classic"], ["hud", "In-game HUD"]])}</div>
          <div class="ov-row"><label for="ov-opacity">Background opacity</label><div class="ov-slider"><input type="range" id="ov-opacity" min="0" max="100" autocomplete="off"><output for="ov-opacity" data-ov="opacity"></output></div></div>
          <label class="ov-row"><span>Points per race</span><input type="checkbox" class="switch" id="ov-points" autocomplete="off"></label>
          ${showTeams ? `<div class="ov-row" role="radiogroup" aria-label="Team scores"><span>Team scores<small>From Auto mode</small></span>${choices("teams", TEAM_STYLES)}</div>
          <label class="ov-row" data-ov="compact-row"><span>Compact team scores<small data-ov="compact-note"></small></span><input type="checkbox" class="switch" id="ov-compact" autocomplete="off"></label>` : ""}
          <div class="actions"><button type="button" class="save" data-ov="save">Save</button><button type="button" data-ov="reset">Reset to defaults</button></div>
        </fieldset><p class="ov-note" data-ov="status" role="status"></p></div>
        <div class="panel"><h2>Add to OBS</h2>
          <div class="ov-link"><div><b>Race bar</b><small>1920 × 280 (1440p: 2560 × 374)<span data-ov="taller-note"><br>If yours is shorter, change it in OBS</span></small></div><button type="button" data-copy="" aria-label="Copy race bar link">Copy link</button></div>
          <div class="ov-link" data-ov="teams-link"><div><b>Team scores</b><small>280 × 300 (1440p: 373 × 400)<br>Add as a second browser source</small></div><button type="button" data-copy="?teams" aria-label="Copy team scores link">Copy link</button></div>
          <p class="ov-note">Your links are private, so don't share them or show them on stream.</p>
          <p class="ov-note" data-ov="copy-status" role="status"></p>
        </div>
      </div>`;
  }

  function showStatus(text, wrong = false) {
    const status = part("status");
    if (!status) return;  // another tab was opened while it was saving
    status.textContent = text;
    status.classList.toggle("wrong", wrong);
  }
  const send = () => { for (const name of ["preview", "teams-preview"]) part(name)?.contentWindow.postMessage(look, location.origin); };
  const direction = () => TEAM_STYLES.find((style) => style.includes(look.teams, 2))[0];
  // Sets every control from `look`. A null opacity means the style's own default.
  function show() {
    const teams = showTeams ? direction() : "off", compact = $("ov-compact");
    document.querySelector(`[name=ov-style][value=${look.style}]`).checked = true;
    $("ov-opacity").value = look.opacity ?? STYLE_OPACITY[look.style];
    part("opacity").textContent = $("ov-opacity").value + "%";
    $("ov-points").checked = look.show_points;
    if (compact) {
      document.querySelector(`[name=ov-teams][value=${teams}]`).checked = true;
      // Off keeps the switch as it was, for when they're turned on again.
      if (teams !== "off") compact.checked = look.teams.endsWith("compact");
      part("compact-row").hidden = teams === "off";
      part("compact-note").textContent = teams === "vertical" ? "A thinner list, without the points gaps" : "Your team, and one other team at a time";
    }
    // Horizontal sits above the race bar, in the same source. The recommended height used to be 200, which has no room for it.
    part("taller-note").hidden = teams !== "horizontal";
    part("teams-link").hidden = part("teams-preview").hidden = teams !== "vertical";
    for (const name of ["horizontal", "vertical"]) part("stage").classList.toggle(name, teams === name);
    send();
  }
  function change(changes) {
    look = { ...look, ...changes };
    show();
    showStatus("Unsaved changes");
  }
  async function save() {
    const sent = look, button = part("save");
    button.disabled = true;
    showStatus("Saving…");
    try {
      const response = await fetch(path + "/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(sent) });
      if (response.status === 404) showStatus("You've made a new link since you opened this page. Refresh it to carry on.", true);
      else if (!response.ok) throw new Error("HTTP " + response.status);
      else {
        saved = sent;
        // A control may have moved while this was saving.
        showStatus(look === sent ? "Saved. OBS updates in a couple of seconds." : "Unsaved changes");
      }
    } catch (error) {
      showStatus("Couldn't save. Try again.", true);
    }
    button.disabled = false;
  }
  async function copy(button) {
    try {
      await navigator.clipboard.writeText(location.origin + path + button.dataset.copy);
      part("copy-status").textContent = "";
      button.textContent = "Copied";
      setTimeout(() => { button.textContent = "Copy link"; }, 2000);
    } catch (error) {
      part("copy-status").textContent = "Couldn't copy. Run /overlay in Discord to get your link.";
    }
    // Someone adding the link to OBS expects it to look like the preview.
    if (look !== saved && !part("save").disabled) await save();
  }

  function drawn() {
    if (!part("stage")) return;  // it couldn't load
    document.querySelector(`[name=ov-backdrop][value="${backdrop}"]`).checked = true;
    part("stage").style.background = backdrop;
    show();
    if (look !== saved) showStatus("Unsaved changes");
  }
  $("content").addEventListener("input", ({ target }) => {
    if (target.name === "ov-backdrop") part("stage").style.background = backdrop = target.value;
    else if (target.name === "ov-style") change({ style: target.value });
    else if (target.id === "ov-opacity") change({ opacity: Number(target.value) });
    else if (target.id === "ov-points") change({ show_points: target.checked });
    else if (target.name === "ov-teams" || target.id === "ov-compact") {
      const chosen = document.querySelector("[name=ov-teams]:checked").value;
      change({ teams: TEAM_STYLES.find(([value]) => value === chosen)[$("ov-compact").checked ? 3 : 2] });
    }
  });
  $("content").addEventListener("click", ({ target }) => {
    if (target.dataset.ov === "save") save();
    else if (target.dataset.ov === "reset") change(DEFAULTS);
    else if (target.dataset.copy !== undefined) copy(target);
  });
  addEventListener("message", (event) => {
    if (event.origin === location.origin && event.data === "overlay-ready" && look) send();
  });
  return { html, drawn };
})();
"""

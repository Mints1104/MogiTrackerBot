"""The admin page (/dashboard/admin): activity, command usage, tracks, users and servers across everyone. It loads
its data from /dashboard/api/admin, which only answers the accounts in ADMIN_USER_IDS."""

ADMIN_PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Mogi Tracker admin</title>
<link rel="icon" href="data:,">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Barlow+Semi+Condensed:wght@600&family=Barlow:wght@400;600&display=swap" rel="stylesheet">
<style>
:root { color-scheme: dark; --bg: #1b1e25; --panel: #242832; --line: #343944; --text: #eef0f4; --muted: #a4abb8;
  --accent: #5865f2; --error: #f87171; --bar: #5865f2; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text); font: 400 15px/1.5 Barlow, "Segoe UI", sans-serif; }
main { max-width: 1080px; margin: 0 auto; padding: 28px 16px 48px; }
header, .bar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
h1, h2 { margin: 0; font-family: "Barlow Semi Condensed", "Arial Narrow", sans-serif; font-weight: 600; }
h1 { font-size: 32px; line-height: 1.2; }
h2 { font-size: 20px; }
.back { display: inline-block; margin-bottom: 14px; color: var(--muted); text-decoration: none; }
.back:hover { color: var(--text); }
header > div, .bar h2 { margin-right: auto; }
#status { margin: 2px 0 0; color: var(--muted); min-height: 1.45em; }
#status.error { color: var(--error); }
button, select { font: inherit; color: inherit; background: var(--panel); border: 1px solid var(--line);
  border-radius: 7px; padding: 7px 12px; cursor: pointer; }
button:hover, select:hover { border-color: var(--muted); }
button:disabled { opacity: .6; cursor: default; }
#refresh { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
:focus-visible { outline: 2px solid var(--text); outline-offset: 2px; }
.columns { display: grid; grid-template-columns: minmax(0, 2.4fr) minmax(0, 1fr); gap: 28px; margin-top: 28px; align-items: start; }
.bar { min-height: 40px; margin-bottom: 10px; }
.count, .sub { color: var(--muted); font-weight: 400; }
.sub { font-size: 13px; }
.panel { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; overflow-x: auto; }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 10px 14px; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
th { font-size: 13px; font-weight: 600; color: var(--muted); white-space: nowrap; }
tbody tr:last-child td { border-bottom: 0; }
.num { text-align: right; font-variant-numeric: tabular-nums; }
td.date { white-space: nowrap; }
.activity { margin-top: 28px; }
.tiles { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 12px; }
.charts { display: grid; grid-template-columns: 2fr 1fr; gap: 12px; }
.charts .wide { grid-column: 1 / -1; }
.tiles > div, .chart { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; min-width: 0; }
.tiles b { display: block; font-size: 26px; line-height: 1.25; font-weight: 600; }
.tiles span { color: var(--muted); font-size: 13px; }
h3 { font-size: 15px; margin: 0 0 22px; }
.plot { position: relative; height: 150px; margin: 0 0 24px 30px; }
.grid { position: absolute; inset-inline: 0; border-top: 1px solid var(--line); }
.grid span { position: absolute; right: 100%; margin-right: 8px; transform: translateY(-50%); }
.grid span, .column span { color: var(--muted); font-size: 12px; line-height: 1; white-space: nowrap; font-variant-numeric: tabular-nums; }
.bars { position: absolute; inset: 0; display: flex; }
.column { position: relative; flex: 1; min-width: 0; padding-inline: 1px; display: flex; align-items: end; justify-content: center; }
.column:hover { background: color-mix(in srgb, var(--muted) 14%, transparent); }
.column i { width: 100%; max-width: 24px; background: var(--bar); border-radius: 4px 4px 0 0; }
.column span { position: absolute; top: 100%; left: 50%; margin-top: 8px; transform: translateX(-50%); }
#tip { position: fixed; z-index: 1; pointer-events: none; padding: 6px 10px; border-radius: 7px; background: var(--text);
  color: var(--bg); font-size: 13px; white-space: nowrap; transform: translate(-50%, calc(-100% - 8px)); }
details { margin-top: 4px; font-size: 13px; }
summary { color: var(--muted); cursor: pointer; }
details table { margin-top: 6px; }
details div { max-height: 220px; overflow-y: auto; }
details td, details th { padding: 4px 8px; }
.usage { margin-top: 28px; }
.usage .tiles { grid-template-columns: repeat(3, 1fr); }
th button { all: unset; cursor: pointer; }
th button:hover { color: var(--text); }
th button:focus-visible { outline: 2px solid var(--text); outline-offset: 2px; }
th[aria-sort] button { color: var(--text); }
th[aria-sort="descending"] button::after { content: " ↓"; }
th[aria-sort="ascending"] button::after { content: " ↑"; }
tr.unused td { color: var(--muted); }
tr.opens { cursor: pointer; }
tr.opens:hover td { background: color-mix(in srgb, var(--muted) 10%, transparent); }
.opener, .more { all: unset; cursor: pointer; }
.opener::before { content: "▸"; display: inline-block; width: 16px; color: var(--muted); }
.opener[aria-expanded="true"]::before { content: "▾"; }
.opener:focus-visible, .more:focus-visible { outline: 2px solid var(--text); outline-offset: 2px; }
.more { color: var(--muted); text-decoration: underline; }
.more:hover { color: var(--text); }
.usage td .sub { margin-left: 16px; }
tr.person td { background: var(--bg); padding-block: 7px; }
tr.person td:first-child { padding-left: 30px; }
tr.person .sub { display: inline; margin-left: 8px; }
@media (max-width: 760px) { tr.person td:first-child { padding-left: 24px; } tr.person td:not(:only-child) .sub { display: none; } }
.errors { margin-top: 28px; }
.errors td { vertical-align: top; }
.errors .what { width: 50%; }
.errors details { margin: 0; font-size: inherit; }
.errors summary { color: var(--text); }
.errors pre { margin: 8px 0 0; padding: 10px; max-height: 320px; overflow: auto; background: var(--bg); border-radius: 7px;
  font-size: 12px; white-space: pre-wrap; }
.tracks { margin-top: 28px; }
.tracks .tiles { grid-template-columns: repeat(3, 1fr); }
.toggle { display: inline-flex; }
.toggle button { border-radius: 0; }
.toggle button:first-child { border-radius: 7px 0 0 7px; }
.toggle button:last-child { border-radius: 0 7px 7px 0; margin-left: -1px; }
.toggle button[aria-pressed="true"] { background: var(--bar); border-color: var(--bar); color: #fff; font-weight: 600; }
.played { display: flex; align-items: center; gap: 8px; font-variant-numeric: tabular-nums; }
.played i { height: 8px; border-radius: 4px; background: var(--bar); min-width: 2px; }
.played span { flex: none; }
.tracks > .sub { margin: 8px 2px 0; }
@media (max-width: 760px) { .tracks .tiles { grid-template-columns: 1fr 1fr; } }
@media (max-width: 760px) { .tiles, .usage .tiles { grid-template-columns: 1fr 1fr; } .charts { grid-template-columns: minmax(0, 1fr); } .columns { grid-template-columns: minmax(0, 1fr); } th, td { padding: 9px 8px; font-size: 14px; } }
</style>
</head>
<body>
<main>
  <a class="back" href="/dashboard">← Your stats</a>
  <header>
    <div><h1>Admin</h1><p id="status" role="status"></p></div>
    <button id="refresh">Refresh</button>
  </header>
  <section class="activity">
    <div class="bar">
      <h2>Activity</h2>
      <select id="range" aria-label="Activity period">
        <option value="7">Last 7 days</option>
        <option value="30" selected>Last 30 days</option>
        <option value="90">Last 90 days</option>
        <option value="all">All time</option>
      </select>
    </div>
    <div class="tiles">
      <div><b id="total">–</b><span>Completed mogis</span></div>
      <div><b id="players">–</b><span>Players</span></div>
      <div><b id="average">–</b><span>Mogis per day</span></div>
      <div><b id="busiest">–</b><span>Busiest start time</span></div>
    </div>
    <div class="charts">
      <div class="chart wide" id="by-day"></div>
      <div class="chart" id="by-hour"></div>
      <div class="chart" id="by-weekday"></div>
    </div>
  </section>
  <section class="usage">
    <div class="bar">
      <h2>Commands <span class="count" id="usage-since"></span></h2>
    </div>
    <div class="tiles">
      <div><b id="uses">–</b><span>Commands run</span></div>
      <div><b id="usage-people">–</b><span>People using the bot</span></div>
      <div><b id="typed-share">–</b><span>Races entered by typing</span></div>
    </div>
    <div class="panel"><table>
      <thead><tr>
        <th data-key="name"><button>Command</button></th>
        <th class="num" data-key="uses"><button>Uses</button></th>
        <th class="num" data-key="people"><button>People</button></th>
        <th class="num" data-key="failed"><button>Failed</button></th>
        <th data-key="last"><button>Last used</button></th>
      </tr></thead>
      <tbody id="commands"></tbody>
    </table></div>
  </section>
  <section class="errors" id="reports-section" hidden>
    <div class="bar"><h2>Auto mode reports <span class="count">· last 30 days</span></h2></div>
    <div class="panel"><table>
      <thead><tr><th>Sent</th><th>Problem</th><th>User</th><th>Report</th></tr></thead>
      <tbody id="report-rows"></tbody>
    </table></div>
  </section>
  <section class="errors">
    <div class="bar"><h2>Recent errors <span class="count" id="error-count"></span></h2></div>
    <p class="sub" id="no-errors" hidden>No errors.</p>
    <div class="panel" id="errors" hidden><table>
      <thead><tr><th>Last seen</th><th>Where</th><th>User</th><th>Error</th></tr></thead>
      <tbody id="error-rows"></tbody>
    </table></div>
  </section>
  <section class="tracks">
    <div class="bar">
      <h2>Tracks <span class="count">· everyone combined</span></h2>
      <select id="track-period" aria-label="Track stats period"></select>
      <div class="toggle" id="track-mode" role="group" aria-label="Gamemode">
        <button data-value="12" aria-pressed="true">12p</button><button data-value="24" aria-pressed="false">24p</button>
      </div>
      <div class="toggle" id="track-kind" role="group" aria-label="Tracks or routes">
        <button data-value="track" aria-pressed="true">Tracks</button><button data-value="route" aria-pressed="false">Routes</button>
      </div>
    </div>
    <div class="tiles">
      <div><b id="track-races">–</b><span>Races</span></div>
      <div><b id="track-players">–</b><span>Players</span></div>
      <div><b id="track-average">–</b><span>Average placement</span></div>
    </div>
    <div class="panel"><table>
      <thead><tr>
        <th data-key="name"><button>Track</button></th>
        <th data-key="races"><button>Played</button></th>
        <th class="num" data-key="players"><button>Players</button></th>
        <th class="num" data-key="wins"><button>Wins</button></th>
        <th class="num" data-key="place"><button>Avg place</button></th>
        <th class="num" data-key="points"><button>Avg points</button></th>
      </tr></thead>
      <tbody id="track-rows"></tbody>
    </table></div>
    <p class="sub">Races from mogis stopped early count too. Months are in UTC, by when the mogi started.</p>
  </section>
  <div class="columns">
    <section>
      <div class="bar">
        <h2>Users <span class="count" id="user-count"></span></h2>
        <select id="sort" aria-label="Sort users by">
          <option value="completed">Sort: Mogis completed</option>
          <option value="name">Sort: Name</option>
          <option value="first">Sort: First mogi</option>
          <option value="last">Sort: Last mogi</option>
        </select>
        <button id="direction"></button>
      </div>
      <div class="panel"><table>
        <thead><tr><th>Name</th><th class="num">Completed</th><th>First mogi</th><th>Last mogi</th></tr></thead>
        <tbody id="users"></tbody>
      </table></div>
    </section>
    <section>
      <div class="bar"><h2>Servers <span class="count" id="server-count"></span></h2></div>
      <div class="panel"><table>
        <thead><tr><th>Name</th><th class="num">Members</th></tr></thead>
        <tbody id="servers"></tbody>
      </table></div>
    </section>
  </div>
</main>
<div id="tip" hidden></div>
<script>
const $ = id => document.getElementById(id);
let data = null;
let descending = true;
let usageSort = { key: "uses", descending: true };
const openCommands = new Map(); // the ones showing who used them, and whether that's everyone or just the top PEOPLE_SHOWN
const PEOPLE_SHOWN = 10;
let trackSort = { key: "place", descending: false }; // best average placement first

const DIRECTION_LABELS = {
  name: ["A to Z", "Z to A"],
  completed: ["Fewest first", "Most first"],
  first: ["Oldest first", "Newest first"],
  last: ["Oldest first", "Newest first"],
};

// textContent (never innerHTML): names are chosen by other people.
function cell(text, className, sub) {
  const td = document.createElement("td");
  td.textContent = text;
  if (className) td.className = className;
  if (sub) {
    const div = document.createElement("div");
    div.className = "sub";
    div.textContent = sub;
    td.append(div);
  }
  return td;
}

function row(...cells) {
  const tr = document.createElement("tr");
  tr.append(...cells);
  return tr;
}

const formatDate = iso => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
const compareNames = (a, b) => a.localeCompare(b, undefined, { sensitivity: "base" });

function compareUsers(a, b) {
  const key = $("sort").value;
  let order;
  if (key === "name") {
    if (!a.name || !b.name) return !a.name - !b.name; // unknown names always last
    order = compareNames(a.name, b.name);
  } else if (key === "completed") {
    order = a.completed - b.completed;
  } else {
    order = new Date(a[key]) - new Date(b[key]);
  }
  return descending ? -order : order;
}

const plural = (n, word) => n.toLocaleString() + " " + word + (n === 1 ? "" : "s");
const shortDate = date => date.toLocaleDateString(undefined, { day: "numeric", month: "short" });
const hourName = h => (h % 12 || 12) + (h < 12 ? "am" : "pm");
const hourRange = h => hourName(h) + " to " + hourName((h + 1) % 24);

function element(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text != null) el.textContent = text;
  return el;
}

function showTip(event, text) {
  const tip = $("tip");
  tip.textContent = text;
  tip.hidden = false;
  const half = tip.offsetWidth / 2 + 4;
  const box = event.currentTarget.getBoundingClientRect();
  tip.style.left = Math.min(Math.max(box.left + box.width / 2, half), innerWidth - half) + "px";
  tip.style.top = box.top + "px";
}

// items: { value, name (tooltip and table), tip, label (under the bar, optional) }
function barChart(id, title, items) {
  const peak = Math.max(...items.map(item => item.value), 0);
  const step = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000].find(n => peak / n <= 4) || Math.ceil(peak / 4);
  const top = Math.max(Math.ceil(peak / step), 1) * step;
  const plot = element("div", "plot");
  plot.setAttribute("role", "img");
  plot.setAttribute("aria-label", title + " bar chart. The numbers are in the table below it.");
  for (let tick = 0; tick <= top; tick += step) {
    const line = element("div", "grid");
    line.style.bottom = tick / top * 100 + "%";
    line.append(element("span", "", tick));
    plot.append(line);
  }
  const bars = element("div", "bars");
  for (const item of items) {
    const column = element("div", "column");
    const bar = element("i");
    bar.style.height = item.value / top * 100 + "%";
    column.append(bar);
    if (item.label) column.append(element("span", "", item.label));
    column.onmouseenter = event => showTip(event, item.name + ": " + item.tip);
    column.onmouseleave = () => { $("tip").hidden = true; };
    bars.append(column);
  }
  plot.append(bars);

  const details = element("details");
  const wasOpen = $(id).querySelector("details")?.open;
  if (wasOpen) details.open = true;
  const table = element("table"), body = element("tbody"), scroll = element("div");
  body.append(...items.map(item => row(cell(item.name), cell(item.tip, "num"))));
  table.append(body);
  scroll.append(table);
  details.append(element("summary", "", "Show numbers"), scroll);
  $(id).replaceChildren(element("h3", "", title), plot, details);
}

// The first day the period picker covers, in this device's timezone. "All time" starts at the oldest mogi.
function rangeStart() {
  const today = new Date();
  const first = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const range = $("range").value;
  if (range !== "all") {
    first.setDate(first.getDate() - (range - 1));
  } else if (data.mogis.length) {
    const oldest = new Date(Math.min(...data.mogis.map(m => new Date(m.start))));
    first.setFullYear(oldest.getFullYear(), oldest.getMonth(), oldest.getDate());
  }
  return first;
}

const isoDay = date => [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"),
  String(date.getDate()).padStart(2, "0")].join("-");

function renderUsage() {
  const usage = data.usage || [];
  // Usage is grouped by UTC day, so a period edge can be a few hours off this device's midnight.
  const from = $("range").value === "all" ? "" : isoDay(rangeStart());
  const commands = new Map();
  const blank = name => ({ name, uses: 0, failed: 0, people: new Map(), last: "" });
  for (const name of data.commands || []) commands.set(name, blank(name));
  // Typed entries always get a row too, so it's clear when nobody types them.
  for (const name of ["typed:race", "typed:edit race", "typed:delete race", "button:undo stop", "button:delete stopped", "button:join leaderboard", "button:leave leaderboard", "web:edit mogi", "web:delete mogi", "web:delete race", "web:start mogi", "web:cancel mogi", "auto:race"]) {
    commands.set(name, blank(name));
  }
  const people = new Set();
  let uses = 0, typedRaces = 0, slashRaces = 0;
  for (const [day, name, user, count, failed, last] of usage) {
    if (day < from) continue;
    if (!commands.has(name)) commands.set(name, blank(name));
    const entry = commands.get(name);
    entry.uses += count;
    entry.failed += failed;
    if (!entry.people.has(user)) entry.people.set(user, { user, uses: 0, failed: 0, last: "" });
    const person = entry.people.get(user);
    person.uses += count;
    person.failed += failed;
    if (last > person.last) person.last = last;
    if (last > entry.last) entry.last = last;
    people.add(user);
    uses += count;
    if (name === "typed:race") typedRaces += count;
    if (name === "race") slashRaces += count;
  }

  const since = usage.length ? usage.reduce((min, entry) => (entry[0] < min ? entry[0] : min), usage[0][0]) : null;
  $("usage-since").textContent = since ? "· counted since " + formatDate(since + "T12:00:00Z") : "· nothing counted yet";
  $("uses").textContent = uses.toLocaleString();
  $("usage-people").textContent = people.size.toLocaleString();
  $("typed-share").textContent = typedRaces + slashRaces
    ? Math.round(typedRaces / (typedRaces + slashRaces) * 100) + "%" : "–";

  const rows = [...commands.values()].map(entry => ({ ...entry, people: entry.people.size, users: [...entry.people.values()] }));
  const { key } = usageSort;
  rows.sort((a, b) => {
    const order = key === "name" ? compareNames(commandLabel(a.name), commandLabel(b.name))
      : key === "last" ? a.last.localeCompare(b.last)
      : a[key] - b[key];
    return (usageSort.descending ? -order : order) || compareNames(a.name, b.name);
  });
  $("commands").replaceChildren(...rows.flatMap(entry => {
    const kind = entry.name.startsWith("typed:") ? "typed message"
      : entry.name.startsWith("button:") ? "button" : entry.name.startsWith("web:") ? "dashboard" : "";
    const name = cell("", "", kind);
    const tr = row(
      name,
      cell(entry.uses.toLocaleString(), "num"),
      cell(entry.people.toLocaleString(), "num"),
      cell(entry.failed ? entry.failed.toLocaleString() : "–", "num"),
      cell(entry.last ? formatDate(entry.last) : "–", "date"));
    if (!entry.uses) {
      name.prepend(commandLabel(entry.name));
      tr.className = "unused";
      return tr;
    }
    const open = openCommands.has(entry.name), button = element("button", "opener", commandLabel(entry.name));
    button.setAttribute("aria-expanded", open);
    button.dataset.command = entry.name;
    name.prepend(button);
    tr.className = "opens";
    // The button's clicks land here too.
    tr.onclick = () => showPeople(entry.name, open ? null : "top");
    return open ? [tr, ...peopleRows(entry)] : tr;
  }));
  for (const th of document.querySelectorAll(".usage th")) {
    if (th.dataset.key === key) th.setAttribute("aria-sort", usageSort.descending ? "descending" : "ascending");
    else th.removeAttribute("aria-sort");
  }
}

// Shows who used a command: the "top" ones, "all" of them, or null to close it.
function showPeople(name, which) {
  if (which) openCommands.set(name, which);
  else openCommands.delete(name);
  renderUsage();
  // The table was drawn again, so keyboard users would lose their place.
  [...document.querySelectorAll(".opener")].find(button => button.dataset.command === name)?.focus({ preventScroll: true });
}

// A row for each person who used the command, most uses first.
function peopleRows({ name, users }) {
  users.sort((a, b) => b.uses - a.uses || b.last.localeCompare(a.last));
  const shown = openCommands.get(name) === "all" ? users : users.slice(0, PEOPLE_SHOWN);
  const rows = shown.map(person => {
    const [displayName, username] = data.names?.[person.user] || [];
    return row(
      cell(displayName || "Unknown user", "", username ? "@" + username : person.user),
      cell(person.uses.toLocaleString(), "num"),
      cell(""),
      cell(person.failed ? person.failed.toLocaleString() : "–", "num"),
      cell(formatDate(person.last), "date"));
  });
  if (shown.length < users.length) {
    const more = element("button", "more", "Show all " + users.length), last = element("td");
    more.onclick = () => showPeople(name, "all");
    last.colSpan = 5;
    last.append(more);
    rows.push(row(last));
  }
  for (const tr of rows) tr.className = "person";
  return rows;
}

// "typed:race" → "race", "button:undo stop" → "Undo stop", "web:edit mogi" → "Edit mogi", "race" → "/race".
const commandLabel = name => name.startsWith("typed:") ? name.slice(6)
  : name.startsWith("button:") ? name[7].toUpperCase() + name.slice(8)
  : name.startsWith("web:") ? name[4].toUpperCase() + name.slice(5) : "/" + name;

const formatTime = iso => new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

const REPORT_PROBLEMS = { track: "Wrong track", place: "Wrong place", missed: "Missed race", scores: "Wrong scores", obs: "OBS won't connect", other: "Something else" };
function renderReports() {
  const reports = data.reports || [];
  $("reports-section").hidden = !reports.length;
  $("report-rows").replaceChildren(...reports.map(entry => {
    const what = element("td", "what"), more = element("details");
    let details = entry.details;
    try { details = JSON.stringify(JSON.parse(details), null, 2); } catch {}
    more.append(element("summary", "", entry.note || "No note"), element("pre", "", details));
    for (const kind of ["map", "result"]) {
      if (!entry[kind]) continue;
      const link = element("a", "", kind === "map" ? "Map picture" : "Results picture");
      link.href = "/dashboard/api/admin/report/" + entry.id + "/" + kind + ".jpg";
      link.target = "_blank";
      link.style.marginRight = "14px";
      more.append(link);
    }
    what.append(more);
    return row(
      cell(formatTime(entry.at), "date"),
      cell(REPORT_PROBLEMS[entry.problem], "", entry.race ? "Race " + entry.race : ""),
      cell(entry.name || "Unknown user", "", entry.name ? "" : entry.user),
      what);
  }));
}

function renderErrors() {
  const errors = data.errors || [];
  $("error-count").textContent = "· last 30 days";
  $("no-errors").hidden = errors.length > 0;
  $("errors").hidden = !errors.length;
  $("error-rows").replaceChildren(...errors.map(entry => {
    const what = element("td", "what");
    const more = element("details");
    more.append(element("summary", "", entry.message), element("pre", "", entry.details));
    what.append(more);
    return row(
      cell(formatTime(entry.last), "date"),
      cell(entry.source, "", entry.times > 1 ? plural(entry.times, "time") : ""),
      cell(entry.user ? entry.name || "Unknown user" : "–", "", entry.user && !entry.name ? entry.user : ""),
      what);
  }));
}

function renderActivity() {
  // Everything is in this device's timezone, by when each mogi started.
  const all = data.mogis.map(m => ({ user: m.user, start: new Date(m.start) }));
  const today = new Date();
  const first = rangeStart();
  const mogis = all.filter(m => m.start >= first);

  const days = [];
  const byDate = new Map();
  for (const day = new Date(first); day <= today; day.setDate(day.getDate() + 1)) {
    const entry = { date: new Date(day), count: 0 };
    days.push(entry);
    byDate.set(entry.date.toDateString(), entry);
  }
  const hours = Array(24).fill(0), weekdays = Array(7).fill(0), weekdayDays = Array(7).fill(0);
  days.forEach(day => weekdayDays[day.date.getDay()]++);
  for (const { start } of mogis) {
    const entry = byDate.get(start.toDateString());
    if (entry) entry.count++;
    hours[start.getHours()]++;
    weekdays[start.getDay()]++;
  }

  $("total").textContent = mogis.length.toLocaleString();
  $("players").textContent = new Set(mogis.map(m => m.user)).size;
  $("average").textContent = (mogis.length / days.length).toFixed(1);
  $("busiest").textContent = mogis.length ? hourRange(hours.indexOf(Math.max(...hours))) : "–";

  // Too many days for one bar each: group them into weeks.
  const weekly = days.length > 92;
  const groups = [];
  days.forEach((day, i) => {
    if (!weekly || i % 7 === 0) groups.push({ date: day.date, count: 0 });
    groups[groups.length - 1].count += day.count;
  });
  const labelEvery = Math.ceil(groups.length / (innerWidth > 760 ? 8 : 4)); // fewer fit on a phone
  barChart("by-day", weekly ? "Mogis per week" : "Mogis per day", groups.map((group, i) => ({
    value: group.count,
    name: (weekly ? "Week from " : "") + formatDate(group.date),
    tip: plural(group.count, "mogi"),
    label: i % labelEvery === 0 ? shortDate(group.date) : "",
  })));
  barChart("by-hour", "Start time", hours.map((count, hour) => ({
    value: count, name: hourRange(hour), tip: plural(count, "mogi"), label: hour % 4 === 0 ? hourName(hour) : "",
  })));
  barChart("by-weekday", "Average per weekday", [1, 2, 3, 4, 5, 6, 0].map(day => {
    const average = weekdayDays[day] ? weekdays[day] / weekdayDays[day] : 0;
    const name = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"][day];
    return { value: average, name, tip: average.toFixed(1) + " mogis", label: name.slice(0, 3) };
  }));
}

// "2026-12" → "December 2026"
const monthName = key => new Date(+key.slice(0, 4), +key.slice(5) - 1, 1)
  .toLocaleDateString(undefined, { month: "long", year: "numeric" });

// This month and the two before it, as "YYYY-MM" (UTC, like the data).
function lastThreeMonths() {
  const now = new Date();
  return [0, 1, 2].map(back => {
    const d = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - back, 1));
    return d.toISOString().slice(0, 7);
  });
}

function fillTrackPeriods() {
  const select = $("track-period");
  const previous = select.value || "last3";
  const months = [...new Set((data.tracks?.rows || []).map(r => r[0]))].sort().reverse();
  select.replaceChildren(
    ...months.map(m => { const o = element("option", "", monthName(m)); o.value = m; return o; }),
    Object.assign(element("option", "", "Last 3 months"), { value: "last3" }),
    Object.assign(element("option", "", "All time"), { value: "all" }));
  select.value = [...select.options].some(o => o.value === previous) ? previous : "last3";
}

const pressed = id => $(id).querySelector('[aria-pressed="true"]').dataset.value;

function renderTracks() {
  const tracks = data.tracks || { rows: [], courses: {} };
  const period = $("track-period").value;
  const months = period === "all" ? null : new Set(period === "last3" ? lastThreeMonths() : [period]);
  const gamemode = +pressed("track-mode"), kind = pressed("track-kind");
  const byCourse = new Map(), players = new Set();
  let races = 0, placements = 0;
  for (const [month, mode, abbr, user, count, placeSum, pointSum, wins] of tracks.rows) {
    const [name, courseKind] = tracks.courses[abbr] || [abbr, abbr.includes("→") ? "route" : "track"];
    if (mode !== gamemode || courseKind !== kind || (months && !months.has(month))) continue;
    if (!byCourse.has(abbr)) byCourse.set(abbr, { abbr, name, races: 0, placeSum: 0, pointSum: 0, wins: 0, users: new Set() });
    const entry = byCourse.get(abbr);
    entry.races += count; entry.placeSum += placeSum; entry.pointSum += pointSum; entry.wins += wins;
    entry.users.add(user);
    players.add(user);
    races += count; placements += placeSum;
  }
  $("track-races").textContent = races.toLocaleString();
  $("track-players").textContent = players.size.toLocaleString();
  $("track-average").textContent = races ? (placements / races).toFixed(1) : "–";

  const rows = [...byCourse.values()].map(e => ({ ...e, players: e.users.size,
    place: e.placeSum / e.races, points: e.pointSum / e.races }));
  const { key } = trackSort;
  rows.sort((a, b) => {
    const order = key === "name" ? compareNames(a.name, b.name) : a[key] - b[key];
    return (trackSort.descending ? -order : order) || compareNames(a.name, b.name);
  });
  const most = Math.max(...rows.map(r => r.races), 1);
  const label = kind === "route" ? "routes" : "tracks";
  $("track-rows").replaceChildren(...(rows.length ? rows.map(r => {
    const played = element("td");
    const line = element("div", "played");
    const bar = element("i");
    bar.style.width = r.races / most * 70 + "%";
    line.append(bar, element("span", "", r.races.toLocaleString()));
    played.append(line);
    return row(cell(r.name, "", r.abbr), played, cell(r.players.toLocaleString(), "num"),
      cell(r.wins.toLocaleString(), "num"), cell(r.place.toFixed(1), "num"), cell(r.points.toFixed(1), "num"));
  }) : [row(Object.assign(cell("No " + label + " played in " + gamemode + "p in this period."), { colSpan: 6 }))]));
  for (const th of document.querySelectorAll(".tracks th")) {
    if (th.dataset.key === key) th.setAttribute("aria-sort", trackSort.descending ? "descending" : "ascending");
    else th.removeAttribute("aria-sort");
  }
  document.querySelector('.tracks th[data-key="name"] button').textContent = kind === "route" ? "Route" : "Track";
}

function render() {
  $("direction").textContent = DIRECTION_LABELS[$("sort").value][descending ? 1 : 0];
  if (!data) return;
  renderActivity();
  renderUsage();
  renderReports();
  renderErrors();
  renderTracks();
  $("user-count").textContent = data.users.length;
  $("server-count").textContent = data.servers.length;
  $("users").replaceChildren(...[...data.users].sort(compareUsers).map(u => row(
    cell(u.name || "Unknown user", "", u.username ? "@" + u.username : u.id),
    cell(u.completed.toLocaleString(), "num"),
    cell(formatDate(u.first), "date"),
    cell(formatDate(u.last), "date"))));
  $("servers").replaceChildren(...[...data.servers].sort((a, b) => compareNames(a.name, b.name)).map(s => row(
    cell(s.name), cell(s.members == null ? "?" : s.members.toLocaleString(), "num"))));
}

async function refresh() {
  $("refresh").disabled = true;
  $("status").className = "";
  $("status").textContent = "Getting the latest data…";
  try {
    const response = await fetch("/dashboard/api/admin", { credentials: "same-origin" });
    if (response.status === 401) { location.href = "/dashboard"; return; } // the login ran out
    if (!response.ok) throw new Error("the server answered with error " + response.status + ".");
    data = await response.json();
    fillTrackPeriods();
    render();
    $("status").textContent = "Updated at " + new Date().toLocaleTimeString();
  } catch (error) {
    $("status").className = "error";
    $("status").textContent = "Couldn't refresh: " + error.message;
  } finally {
    $("refresh").disabled = false;
  }
}

$("refresh").onclick = refresh;
$("range").onchange = render;
$("sort").onchange = () => { descending = $("sort").value !== "name"; render(); };
$("direction").onclick = () => { descending = !descending; render(); };
for (const th of document.querySelectorAll(".usage th")) {
  th.querySelector("button").onclick = () => {
    const key = th.dataset.key;
    // Text and dates start A to Z / newest first; numbers start with the biggest.
    usageSort = key === usageSort.key ? { key, descending: !usageSort.descending }
      : { key, descending: key !== "name" };
    render();
  };
}
for (const th of document.querySelectorAll(".tracks th")) {
  th.querySelector("button").onclick = () => {
    const key = th.dataset.key;
    // Names start A to Z and placements best (lowest) first; other numbers start with the biggest.
    trackSort = key === trackSort.key ? { key, descending: !trackSort.descending }
      : { key, descending: key !== "name" && key !== "place" };
    render();
  };
}
$("track-period").onchange = render;
for (const id of ["track-mode", "track-kind"]) {
  for (const button of $(id).querySelectorAll("button")) {
    button.onclick = () => {
      for (const other of $(id).querySelectorAll("button")) other.setAttribute("aria-pressed", other === button);
      render();
    };
  }
}
render();
refresh();
</script>
</body>
</html>
"""

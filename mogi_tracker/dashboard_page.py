"""The web dashboard page (/dashboard). One page: a Discord login screen, or the dashboard itself, which loads
its data from /dashboard/api/*. On desktop it has a sidebar; under 760px wide the sidebar turns into a tab bar
and everything stacks into one column."""

DASHBOARD_PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Mogi Tracker dashboard</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Barlow+Semi+Condensed:wght@600&family=Barlow:wght@400;600&display=swap" rel="stylesheet">
<style>
:root { color-scheme: dark; --ground: #1b1e25; --raised: #242832; --text: #eef0f4; --muted: #a4abb8; --line: #343944; --accent: #5865f2; --good: #4ade80; --bad: #f87171; }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; background: var(--ground); color: var(--text); font: 400 15px/1.5 Barlow, "Segoe UI", sans-serif; }
h1, h2 { margin: 0; font-family: "Barlow Semi Condensed", "Arial Narrow", sans-serif; font-weight: 600; }
a { color: inherit; }
button, select, input { font: inherit; color: inherit; }
:focus-visible { outline: 2px solid var(--text); outline-offset: 2px; }

.login { min-height: 100vh; display: grid; place-content: center; gap: 18px; padding: 24px; text-align: center; }
.login h1 { font-size: 44px; }
.login p { color: var(--muted); max-width: 30em; margin: 0 auto; }
.discord { justify-self: center; display: inline-flex; align-items: center; gap: 10px; padding: 12px 22px; border-radius: 10px; background: var(--accent); color: #fff; font-weight: 600; text-decoration: none; }
.discord:hover { background: #4752c4; }
.error { color: var(--bad); }

.app { display: grid; grid-template-columns: 220px 1fr; min-height: 100vh; }
aside { position: sticky; top: 0; height: 100vh; border-right: 1px solid var(--line); padding: 22px 14px; display: flex; flex-direction: column; gap: 2px; }
.brand { font-weight: 600; padding: 0 10px 20px; text-decoration: none; display: flex; align-items: center; gap: 8px; }
.brand:hover .brand-name { text-decoration: underline; text-underline-offset: 4px; }
.home-icon { display: none; color: var(--muted); }
.site { margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--line); display: flex; flex-direction: column; gap: 2px; }
.site a { color: var(--muted); text-decoration: none; padding: 6px 10px; border-radius: 8px; font-size: 14px; }
.site a:hover { color: var(--text); background: var(--raised); }
nav { display: flex; flex-direction: column; gap: 2px; }
nav a { color: var(--muted); text-decoration: none; padding: 8px 10px; border-radius: 8px; }
nav a:hover { color: var(--text); }
nav a.on { background: var(--raised); color: var(--text); }
.live { margin-top: 14px; padding: 12px 10px; border: 1px solid var(--line); border-radius: 10px; font-size: 13px; color: var(--muted); }
.live b { color: var(--good); }
.me { margin-top: auto; display: flex; align-items: center; gap: 10px; padding: 10px; color: var(--muted); font-size: 14px; min-width: 0; }
.me .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.me form { margin-left: auto; }
.me button { background: none; border: 0; padding: 0; color: var(--muted); font-size: 13px; text-decoration: underline; cursor: pointer; }
.avatar { width: 28px; height: 28px; border-radius: 50%; background: var(--raised); flex: none; }

main { padding: 26px 36px 40px; max-width: 1120px; width: 100%; min-width: 0; }
.top { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 20px; }
.top h1 { font-size: 32px; }
.tools { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.seg { display: inline-flex; background: var(--raised); border-radius: 8px; padding: 3px; font-size: 13px; }
.seg button { background: none; border: 0; padding: 4px 12px; border-radius: 6px; color: var(--muted); cursor: pointer; }
.seg button.on { background: var(--line); color: var(--text); }
select, .search { background: var(--raised); border: 1px solid var(--line); border-radius: 8px; padding: 5px 10px; font-size: 14px; }
.search { width: 200px; }

.cards { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
.card { background: var(--raised); border-radius: 12px; padding: 14px 16px; }
.card span { color: var(--muted); font-size: 13px; }
.card b { display: block; font: 600 30px/1.2 "Barlow Semi Condensed", sans-serif; }
.grid2 { display: grid; grid-template-columns: 1.6fr 1fr; gap: 12px; margin-top: 12px; }
.grid3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 12px; }
.panel { background: var(--raised); border-radius: 12px; padding: 16px; min-width: 0; }
.panel h2 { font-size: 18px; margin-bottom: 10px; display: flex; justify-content: space-between; align-items: baseline; }
.panel h2 a { font: 400 13px Barlow, sans-serif; color: var(--muted); }
.row { display: flex; justify-content: space-between; gap: 10px; padding: 7px 0; border-bottom: 1px solid var(--line); font-size: 14px; }
.row:last-child { border: 0; }
.row em { color: var(--muted); font-style: normal; white-space: nowrap; }
a.row { text-decoration: none; }
a.row:hover span { text-decoration: underline; }
.dist { display: flex; align-items: flex-end; gap: 4px; height: 140px; }
.dist div { flex: 1; background: var(--accent); border-radius: 3px 3px 0 0; opacity: .85; min-height: 1px; }
.distl { display: flex; gap: 4px; color: var(--muted); font-size: 11px; }
.distl span { flex: 1; text-align: center; }
.chart { display: block; width: 100%; overflow: visible; }
.chart text { fill: var(--muted); font-size: 11px; }
.empty { color: var(--muted); padding: 24px 0; }

table { width: 100%; border-collapse: collapse; font-size: 15px; }
th { text-align: left; color: var(--muted); font-weight: 400; font-size: 13px; padding: 8px 10px; border-bottom: 1px solid var(--line); white-space: nowrap; }
th[data-sort] { cursor: pointer; }
th[data-sort]:hover { color: var(--text); }
td { padding: 9px 10px; border-bottom: 1px solid var(--line); }
tbody tr.item { cursor: pointer; }
tbody tr.item:hover td { background: #20242c; }
.num { text-align: right; font-variant-numeric: tabular-nums; }
.abbr { display: inline-block; min-width: 52px; font-weight: 600; }
.bar { display: inline-block; height: 6px; border-radius: 3px; background: var(--accent); vertical-align: middle; }
tr.open td, tr.detail td { background: var(--raised); }
tr.detail td { padding: 6px 12px 14px; }
.detail small { color: var(--muted); }
.races { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 4px 16px; font-size: 14px; }
.races div { display: flex; justify-content: space-between; border-bottom: 1px solid var(--line); padding: 4px 0; }
.races em { color: var(--muted); font-style: normal; }
.good { color: var(--good); } .bad { color: var(--bad); }
.foot { color: var(--muted); font-size: 13px; margin-top: 24px; }

@media (max-width: 760px) {
  .app { display: block; }
  aside { position: sticky; top: 0; z-index: 2; height: auto; flex-direction: row; flex-wrap: wrap; align-items: center; padding: 12px 16px 0; background: var(--ground); border-right: 0; border-bottom: 1px solid var(--line); }
  .brand { padding: 0; flex: 1; }
  .home-icon { display: inline; }
  .site { display: none; }
  .me { margin: 0; padding: 0; order: 2; }
  .me .name { display: none; }
  nav { order: 3; flex-direction: row; width: 100%; overflow-x: auto; margin-top: 10px; gap: 4px; }
  nav a { padding: 8px 10px; border-radius: 0; border-bottom: 2px solid transparent; white-space: nowrap; }
  nav a.on { background: none; border-bottom-color: var(--text); }
  .live { order: 4; width: 100%; margin: 0 0 10px; }
  main { padding: 18px 16px 32px; }
  .top h1 { font-size: 26px; }
  .cards { grid-template-columns: repeat(2, 1fr); gap: 0; border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); }
  .card { background: none; border-radius: 0; padding: 12px 0; }
  .card:nth-child(even) { padding-left: 14px; border-left: 1px solid var(--line); }
  .card:nth-child(n+3) { border-top: 1px solid var(--line); }
  .grid2, .grid3 { grid-template-columns: 1fr; }
  .search { width: 100%; }
  .hide-sm { display: none; }
  td, th { padding-inline: 6px; }
}
</style>
</head>
<body>
<div class="login" id="login" hidden>
  <h1>Mogi Tracker</h1>
  <p>Log in with Discord to see your mogi stats: scores, placements, and how you do on every track and route.</p>
  <p class="error" id="login-error" hidden>That login didn't work. Please try again.</p>
  <a class="discord" href="/dashboard/login">Log in with Discord</a>
  <p style="font-size:13px">Only your Discord name and avatar are read. <a href="https://mogitracker.com">About the bot</a></p>
</div>

<div class="app" id="app" hidden>
  <aside>
    <a class="brand" href="https://mogitracker.com"><span class="home-icon" aria-hidden="true">↩</span><span class="brand-name">Mogi Tracker</span></a>
    <nav>
      <a href="#overview" data-page="overview">Overview</a>
      <a href="#tracks" data-page="tracks">Tracks</a>
      <a href="#routes" data-page="routes">Routes</a>
      <a href="#mogis" data-page="mogis">Mogis</a>
      <a href="/dashboard/admin" id="admin-link" hidden>Admin</a>
    </nav>
    <div class="site">
      <a href="https://mogitracker.com">↩ Home</a>
      <a href="https://mogitracker.com/docs/">Docs</a>
    </div>
    <div class="live" id="live" hidden></div>
    <div class="me">
      <img class="avatar" id="avatar" alt="">
      <span class="name" id="name"></span>
      <form method="post" action="/dashboard/logout"><button>Log out</button></form>
    </div>
  </aside>
  <main>
    <div class="top">
      <h1 id="title">Overview</h1>
      <div class="tools">
        <input class="search" id="search" type="search" placeholder="Find a track" hidden>
        <div class="seg" id="modes"><button data-mode="12">12p</button><button data-mode="24">24p</button></div>
        <select id="month" aria-label="Period"></select>
      </div>
    </div>
    <div id="content"></div>
  </main>
</div>

<script>
"use strict";
const TITLES = { overview: "Overview", tracks: "Tracks", routes: "Routes", mogis: "Mogis" };
const state = { me: null, mode: 12, month: "all", page: "overview", sort: { key: "average", dir: 1 }, rows: [] };
const historyCache = new Map();
const $ = (id) => document.getElementById(id);

function esc(value) {
  return String(value).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
function fixed(value, digits) { return value == null ? "–" : value.toFixed(digits); }
function ordinal(n) {
  const s = ["th", "st", "nd", "rd"], v = n % 100;
  return n + (s[(v - 20) % 10] || s[v] || s[0]);
}
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function shortDate(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  const year = y === new Date().getFullYear() ? "" : " " + y;
  return d + " " + MONTHS[m - 1] + year;
}
function monthName(ym) {
  const [y, m] = ym.split("-").map(Number);
  return ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"][m - 1] + " " + y;
}

async function api(path) {
  const response = await fetch("/dashboard/api/" + path, { credentials: "same-origin" });
  if (response.status === 401) { showLogin(); throw new Error("logged out"); }
  if (!response.ok) throw new Error("HTTP " + response.status);
  return response.json();
}
function query(extra) {
  const params = new URLSearchParams({ mode: state.mode, month: state.month, ...extra });
  return params.toString();
}

function showLogin() {
  $("app").hidden = true;
  $("login").hidden = false;
  $("login-error").hidden = new URLSearchParams(location.search).get("login") !== "failed";
}

// A line chart as SVG. `values` are numbers; `lo`/`hi` the y range; `invert` puts lo at the top.
function lineChart(values, { lo, hi, invert = false, height = 180, labels = [] }) {
  const width = 600, padL = 30, padR = 6, padT = 8, padB = 8;
  const span = hi - lo || 1;
  const x = (i) => padL + (values.length < 2 ? (width - padL - padR) / 2 : (i * (width - padL - padR)) / (values.length - 1));
  const y = (v) => { const t = (v - lo) / span; return padT + (invert ? t : 1 - t) * (height - padT - padB); };
  const grid = labels.map((v) => `<line x1="${padL}" x2="${width}" y1="${y(v)}" y2="${y(v)}" stroke="#343944"/><text x="${padL - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`).join("");
  const points = values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const dots = values.length <= 40 ? values.map((v, i) => `<circle cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="3" fill="#5865f2"/>`).join("") : "";
  return `<svg class="chart" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" style="height:${height}px" role="img">${grid}<polyline fill="none" stroke="#5865f2" stroke-width="2" vector-effect="non-scaling-stroke" points="${points}"/>${dots}</svg>`;
}

function emptyMessage() {
  const when = state.month === "all" ? "" : " in " + monthName(state.month);
  return `<p class="empty">No completed ${state.mode}p mogis${when} yet. Start one in Discord with <b>/mogi_start</b>.</p>`;
}

async function renderOverview() {
  const data = await api("overview?" + query());
  if (!data.mogis) return emptyMessage();
  const scores = data.scores.map((s) => s.points);
  const top = Math.max(...scores, 10);
  const step = top > 120 ? 50 : 25;
  const labels = [];
  for (let v = 0; v <= top; v += step) labels.push(v);
  const most = Math.max(...data.spread, 1);
  const best = data.best;
  const trackRows = (list) => list.length
    ? list.map((t) => `<a class="row" href="#tracks" data-open="${esc(t.abbr)}"><span>${esc(t.abbr)} · ${esc(t.name)}</span><em>${fixed(t.average, 2)}</em></a>`).join("")
    : `<p class="empty" style="padding:6px 0">Race a track 3 times to rank it.</p>`;
  return `
    <div class="cards">
      <div class="card"><span>Mogis</span><b>${data.mogis}</b></div>
      <div class="card"><span>Average score</span><b>${fixed(data.average_points, 1)}</b></div>
      <div class="card"><span>Average place</span><b>${fixed(data.average_placement, 2)}</b></div>
      <div class="card"><span>Best score</span><b>${best.points}</b><span>${shortDate(best.date)}</span></div>
    </div>
    <div class="grid2">
      <div class="panel"><h2>Score per mogi</h2>${lineChart(scores, { lo: 0, hi: Math.ceil(top / step) * step, labels })}</div>
      <div class="panel"><h2>Placements</h2>
        <div class="dist">${data.spread.map((n, i) => `<div style="height:${(100 * n) / most}%" title="${ordinal(i + 1)}: ${n} races"></div>`).join("")}</div>
        <div class="distl">${data.spread.map((_, i) => `<span>${state.mode === 24 && i % 2 ? "" : i + 1}</span>`).join("")}</div>
      </div>
    </div>
    <div class="grid3">
      <div class="panel"><h2>Best tracks <a href="#tracks">All</a></h2>${trackRows(data.best_tracks)}</div>
      <div class="panel"><h2>Worst tracks <a href="#tracks">All</a></h2>${data.worst_tracks.length ? trackRows(data.worst_tracks) : `<p class="empty" style="padding:6px 0">Not enough ranked tracks yet.</p>`}</div>
      <div class="panel"><h2>Recent mogis <a href="#mogis">All</a></h2>${data.recent.map((m) => `<a class="row" href="#mogis" data-open="${m.id}"><span>${shortDate(m.date)}</span><em>${m.points} pts · ${fixed(m.average, 1)}</em></a>`).join("")}</div>
    </div>`;
}

function sortRows(rows) {
  const { key, dir } = state.sort;
  return [...rows].sort((a, b) => {
    const av = a[key], bv = b[key];
    const cmp = typeof av === "string" ? av.localeCompare(bv) : av - bv;
    return cmp * dir || a.abbr.localeCompare(b.abbr);
  });
}
function courseTable() {
  const needle = $("search").value.trim().toLowerCase();
  const rows = sortRows(state.rows).filter((r) => !needle || r.abbr.toLowerCase().includes(needle) || r.name.toLowerCase().includes(needle));
  if (!state.rows.length) return emptyMessage();
  if (!rows.length) return `<p class="empty">Nothing matches “${esc(needle)}”.</p>`;
  const arrow = (key) => state.sort.key === key ? (state.sort.dir > 0 ? " ▲" : " ▼") : "";
  const worstAvg = state.mode;
  return `<table><thead><tr>
      <th data-sort="abbr">${state.page === "routes" ? "Route" : "Track"}${arrow("abbr")}</th>
      <th class="num" data-sort="races">Races${arrow("races")}</th>
      <th class="num" data-sort="average">Avg${arrow("average")}</th>
      <th class="hide-sm"></th>
      <th class="num hide-sm" data-sort="best">Best${arrow("best")}</th>
      <th class="num hide-sm" data-sort="worst">Worst${arrow("worst")}</th>
    </tr></thead><tbody>${rows.map((r) => {
      const tone = r.average <= state.mode / 3 ? "good" : r.average > (state.mode * 7) / 12 ? "bad" : "";
      const width = Math.max(4, Math.round(120 * (1 - (r.average - 1) / (worstAvg - 1))));
      return `<tr class="item" data-abbr="${esc(r.abbr)}"><td><span class="abbr">${esc(r.abbr)}</span> <span class="hide-sm">${esc(r.name)}</span></td>
        <td class="num">${r.races}</td><td class="num ${tone}">${fixed(r.average, 2)}</td>
        <td class="hide-sm"><span class="bar" style="width:${width}px"></span></td>
        <td class="num hide-sm">${r.best}</td><td class="num hide-sm">${r.worst}</td></tr>`;
    }).join("")}</tbody></table>
    <p class="foot">Click a ${state.page === "routes" ? "route" : "track"} to view your placements over time.</p>`;
}
async function renderCourses() {
  state.rows = await api("courses?" + query({ kind: state.page === "routes" ? "route" : "track" }));
  return courseTable();
}
async function toggleCourse(tr) {
  const next = tr.nextElementSibling;
  if (next && next.classList.contains("detail")) { next.remove(); tr.classList.remove("open"); return; }
  const abbr = tr.dataset.abbr;
  const row = state.rows.find((r) => r.abbr === abbr);
  const key = state.mode + "|" + state.month + "|" + abbr;
  if (!historyCache.has(key)) historyCache.set(key, await api("history?" + query({ abbr })));
  const points = historyCache.get(key);
  const labels = state.mode === 12 ? [1, 4, 8, 12] : [1, 8, 16, 24];
  const detail = document.createElement("tr");
  detail.className = "detail";
  detail.innerHTML = `<td colspan="6"><div><b>${esc(row ? row.name : abbr)}</b></div>${points.length ? lineChart(points.map((p) => p.placement), { lo: 1, hi: state.mode, invert: true, height: 140, labels }) : ""}
    <small>${points.length} races, oldest on the left${points.length ? ` (${shortDate(points[0].date)} to ${shortDate(points[points.length - 1].date)})` : ""}. Best ${row ? row.best : "–"} · worst ${row ? row.worst : "–"}.</small></td>`;
  tr.after(detail);
  tr.classList.add("open");
}

async function renderMogis() {
  const rows = await api("mogis?" + query());
  if (!rows.length) return emptyMessage();
  return `<table><thead><tr><th>Date</th><th class="num">Score</th><th class="num">Avg</th><th class="num hide-sm">Best</th><th class="num hide-sm">Worst</th></tr></thead>
    <tbody>${rows.map((m) => `<tr class="item" data-mogi="${m.id}"><td>${shortDate(m.date)}</td><td class="num">${m.points}</td><td class="num">${fixed(m.average, 2)}</td><td class="num hide-sm">${m.best}</td><td class="num hide-sm">${m.worst}</td></tr>`).join("")}</tbody></table>
    <p class="foot">Click a mogi to see its races.</p>`;
}
async function toggleMogi(tr) {
  const next = tr.nextElementSibling;
  if (next && next.classList.contains("detail")) { next.remove(); tr.classList.remove("open"); return; }
  const mogi = await api("mogi/" + tr.dataset.mogi);
  const detail = document.createElement("tr");
  detail.className = "detail";
  detail.innerHTML = `<td colspan="5"><div class="races">${mogi.races.map((r) => `<div><span>${r.number}. <b>${esc(r.abbr)}</b></span><em>${ordinal(r.placement)} · ${r.points}</em></div>`).join("")}</div></td>`;
  tr.after(detail);
  tr.classList.add("open");
}

let renderToken = 0;
async function render() {
  const token = ++renderToken;
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("on", a.dataset.page === state.page));
  document.querySelectorAll("#modes button").forEach((b) => b.classList.toggle("on", Number(b.dataset.mode) === state.mode));
  $("title").textContent = TITLES[state.page];
  const courses = state.page === "tracks" || state.page === "routes";
  $("search").hidden = !courses;
  $("search").placeholder = state.page === "routes" ? "Find a route" : "Find a track";
  const months = state.me.modes[state.mode].months;
  if (state.month !== "all" && !months.includes(state.month)) state.month = "all";
  $("month").innerHTML = `<option value="all">All time</option>` + months.map((m) => `<option value="${m}">${monthName(m)}</option>`).join("");
  $("month").value = state.month;
  let html;
  try {
    html = await ({ overview: renderOverview, tracks: renderCourses, routes: renderCourses, mogis: renderMogis })[state.page]();
  } catch (error) {
    if (error.message === "logged out") return;
    html = `<p class="empty">Couldn't load your stats. Please refresh the page.</p>`;
  }
  if (token !== renderToken) return;
  $("content").innerHTML = html;
  if (state.pendingOpen) {
    const target = document.querySelector(`[data-abbr="${CSS.escape(state.pendingOpen)}"], [data-mogi="${CSS.escape(state.pendingOpen)}"]`);
    state.pendingOpen = null;
    if (target) { target.scrollIntoView({ block: "center" }); target.click(); }
  }
}

function renderLive() {
  const live = state.me.live;
  $("live").hidden = !live;
  if (live) $("live").innerHTML = `<b>●</b> Mogi in progress (${live.gamemode}p) · race ${Math.min(live.races + 1, live.max_races)} of ${live.max_races} · ${live.points} pts`;
}

function pageFromHash() {
  const page = location.hash.slice(1);
  return TITLES[page] ? page : "overview";
}

async function start() {
  try {
    state.me = await api("me");
  } catch (error) {
    if (error.message !== "logged out") { showLogin(); $("login-error").hidden = false; }
    return;
  }
  if (location.search) history.replaceState(null, "", location.pathname + location.hash);
  $("login").hidden = true;
  $("app").hidden = false;
  $("avatar").src = state.me.user.avatar;
  $("name").textContent = state.me.user.name;
  $("admin-link").hidden = !state.me.admin;
  if (!state.me.modes["12"].track_mogis && state.me.modes["24"].track_mogis) state.mode = 24;
  state.page = pageFromHash();
  renderLive();
  render();
}

window.addEventListener("hashchange", () => { state.page = pageFromHash(); render(); });
$("modes").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  state.mode = Number(button.dataset.mode);
  render();
});
$("month").addEventListener("change", () => { state.month = $("month").value; render(); });
$("search").addEventListener("input", () => { if (state.rows) $("content").innerHTML = courseTable(); });
$("content").addEventListener("click", (event) => {
  const header = event.target.closest("th[data-sort]");
  if (header) {
    const key = header.dataset.sort;
    state.sort = { key, dir: state.sort.key === key ? -state.sort.dir : (key === "races" ? -1 : 1) };
    $("content").innerHTML = courseTable();
    return;
  }
  const link = event.target.closest("[data-open]");
  if (link) { state.pendingOpen = link.dataset.open; return; }
  const course = event.target.closest("tr.item[data-abbr]");
  if (course) { toggleCourse(course).catch(() => {}); return; }
  const mogi = event.target.closest("tr.item[data-mogi]");
  if (mogi) toggleMogi(mogi).catch(() => {});
});
// Keep the "mogi in progress" box current while the tab is open.
setInterval(async () => {
  if (document.hidden || !state.me) return;
  try {
    const before = state.me.modes;
    state.me = await api("me");
    renderLive();
    // A mogi finished in Discord: drop cached track histories so opened charts include it.
    if (["12", "24"].some((mode) => before[mode].track_mogis !== state.me.modes[mode].track_mogis)) historyCache.clear();
  } catch (error) { /* try again next time */ }
}, 60000);

start();
</script>
</body>
</html>
"""

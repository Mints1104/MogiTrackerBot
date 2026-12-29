"""The web dashboard page (/dashboard). One page: a Discord login screen, or the dashboard itself, which loads
its data from /dashboard/api/*. On desktop it has a sidebar; under 760px wide the sidebar turns into a tab bar
and everything stacks into one column."""

from mogi_tracker.overlay_tab import OVERLAY_TAB_CSS, OVERLAY_TAB_JS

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
.head { display: flex; align-items: center; justify-content: space-between; padding: 0 4px 16px 10px; }
.brand { font-weight: 600; text-decoration: none; display: flex; align-items: center; gap: 8px; }
.brand:hover .brand-name { text-decoration: underline; text-underline-offset: 4px; }
.home-icon { display: none; color: var(--muted); }
.site { margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--line); display: flex; flex-direction: column; gap: 2px; }
nav a, .site a { display: flex; align-items: center; gap: 12px; }
.icn { width: 20px; height: 20px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.fold { display: grid; padding: 6px; border: 0; border-radius: 8px; background: none; color: var(--muted); cursor: pointer; }
.fold:hover { background: var(--raised); color: var(--text); }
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
.panel h2 small { font: 400 13px Barlow, sans-serif; color: var(--muted); }
.practice { margin-top: 12px; }
.practice tbody tr:last-child td { border: 0; }
.practice td a { text-decoration: none; }
.practice td a:hover { text-decoration: underline; }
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
.chart { position: relative; padding-left: 30px; }
.chart svg { display: block; width: 100%; height: 100%; overflow: visible; }
.chart span { position: absolute; left: 0; width: 24px; text-align: right; color: var(--muted); font-size: 11px; line-height: 1; transform: translateY(-50%); }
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
.course { display: flex; align-items: center; gap: 14px; }
.course b { display: block; font-weight: 600; line-height: 1.3; }
.course small { color: var(--muted); font-size: 13px; }
.icon { width: 60px; height: 46px; flex: none; display: grid; place-items: center; }
.icon.pair { width: 98px; grid-template-columns: 44px 10px 44px; color: var(--muted); }
.icon img { max-width: 100%; max-height: 100%; display: block; }
.versus { position: relative; height: 8px; min-width: 120px; }
.versus::before { content: ""; position: absolute; left: 50%; top: -6px; bottom: -6px; width: 1px; background: var(--muted); opacity: .6; }
.versus i { position: absolute; top: 0; bottom: 0; border-radius: 3px; }
.versus i.good { left: 50%; background: var(--good); }
.versus i.bad { right: 50%; background: var(--bad); }
.gap { color: var(--muted); font-size: 13px; white-space: nowrap; }
.bar.lost { display: block; background: var(--bad); }
tr.open td, tr.detail td { background: var(--raised); }
tr.detail td { padding: 6px 12px 14px; }
.detail small { color: var(--muted); }
.races { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 4px 16px; font-size: 14px; }
.races div { display: flex; justify-content: space-between; border-bottom: 1px solid var(--line); padding: 4px 0; }
.races em { color: var(--muted); font-style: normal; }
.edit { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 8px 28px; font-size: 14px; padding-top: 6px; }
.edit div { display: grid; grid-template-columns: 22px 1fr 62px 52px; gap: 8px; align-items: center; }
.edit span { color: var(--muted); }
.edit input { width: 100%; min-width: 0; background: var(--ground); border: 1px solid var(--line); border-radius: 6px; padding: 5px 8px; }
.edit input.changed { border-color: var(--accent); }
.edit input.wrong { border-color: var(--bad); }
.actions { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-top: 14px; font-size: 14px; }
.actions button, dialog button { background: var(--line); border: 0; border-radius: 8px; padding: 6px 14px; cursor: pointer; }
.actions .save { background: var(--accent); color: #fff; }
.actions button:disabled { opacity: .45; cursor: default; }
.actions .delete { background: none; color: var(--bad); margin-left: auto; }
.automode > div:not(:empty) { margin-bottom: 12px; }
.automode p { margin: 0 0 10px; }
.automode ol { padding-left: 20px; line-height: 1.9; }
.automode .panel + .panel { margin-top: 12px; }
.new { margin-left: 6px; padding: 1px 8px; border-radius: 99px; background: var(--accent); color: #fff; font-size: 11px; font-weight: 600; }
.automode .needs { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0 16px; padding: 0; list-style: none; }
.needs li { padding: 3px 12px; border: 1px solid var(--line); border-radius: 99px; color: var(--muted); font-size: 13px; }
.setup { display: grid; grid-template-columns: minmax(0, 1fr) 250px; gap: 26px; align-items: start; margin-bottom: 16px; }
.setup ol { margin: 0; }
.obs { padding: 10px; border: 1px solid var(--line); border-radius: 10px; background: var(--ground); font-size: 13px; }
.obs small { color: var(--muted); }
.obs i { display: block; margin-top: 6px; padding: 5px; border-radius: 4px; background: #3c404d; font-style: normal; text-align: center; }
.obs span { display: grid; grid-template-columns: 1fr 30px; gap: 6px; }
.obs .hot { outline: 2px solid #f0b429; }
.automode #auto-check video { max-width: 760px; }
.fixes { margin: 0 0 14px; padding-left: 20px; line-height: 1.9; color: var(--muted); }
.fixes b { color: var(--text); }
.automode button, .fix button { background: var(--line); border: 0; border-radius: 8px; padding: 6px 14px; cursor: pointer; }
.start { display: flex; flex-wrap: wrap; gap: 10px; margin: 14px 0 12px; }
.automode .start button { padding: 10px 26px; font-size: 16px; font-weight: 600; }
.automode .where { margin: 0; font-size: 14px; }
.where b { color: var(--text); }
.automode .small { padding: 3px 12px; font-size: 14px; }
.automode .save { background: var(--accent); color: #fff; }
.automode button:disabled { opacity: .45; cursor: default; }
.automode tbody tr:last-child td { border: 0; }
.automode .ok { color: var(--good); } .automode .unsure { color: #f0b429; }
.strip { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 16px; }
.strip button { margin-left: auto; }
.strip button + button { margin-left: 0; }
.panel.warn { border: 1px solid #f0b429; }
.racing { display: grid; grid-template-columns: 260px minmax(0, 1fr); gap: 12px; align-items: start; }
.racing .panel { margin: 0 !important; }
.now { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; text-align: center; min-height: 260px; }
.now h2 { display: block; margin: 0; font-size: 22px; }
.now small { color: var(--muted); }
.now .icon { width: 150px; height: 110px; }
.now .icon.pair { width: 210px; grid-template-columns: 92px 14px 92px; }
.automode .shot { display: block; margin-left: auto; padding: 0; background: none; border-radius: 6px; }
.shot img { display: block; width: 80px; height: 45px; border: 1px solid var(--line); border-radius: 6px; }
.shot:hover img { border-color: var(--text); }
.automode h2 button { font: 400 15px Barlow, "Segoe UI", sans-serif; }
dialog.shots { width: min(1180px, 95vw); max-width: none; padding: 18px; }
.shots-top { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 12px; }
.shots-pictures.many { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.shots figure { margin: 0; }
.shots figcaption { margin-bottom: 6px; color: var(--muted); font-size: 13px; }
.shots img { display: block; width: 100%; aspect-ratio: 16 / 9; border-radius: 8px; }
.shots .actions button:disabled { opacity: .45; cursor: default; }
.shots-move { display: flex; gap: 10px; margin-left: auto; }
dialog .shots-note { margin: 12px 0 0; font-size: 13px; }
@media (max-width: 760px) { .shots-pictures.many { grid-template-columns: minmax(0, 1fr); } .shot img { width: 48px; height: 27px; } }
@media (max-width: 1150px) {
  .racing { grid-template-columns: minmax(0, 1fr); }
  .now { min-height: 0; }
}
@media (max-width: 900px) {
  .setup { grid-template-columns: minmax(0, 1fr); }
  .obs { max-width: 280px; }
}
.teamscores table { width: auto; }
.teamscores .own { color: var(--good); }
.teamscores input, .teamscores select { width: 90px; background: var(--ground); border: 1px solid var(--line); border-radius: 6px; padding: 3px 8px; }
.automode .format { display: inline-block; margin: 0 0 0 12px; font-size: 14px; font-weight: 400; color: var(--muted); }
.teamscores .format select { width: auto; color: var(--text, #fff); }
.teamscores details { margin-top: 12px; }
.teamscores .player { display: block; height: 30px; filter: invert(1); mix-blend-mode: screen; }
.teamscores p .player { display: inline-block; vertical-align: middle; }
.teamscores .you td { color: var(--good); }
.lounge input[data-lounge-name] { width: min(210px, 34vw); }
.lounge .todo { border-color: #f0b429; }
.lounge .team td { padding-top: 14px; color: var(--muted); font-size: 14px; }
.lounge .format input { width: 52px; color: var(--text); }
.automode textarea { font: inherit; width: 100%; margin: 10px 0; background: var(--ground); border: 1px solid var(--line); border-radius: 6px; padding: 8px; resize: vertical; }
.fix { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.fix input, .fix select { width: 260px; max-width: 100%; background: var(--ground); border: 1px solid var(--line); border-radius: 6px; padding: 5px 8px; }
.fix input[type=number] { width: 84px; }
.fix .delete { background: none; color: var(--bad); }
.fix .danger { background: #da373c; color: #fff; }
.automode label { display: block; margin-bottom: 10px; }
.automode video { display: block; width: 100%; max-width: 420px; margin: 10px 0; border-radius: 8px; }
.status { color: var(--muted); }
#notice { margin: 0 0 12px; }
#notice:empty { margin: 0; }
.status.ok { color: var(--good); } .status.err { color: var(--bad); }
dialog { background: var(--raised); color: var(--text); border: 1px solid var(--line); border-radius: 12px; padding: 20px; max-width: 380px; }
dialog::backdrop { background: rgba(0, 0, 0, .6); }
dialog h2 { font-size: 20px; }
dialog p { color: var(--muted); margin: 6px 0 18px; }
dialog form { display: flex; justify-content: flex-end; gap: 10px; }
dialog .danger { background: #da373c; color: #fff; }
.good { color: var(--good); } .bad { color: var(--bad); }
.foot { color: var(--muted); font-size: 13px; margin-top: 24px; }

/* The sidebar once collapsed: icons only, whose names show beside them when pointed at. */
@media (min-width: 761px) {
  .folded { grid-template-columns: 64px 1fr; }
  .folded aside { padding-inline: 10px; z-index: 2; }
  .folded .head { justify-content: center; padding-inline: 0; }
  .folded .brand, .folded .live, .folded .me .name, .folded .me form { display: none; }
  .folded nav a, .folded .site a { position: relative; justify-content: center; padding: 10px 0; }
  .folded .label { position: absolute; left: 100%; margin-left: 8px; padding: 3px 10px; border: 1px solid var(--line); border-radius: 6px; background: var(--ground); color: var(--text); font-size: 13px; white-space: nowrap; opacity: 0; pointer-events: none; }
  .folded a:hover .label, .folded a:focus-visible .label { opacity: 1; }
  .folded .new { position: absolute; top: 6px; right: 8px; width: 8px; height: 8px; margin: 0; padding: 0; font-size: 0; }
  .folded .me { justify-content: center; padding-inline: 0; }
  .folded main { max-width: 1276px; }
}
/* Big screens. Tracks, Routes and Mogis stay narrow, because wider tables would only have bigger gaps. */
@media (min-width: 1700px) {
  main:has(.lists), main:has(#auto-teams:not(:empty)) { max-width: 1720px; }
  .lists { display: grid; grid-template-columns: minmax(0, 6fr) minmax(0, 5fr); column-gap: 12px; }
  .lists > :only-child { grid-column: 1 / -1; }
  .lists .practice :is(th, td) { padding: 7px 8px; font-size: 14px; white-space: nowrap; }
  .lists .practice h2 { margin-bottom: 0; }
  /* Auto mode: the races on the left, and the scores and Lounge table on the right. */
  .automode:has(> #auto-teams:not(:empty)) { display: grid; grid-template-columns: minmax(0, 1fr) 460px; grid-template-rows: repeat(4, auto) 1fr auto; column-gap: 12px; align-items: start; }
  .automode > div { grid-column: 1 / -1; min-width: 0; }
  .automode > #auto-main { grid-area: 4 / 1 / 6 / 2; }
  .automode > #auto-teams { grid-area: 4 / 2; }
  .automode > #auto-table { grid-area: 5 / 2; }
  .automode .teamscores table { width: 100%; }
}
__OVERLAY_TAB_CSS__
@media (max-width: 760px) {
  .app { display: block; }
  .head { flex: 1; padding: 0; }
  .fold, .icn { display: none; }
  aside { position: sticky; top: 0; z-index: 2; height: auto; flex-direction: row; flex-wrap: wrap; align-items: center; padding: 12px 16px 0; background: var(--ground); border-right: 0; border-bottom: 1px solid var(--line); }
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
  .course { gap: 10px; }
  .icon { width: 48px; height: 38px; }
  .icon.pair { width: 80px; grid-template-columns: 35px 10px 35px; }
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
    <div class="head">
      <a class="brand" href="https://mogitracker.com"><span class="home-icon" aria-hidden="true">↩</span><span class="brand-name">Mogi Tracker</span></a>
      <button type="button" class="fold" id="fold" aria-label="Sidebar"><svg class="icn" viewBox="0 0 24 24" aria-hidden="true"><path d="M5.5 4h13A2.5 2.5 0 0 1 21 6.5v11a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5v-11A2.5 2.5 0 0 1 5.5 4M9 4v16"/></svg></button>
    </div>
    <nav>
      <a href="#overview" data-page="overview"><svg class="icn" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20v-9M10 20V4M16 20v-7M22 20H2"/></svg><span class="label">Overview</span></a>
      <a href="#tracks" data-page="tracks"><svg class="icn" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 21V4h14l-3 4.5 3 4.5H5"/></svg><span class="label">Tracks</span></a>
      <a href="#routes" data-page="routes"><svg class="icn" viewBox="0 0 24 24" aria-hidden="true"><path d="M8.5 19H15a3.5 3.5 0 0 0 0-7H9a3.5 3.5 0 0 1 0-7h6.5M3.5 19a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0M15.5 5a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0"/></svg><span class="label">Routes</span></a>
      <a href="#mogis" data-page="mogis"><svg class="icn" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6h12M9 12h12M9 18h12M4 6h.01M4 12h.01M4 18h.01"/></svg><span class="label">Mogis</span></a>
      <a href="#auto" data-page="auto" id="auto-link" hidden><svg class="icn" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h9a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2M15 10.5 22 7v10l-7-3.5"/></svg><span class="label">Auto mode</span><span class="new" id="auto-new" hidden>New</span></a>
      <a href="#overlay" data-page="overlay"><svg class="icn" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 5h18v14H3zM6 15.5h12M6 12.5h5"/></svg><span class="label">Overlay</span></a>
      <a href="/dashboard/admin" id="admin-link" hidden><svg class="icn" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 4.5 6v5.5c0 4.5 3 7.8 7.5 9.5 4.5-1.7 7.5-5 7.5-9.5V6z"/></svg><span class="label">Admin</span></a>
    </nav>
    <div class="site">
      <a href="https://mogitracker.com"><svg class="icn" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 11.5 12 4l9 7.5M5.5 9.5V20h13V9.5"/></svg><span class="label">Home</span></a>
      <a href="https://mogitracker.com/docs/"><svg class="icn" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 6.5C10 5 7 4.5 3 4.5V18c4 0 7 .5 9 2 2-1.5 5-2 9-2V4.5c-4 0-7 .5-9 2zM12 6.5V20"/></svg><span class="label">Docs</span></a>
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
    <p class="status ok" id="notice" role="status"></p>
    <div id="content"></div>
  </main>
</div>

<datalist id="courses"></datalist>
<dialog id="confirm" aria-labelledby="confirm-title">
  <h2 id="confirm-title">Delete this mogi?</h2>
  <p id="confirm-text"></p>
  <form method="dialog"><button value="no" autofocus>Keep it</button><button value="yes" class="danger">Delete mogi</button></form>
</dialog>

<script>
"use strict";
const TITLES = { overview: "Overview", tracks: "Tracks", routes: "Routes", mogis: "Mogis", auto: "Auto mode", overlay: "Overlay" };
const state = { me: null, mode: 12, month: "all", page: "overview", sort: { key: "average", dir: 1 }, rows: [] };
const historyCache = new Map();
const $ = (id) => document.getElementById(id);

// Collapses the sidebar to icons, or opens it again. Each browser remembers its own.
const SIDEBAR_KEY = "sidebar";
function setSidebar(folded) {
  $("app").classList.toggle("folded", folded);
  $("fold").title = folded ? "Open sidebar" : "Collapse sidebar";
  $("fold").setAttribute("aria-expanded", String(!folded));
}
setSidebar(localStorage.getItem(SIDEBAR_KEY) === "folded");
$("fold").addEventListener("click", () => {
  const folded = !$("app").classList.contains("folded");
  setSidebar(folded);
  localStorage.setItem(SIDEBAR_KEY, folded ? "folded" : "open");
});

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

async function api(path, options) {
  const response = await fetch("/dashboard/api/" + path, { credentials: "same-origin", ...options });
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
  if (location.hash) sessionStorage.setItem("open", location.hash);  // logging in comes back without it
}

// A line chart as SVG. `values` are numbers; `lo`/`hi` the y range; `invert` puts lo at the top.
function lineChart(values, { lo, hi, invert = false, height = 180, labels = [] }) {
  const width = 600, padX = 6, padY = 8;
  const span = hi - lo || 1;
  const x = (i) => (values.length < 2 ? width / 2 : padX + (i * (width - padX * 2)) / (values.length - 1)).toFixed(1);
  const y = (v) => { const t = (v - lo) / span; return (padY + (invert ? t : 1 - t) * (height - padY * 2)).toFixed(1); };
  // The SVG stretches to fit the page, which would stretch its text and circles too. So the labels are HTML, and the dots are
  // lines with no length and round ends.
  const line = `fill="none" stroke="#5865f2" vector-effect="non-scaling-stroke"`;
  const names = labels.map((v) => `<span style="top:${y(v)}px">${v}</span>`).join("");
  const grid = labels.map((v) => `<line x1="0" x2="${width}" y1="${y(v)}" y2="${y(v)}" stroke="#343944"/>`).join("");
  const points = values.map((v, i) => `${x(i)},${y(v)}`);
  const dots = values.length <= 40 ? `<path ${line} stroke-width="6" stroke-linecap="round" d="${points.map((point) => `M${point}h0`).join("")}"/>` : "";
  return `<div class="chart" style="height:${height}px">${names}<svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img">${grid}<polyline ${line} stroke-width="2" points="${points.join(" ")}"/>${dots}</svg></div>`;
}

function emptyMessage() {
  const when = state.month === "all" ? "" : " in " + monthName(state.month);
  return `<p class="empty">No completed ${state.mode}p mogis${when} yet. Start one in Discord with <b>/mogi_start</b>.</p>`;
}

// The tracks costing the most points, over the last `days` unless a month is picked; `lost` is measured against `average_points` per race.
function practicePanel({ days, average_points, tracks }) {
  if (!tracks.length) return "";
  const most = tracks[0].lost;
  const rows = tracks.map((t) => `<tr><td><a href="#tracks" data-open="${esc(t.abbr)}"><span class="abbr">${esc(t.abbr)}</span> <span class="hide-sm">${esc(t.name)}</span></a></td><td class="num">${t.races}</td><td class="num hide-sm">${fixed(t.average, 1)}</td><td class="num">${fixed(t.points, 1)}</td><td class="hide-sm"><span class="bar lost" style="width:${(100 * t.lost) / most}%"></span></td><td class="num bad">−${Math.round(t.lost)}</td></tr>`).join("");
  return `
    <div class="panel practice"><h2>Practise these <small>${days ? `Last ${days} days · your` : "Your"} average: ${fixed(average_points, 1)} pts per race</small></h2>
      <table><thead><tr><th>Track</th><th class="num">Races</th><th class="num hide-sm">Avg place</th><th class="num">Pts per race</th><th class="hide-sm" style="width:30%"></th><th class="num">Points lost</th></tr></thead><tbody>${rows}</tbody></table>
    </div>`;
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
    <div class="lists"><div class="grid3">
      <div class="panel"><h2>Best tracks <a href="#tracks">All</a></h2>${trackRows(data.best_tracks)}</div>
      <div class="panel"><h2>Worst tracks <a href="#tracks">All</a></h2>${data.worst_tracks.length ? trackRows(data.worst_tracks) : `<p class="empty" style="padding:6px 0">Not enough ranked tracks yet.</p>`}</div>
      <div class="panel"><h2>Recent mogis <a href="#mogis">All</a></h2>${data.recent.map((m) => `<a class="row" href="#mogis" data-open="${m.id}"><span>${shortDate(m.date)}</span><em>${m.points} pts · ${fixed(m.average, 1)}</em></a>`).join("")}</div>
    </div>
    ${practicePanel(data.practice)}</div>`;
}

function sortRows(rows) {
  const { key, dir } = state.sort;
  return [...rows].sort((a, b) => {
    const av = a[key], bv = b[key];
    const cmp = typeof av === "string" ? av.localeCompare(bv) : av - bv;
    return cmp * dir || a.abbr.localeCompare(b.abbr);
  });
}
// A track's icon, or a route's start and end icons. Any that don't load are hidden, keeping their space.
function courseIcon(abbr) {
  const ends = abbr.split("→");
  const images = ends.map((end) => `<img src="/icons/${encodeURIComponent(end)}.png?v=2" alt="" loading="lazy">`);
  return `<div class="icon${ends.length > 1 ? " pair" : ""}">${images.join("<span>›</span>")}</div>`;
}
function courseTable() {
  const needle = $("search").value.trim().toLowerCase();
  const rows = sortRows(state.rows).filter((r) => !needle || r.abbr.toLowerCase().includes(needle) || r.name.toLowerCase().includes(needle));
  if (!state.rows.length) return emptyMessage();
  if (!rows.length) return `<p class="empty">Nothing matches “${esc(needle)}”.</p>`;
  const arrow = (key) => state.sort.key === key ? (state.sort.dir > 0 ? " ▲" : " ▼") : "";
  const noun = state.page === "routes" ? "route" : "track";
  // Average place over every race listed here, before the search narrows it down.
  const overall = state.rows.reduce((sum, r) => sum + r.average * r.races, 0) / state.rows.reduce((sum, r) => sum + r.races, 0);
  return `<table><thead><tr>
      <th data-sort="abbr">${state.page === "routes" ? "Route" : "Track"}${arrow("abbr")}</th>
      <th class="num" data-sort="races">Races${arrow("races")}</th>
      <th class="num" data-sort="average">Avg${arrow("average")}</th>
      <th class="hide-sm" style="width:26%;text-align:center">Compared with your ${noun} average (${fixed(overall, 2)})</th>
      <th class="hide-sm"></th>
    </tr></thead><tbody>${rows.map((r) => {
      const gap = overall - r.average;  // above 0 is better: a lower place
      const size = Math.abs(gap).toFixed(1);
      const tone = size === "0.0" ? "" : gap > 0 ? "good" : "bad";
      // The bar is full at 3 places from the average in 12p, 6 in 24p.
      const width = Math.min(50, (50 * Math.abs(gap)) / (state.mode / 4));
      return `<tr class="item" data-abbr="${esc(r.abbr)}"><td><div class="course">${courseIcon(r.abbr)}<div><b>${esc(r.name)}</b><small>${esc(r.abbr)}</small></div></div></td>
        <td class="num">${r.races}</td><td class="num ${tone}">${fixed(r.average, 2)}</td>
        <td class="hide-sm"><div class="versus">${tone && `<i class="${tone}" style="width:${width.toFixed(1)}%"></i>`}</div></td>
        <td class="gap hide-sm">${tone ? `${size} ${gap > 0 ? "better" : "worse"}` : "about the same"}</td></tr>`;
    }).join("")}</tbody></table>
    <p class="foot">Click a ${noun} to view your placements over time.</p>`;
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
  detail.innerHTML = `<td colspan="5"><div><b>${esc(row ? row.name : abbr)}</b></div>${points.length ? lineChart(points.map((p) => p.placement), { lo: 1, hi: state.mode, invert: true, height: 140, labels }) : ""}
    <small>${points.length} races, oldest on the left${points.length ? ` (${shortDate(points[0].date)} to ${shortDate(points[points.length - 1].date)})` : ""}. Best ${row ? row.best : "–"} · worst ${row ? row.worst : "–"}.</small></td>`;
  tr.after(detail);
  tr.classList.add("open");
}

async function renderMogis() {
  const rows = await api("mogis?" + query());
  if (!rows.length) return emptyMessage();
  return `<table><thead><tr><th>Date</th><th class="num">Score</th><th class="num">Avg</th><th class="num hide-sm">Best</th><th class="num hide-sm">Worst</th></tr></thead>
    <tbody>${rows.map((m) => `<tr class="item" data-mogi="${m.id}"><td>${shortDate(m.date)}</td><td class="num">${m.points}</td><td class="num">${fixed(m.average, 2)}</td><td class="num hide-sm">${m.best}</td><td class="num hide-sm">${m.worst}</td></tr>`).join("")}</tbody></table>
    <p class="foot">Click a mogi to see, edit or delete it.</p>`;
}
async function toggleMogi(tr) {
  const next = tr.nextElementSibling;
  if (next && next.classList.contains("detail")) {
    // Closing would lose unsaved changes, so an open editor needs Save or Cancel first.
    if (next.querySelector(".edit")) return;
    next.remove(); tr.classList.remove("open"); return;
  }
  const mogi = await api("mogi/" + tr.dataset.mogi);
  // A second click while that loaded may have opened it already.
  if (tr.classList.contains("open")) return;
  const detail = document.createElement("tr");
  detail.className = "detail";
  detail.innerHTML = `<td colspan="5"></td>`;
  tr.after(detail);
  tr.classList.add("open");
  showRaces(tr, detail, mogi);
}

// Screenshots from auto mode, which are only in the browser it ran in (see auto_js/screenshots.js).
let viewShots;
async function addShots(mogi, button) {
  if (!state.me.auto) return;
  const { createViewer, shotsOf } = await import("/dashboard/auto/screenshots.js");
  const shots = await shotsOf(mogi.id);
  button.hidden = !mogi.races.some((race) => shots.has(race.id));
  button.onclick = () => (viewShots ??= createViewer({ esc, ordinal }))(mogi, shots);
}

const mogiScore = (races) => races.reduce((sum, r) => sum + r.points, 0);

function showRaces(tr, detail, mogi, message = "") {
  const cell = detail.firstElementChild;
  cell.innerHTML = `<div class="races">${mogi.races.map((r) => `<div><span>${r.number}. <b>${esc(r.abbr)}</b></span><em>${ordinal(r.placement)} · ${r.points}</em></div>`).join("")}</div>
    <div class="actions"><button type="button" class="start">Edit</button><button type="button" class="pictures" hidden>Screenshots</button><span class="status ok" role="status">${esc(message)}</span><button type="button" class="delete">Delete mogi</button></div>`;
  const status = cell.querySelector(".status");
  addShots(mogi, cell.querySelector(".pictures")).catch((error) => console.warn("Couldn't get the screenshots:", error));
  const fail = (text) => { status.className = "status err"; status.textContent = text; };
  cell.querySelector(".start").onclick = () => editRaces(tr, detail, mogi).catch(() => fail("Couldn't open the editor. Please try again."));
  cell.querySelector(".delete").onclick = () => deleteMogi(tr, mogi).catch(() => fail("Couldn't delete this mogi. Please try again."));
}

// Every track and route, and the points tables. Loaded the first time someone edits.
let editOptions = null;
async function loadEditOptions() {
  if (editOptions) return editOptions;
  const { courses, points } = await api("edit_options");
  const byText = new Map();
  for (const [abbr, name] of Object.entries(courses)) byText.set(name.toLowerCase(), abbr);
  for (const abbr of Object.keys(courses)) byText.set(abbr.toLowerCase(), abbr);
  $("courses").innerHTML = Object.entries(courses).map(([abbr, name]) => `<option value="${esc(abbr)}">${esc(name)}</option>`).join("");
  return editOptions = { byText, points, courses };
}

async function editRaces(tr, detail, mogi) {
  const { byText, points } = await loadEditOptions();
  const table = points[mogi.gamemode];
  const cell = detail.firstElementChild;
  cell.innerHTML = `<div class="edit">${mogi.races.map((r) => `<div><span>${r.number}.</span><input list="courses" value="${esc(r.abbr)}" autocomplete="off" aria-label="Race ${r.number} track"><input type="number" min="1" max="${mogi.gamemode}" value="${r.placement}" aria-label="Race ${r.number} placement"><span></span></div>`).join("")}</div>
    <div class="actions"><button type="button" class="save">Save</button><button type="button" class="cancel">Cancel</button><span class="status" role="status"></span></div>`;
  const form = cell.querySelector(".edit"), save = cell.querySelector(".save"), cancel = cell.querySelector(".cancel"), status = cell.querySelector(".status");

  function read() {
    let error = "", total = 0;
    const changes = [];
    [...form.children].forEach((row, i) => {
      const race = mogi.races[i];
      const [track, place] = row.querySelectorAll("input");
      const text = track.value.trim();
      const abbr = text === race.abbr ? text : byText.get(text.toLowerCase());
      const placement = Number(place.value);
      const placeOk = Number.isInteger(placement) && placement >= 1 && placement <= mogi.gamemode;
      const newTrack = Boolean(abbr) && abbr !== race.abbr, newPlace = placeOk && placement !== race.placement;
      track.classList.toggle("wrong", !abbr);
      track.classList.toggle("changed", newTrack);
      place.classList.toggle("wrong", !placeOk);
      place.classList.toggle("changed", newPlace);
      track.setAttribute("aria-invalid", !abbr);
      place.setAttribute("aria-invalid", !placeOk);
      row.lastElementChild.textContent = placeOk ? table[placement - 1] + " pts" : "–";
      if (placeOk) total += table[placement - 1];
      if (!error && !abbr) error = `Race ${race.number}: pick a track or route from the list.`;
      if (!error && !placeOk) error = `Race ${race.number}: placement must be 1 to ${mogi.gamemode}.`;
      if (newTrack || newPlace) changes.push({ number: race.number, placement, ...(newTrack ? { abbr } : {}) });
    });
    return { error, total, changes };
  }
  function check() {
    const { error, total, changes } = read();
    save.disabled = Boolean(error) || !changes.length;
    status.className = "status" + (error ? " err" : "");
    status.textContent = error || (changes.length ? `New score: ${total} (was ${mogiScore(mogi.races)})` : "");
  }

  form.oninput = check;
  cancel.onclick = () => { showRaces(tr, detail, mogi); cell.querySelector(".start").focus(); };
  save.onclick = async () => {
    const { changes } = read();
    const controls = [save, cancel, ...form.querySelectorAll("input")];
    controls.forEach((control) => { control.disabled = true; });
    let saved;
    try {
      saved = await api("mogi/" + mogi.id, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ races: changes }) });
    } catch (error) {
      controls.forEach((control) => { control.disabled = false; });
      status.className = "status err";
      status.textContent = error.message === "HTTP 404" ? "This mogi was deleted, so it can't be changed." : "Couldn't save. Please try again.";
      return;
    }
    historyCache.clear();
    const places = saved.races.map((r) => r.placement);
    [mogiScore(saved.races), fixed(places.reduce((a, b) => a + b, 0) / places.length, 2), Math.min(...places), Math.max(...places)]
      .forEach((value, i) => { tr.children[i + 1].textContent = value; });
    showRaces(tr, detail, saved, "Saved");
    cell.querySelector(".start").focus();
  };
  check();
  form.querySelector("input").focus();
}

function confirmDelete(text) {
  const dialog = $("confirm");
  $("confirm-text").textContent = text;
  dialog.returnValue = "";  // Escape closes it without setting one
  dialog.showModal();
  return new Promise((resolve) => dialog.addEventListener("close", () => resolve(dialog.returnValue === "yes"), { once: true }));
}
async function deleteMogi(tr, mogi) {
  const date = tr.firstElementChild.textContent;
  if (!await confirmDelete(`Your ${date} mogi (${mogiScore(mogi.races)} pts) and its ${mogi.races.length} races will stop counting toward your stats. You can't undo this.`)) return;
  await api("mogi/" + mogi.id, { method: "DELETE" });
  if (state.me.auto) import("/dashboard/auto/screenshots.js").then(({ removeMogiShots }) => removeMogiShots(mogi.id)).catch((error) => console.warn("Couldn't delete the screenshots:", error));
  historyCache.clear();
  try { state.me = await api("me"); } catch (error) { if (error.message === "logged out") return; }
  await render();
  $("notice").textContent = `Your ${date} mogi was deleted.`;
}

// Reads the game and adds races, even while other pages are open (see auto_js/auto.js). Loaded the first time it's needed.
let autoMode, autoLoading;
function loadAuto() {
  autoLoading ??= import("/dashboard/auto/auto.js").then(({ createAutoMode }) => {
    autoMode = createAutoMode({
      api, esc, ordinal, courseIcon,
      options: loadEditOptions,
      isOpen: () => state.page === "auto",
      onSaved: () => { refreshMe().catch(() => {}); },
      guide: state.me.auto_public ? "https://mogitracker.com/docs/#auto-mode" : "",
    });
    autoMode.reconnect().catch((error) => console.error(error));
  }).catch((error) => { autoLoading = undefined; throw error; });
  return autoLoading;
}
async function renderAuto() {
  await loadAuto();
  return autoMode.html();
}

__OVERLAY_TAB_JS__
let renderToken = 0, statsOld = false;
async function render() {
  const token = ++renderToken;
  statsOld = false;
  $("notice").textContent = "";
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("on", a.dataset.page === state.page));
  document.querySelectorAll("#modes button").forEach((b) => b.classList.toggle("on", Number(b.dataset.mode) === state.mode));
  $("title").textContent = TITLES[state.page];
  $("modes").hidden = $("month").hidden = state.page === "auto" || state.page === "overlay";
  const courses = state.page === "tracks" || state.page === "routes";
  $("search").hidden = !courses;
  $("search").placeholder = state.page === "routes" ? "Find a route" : "Find a track";
  drawMonths();
  let html;
  try {
    html = await pageHtml();
  } catch (error) {
    if (error.message === "logged out") return;
    html = `<p class="empty">Couldn't load this page. Please refresh it.</p>`;
  }
  if (token !== renderToken) return;
  $("content").innerHTML = html;
  if (state.page === "auto" && autoMode) autoMode.drawn();
  if (state.page === "overlay") overlayTab.drawn();
  if (state.pendingOpen) {
    const target = document.querySelector(`[data-abbr="${CSS.escape(state.pendingOpen)}"], [data-mogi="${CSS.escape(state.pendingOpen)}"]`);
    state.pendingOpen = null;
    if (target) { target.scrollIntoView({ block: "center" }); target.click(); }
  }
}
function pageHtml() {
  return { overview: renderOverview, tracks: renderCourses, routes: renderCourses, mogis: renderMogis, auto: renderAuto, overlay: overlayTab.html }[state.page]();
}
let shownMonths = "";
function drawMonths() {
  const months = state.me.modes[state.mode].months;
  if (state.month !== "all" && !months.includes(state.month)) state.month = "all";
  const options = `<option value="all">All time</option>` + months.map((m) => `<option value="${m}">${monthName(m)}</option>`).join("");
  if (options !== shownMonths) $("month").innerHTML = shownMonths = options;  // only then, as it closes the list if it's open
  $("month").value = state.month;
}

// Shows a mogi that has just finished, once nothing is open that this would close.
const isBusy = () => state.page === "auto" || state.page === "overlay" || Boolean(document.querySelector("#content tr.open")) || $("confirm").open;
async function updateStats() {
  if (!statsOld || isBusy()) return;
  drawMonths();
  const token = renderToken, html = await pageHtml();
  // Something was opened, or another page was picked, while that loaded.
  if (token !== renderToken || isBusy()) return;
  statsOld = false;
  $("content").innerHTML = html;
}

function renderLive() {
  const live = state.me.live;
  $("live").hidden = !live;
  if (live) $("live").innerHTML = `<b>●</b> Mogi in progress (${live.gamemode}p) · race ${Math.min(live.races + 1, live.max_races)} of ${live.max_races} · ${live.points} pts`;
}

async function refreshMe() {
  const before = state.me.modes;
  state.me = await api("me");
  renderLive();
  // A mogi finished: drop cached track histories so opened charts include it.
  if (["12", "24"].some((mode) => before[mode].track_mogis !== state.me.modes[mode].track_mogis)) { historyCache.clear(); statsOld = true; }
}

function pageFromHash() {
  const page = location.hash.slice(1);
  return TITLES[page] && (page !== "auto" || state.me.auto) ? page : "overview";
}

async function start() {
  try {
    state.me = await api("me");
  } catch (error) {
    if (error.message !== "logged out") { showLogin(); $("login-error").hidden = false; }
    return;
  }
  const page = location.hash || sessionStorage.getItem("open") || "";
  sessionStorage.removeItem("open");
  history.replaceState(null, "", location.pathname + page);
  $("login").hidden = true;
  $("app").hidden = false;
  $("avatar").src = state.me.user.avatar;
  $("name").textContent = state.me.user.name;
  $("admin-link").hidden = !state.me.admin;
  $("auto-link").hidden = !state.me.auto;
  $("auto-new").hidden = !state.me.auto_public;
  if (!state.me.modes["12"].track_mogis && state.me.modes["24"].track_mogis) state.mode = 24;
  state.page = pageFromHash();
  renderLive();
  render();
  // It was reading the game before a refresh, so it carries on whichever page is open.
  if (state.me.auto && sessionStorage.getItem("auto-camera") !== null) loadAuto().catch(() => {});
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
// Image errors don't bubble, so catch them on the way down.
$("content").addEventListener("error", (event) => { if (event.target.tagName === "IMG") event.target.style.visibility = "hidden"; }, true);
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
// Races are typed in Discord, so keep up with them while the tab can be seen, and catch up as soon as it can be again.
let checking = false;
async function check() {
  if (checking || document.hidden || !state.me || $("app").hidden) return;
  checking = true;
  try { await Promise.all([refreshMe().then(updateStats), autoMode?.check()]); } catch (error) { /* try again next time */ }
  checking = false;
}
setInterval(check, 5000);
document.addEventListener("visibilitychange", check);
window.addEventListener("focus", check);

start();
</script>
</body>
</html>
""".replace("__OVERLAY_TAB_CSS__", OVERLAY_TAB_CSS).replace("__OVERLAY_TAB_JS__", OVERLAY_TAB_JS)

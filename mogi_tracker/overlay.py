"""The bot's web server, and the stream overlay it shows in OBS.

The overlay page asks for `state.json` every 2 seconds and redraws itself. The dashboard's pages are added to the same
server by dashboard.py."""
from __future__ import annotations

import hashlib
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any

from aiohttp import web

from mogi_tracker.auto_races import FindPostPlace, OnAutoRace
from mogi_tracker.config import OverlaySettings
from mogi_tracker.customise import CUSTOMISE_PAGE
from mogi_tracker.admin import AdminSource
from mogi_tracker.dashboard import add_dashboard_routes
from mogi_tracker.database import (
    MAX_MOGI_RACES,
    STATUS_ACTIVE,
    TRACK_SEED,
    Database,
    OverlayLook,
)
from mogi_tracker.points import placement_points
from mogi_tracker.routes import ROUTE_ARROW

KNOWN_TRACKS = frozenset(abbr for abbr, _ in TRACK_SEED)
OVERLAY_STYLES = ("classic", "hud")
# The customise page calls these Horizontal (row, or compact) and Vertical (full, or full_compact). "compact" and "full" keep
# their old names because they're saved in people's settings.
TEAM_STYLES = ("off", "compact", "row", "full", "full_compact")


def overlay_url(settings: OverlaySettings, token: str) -> str:
    return f"{settings.public_url.rstrip('/')}/overlay/{token}"


def customise_url(settings: OverlaySettings, token: str) -> str:
    return f"{overlay_url(settings, token)}/customise"


def parse_overlay_look(data: Any) -> OverlayLook:
    """Check the settings sent by the customise page. Raises ValueError if any are missing or invalid."""
    if not isinstance(data, dict):
        raise ValueError("expected an object")
    missing = {"style", "opacity", "show_points"} - data.keys()
    if missing:
        raise ValueError("missing settings")
    style, opacity, show_points = data["style"], data["opacity"], data["show_points"]
    if style not in OVERLAY_STYLES:
        raise ValueError("unknown style")
    # type() rather than isinstance(): True and False are ints too.
    if opacity is not None and (type(opacity) is not int or not 0 <= opacity <= 100):
        raise ValueError("opacity must be a whole number from 0 to 100")
    if not isinstance(show_points, bool):
        raise ValueError("show_points must be true or false")
    teams = data.get("teams", "off")
    if teams not in TEAM_STYLES:
        raise ValueError("unknown teams style")
    return OverlayLook(style, opacity, show_points, teams)


def build_overlay_state(db: Database, user_id: int) -> dict[str, Any]:
    """What the overlay page needs to draw itself: the user's current or latest mogi, and their chosen look."""
    settings = asdict(db.get_overlay_look(user_id))
    mogi = db.get_overlay_mogi(user_id)
    if mogi is None:
        return {"mogi": None, "settings": settings}

    races = []
    for entry in db.list_entries(mogi.mogi_id):
        tracks = entry.track_abbr.split(ROUTE_ARROW)
        races.append(
            {
                "number": entry.race_number,
                "name": entry.track_name,
                "tracks": tracks,
                "route": len(tracks) == 2,
                "placement": entry.placement,
                "points": placement_points(mogi.gamemode, entry.placement),
            }
        )

    return {
        "mogi": {
            "id": mogi.mogi_id,
            "gamemode": mogi.gamemode,
            "active": mogi.status == STATUS_ACTIVE,
            "races": races,
            "max_races": MAX_MOGI_RACES,
            "total_points": sum(race["points"] for race in races),
            "teams": _team_scores(db, mogi.mogi_id, len(races)),
        },
        "settings": settings,
    }


def _team_scores(db: Database, mogi_id: int, races: int) -> dict[str, Any] | None:
    """Every team's points, unless auto mode has stopped following the mogi. A new race gets here just before its
    team scores, so one race behind is fine."""
    scores = db.get_team_scores(mogi_id)
    if scores is None or scores[0] < races - 1:
        return None
    return {"races": scores[0], "teams": scores[1]}


def create_overlay_app(
    db: Database,
    icons_dir: str,
    dashboard: OverlaySettings | None = None,
    admin_source: AdminSource | None = None,
    on_auto_race: OnAutoRace | None = None,
    find_post_place: FindPostPlace | None = None,
) -> web.Application:
    """The overlay's web server. With `dashboard` (settings that have Discord OAuth credentials), it
    also serves the web dashboard under /dashboard. With `on_auto_race`, its Auto mode page can add races."""
    icons = Path(icons_dir)
    no_store = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex", "Referrer-Policy": "no-referrer"}

    def user_for(request: web.Request) -> int:
        user_id = db.get_overlay_user(request.match_info["token"])
        if user_id is None:
            raise web.HTTPNotFound()
        return user_id

    async def page(request: web.Request) -> web.Response:
        user_for(request)
        return web.Response(text=OVERLAY_PAGE, content_type="text/html", headers=no_store)

    async def customise(request: web.Request) -> web.Response:
        user_for(request)
        return web.Response(text=CUSTOMISE_PAGE, content_type="text/html", headers=no_store)

    async def state(request: web.Request) -> web.Response:
        user_id = user_for(request)
        # Team scores need auto mode, which is only for admins and testers until it's public, so the customise page only offers them then.
        can_show_teams = dashboard is not None and dashboard.can_use_auto_mode(user_id)
        extra = {"can_show_teams": can_show_teams, "version": OVERLAY_VERSION}
        return web.json_response({**build_overlay_state(db, user_id), **extra}, headers=no_store)

    async def save_settings(request: web.Request) -> web.Response:
        user_id = user_for(request)
        try:
            look = parse_overlay_look(await request.json())
        except (ValueError, LookupError, RecursionError):  # malformed JSON, unknown charset, absurd nesting
            raise web.HTTPBadRequest()
        db.set_overlay_look(user_id, look)
        return web.json_response(asdict(look), headers=no_store)

    async def icon(request: web.Request) -> web.StreamResponse:
        name = request.match_info["name"]
        # Only serve known track icons, which also rules out path traversal.
        if name not in KNOWN_TRACKS:
            raise web.HTTPNotFound()
        path = icons / f"{name}.png"
        if not path.is_file():
            raise web.HTTPNotFound()
        # no-cache: browsers keep the icon but revalidate it (a cheap 304), so a re-fetched icon
        # shows up straight away instead of a stale copy lingering in OBS.
        return web.FileResponse(path, headers={"Cache-Control": "no-cache"})

    app = web.Application()
    app.router.add_get("/icons/{name}.png", icon)
    app.router.add_get("/overlay/{token}", page)
    app.router.add_get("/overlay/{token}/state.json", state)
    app.router.add_get("/overlay/{token}/customise", customise)
    app.router.add_put("/overlay/{token}/settings", save_settings)
    if dashboard is not None and dashboard.dashboard_enabled:
        add_dashboard_routes(
            app, db, dashboard, admin_source=admin_source, on_auto_race=on_auto_race, find_post_place=find_post_place
        )
    return app


async def start_overlay_server(
    db: Database,
    settings: OverlaySettings,
    admin_source: AdminSource | None = None,
    on_auto_race: OnAutoRace | None = None,
    find_post_place: FindPostPlace | None = None,
) -> web.AppRunner | None:
    """Start the web server. Returns None if its port is taken, so the bot can run without it."""
    app = create_overlay_app(db, settings.icons_dir, settings, admin_source, on_auto_race, find_post_place)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, settings.host, settings.port).start()
    except OSError:
        logging.exception("Overlay server could not listen on %s:%s", settings.host, settings.port)
        await runner.cleanup()
        return None
    logging.info("Overlay server listening on %s:%s", settings.host, settings.port)
    if settings.dashboard_enabled:
        logging.info("Web dashboard on at %s/dashboard", settings.public_url.rstrip("/"))
    return runner


# The OBS browser-source page. Sizes are in vw so the bar scales with the source width
# (designed for 1920 wide); it sits at the bottom of the source on a transparent background.
OVERLAY_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="robots" content="noindex">
<title>Mogi overlay</title>
<style>
  :root { --u: calc(100vw / 1920); }
  html, body { margin: 0; height: 100%; background: transparent; overflow: hidden; }
  body {
    display: flex; flex-direction: column; justify-content: flex-end;
    font-family: "Segoe UI", system-ui, -apple-system, sans-serif; color: #f2f3f5;
  }
  .bar {
    display: flex; align-items: stretch; gap: calc(14 * var(--u));
    margin: 0 calc(16 * var(--u)) calc(16 * var(--u));
    padding: calc(10 * var(--u)) calc(16 * var(--u));
    background: rgba(18, 19, 22, var(--bg-alpha, 0.82)); border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: calc(14 * var(--u));
    transition: opacity 0.4s ease;
  }
  .bar.hidden { opacity: 0; }
  .side { display: flex; flex-direction: column; justify-content: center; white-space: nowrap; }
  .side.start { padding-right: calc(14 * var(--u)); border-right: 1px solid rgba(255, 255, 255, 0.14); }
  .side.end { align-items: flex-end; padding-left: calc(18 * var(--u)); border-left: 1px solid rgba(255, 255, 255, 0.14); }
  .label { font-size: calc(18 * var(--u)); color: #a7abb3; }
  .mode { font-size: calc(30 * var(--u)); font-weight: 600; }
  .total { font-size: calc(54 * var(--u)); font-weight: 700; line-height: 1; }
  .slots { display: flex; flex: 1; gap: calc(10 * var(--u)); min-width: 0; }
  .slot { flex: 1; min-width: 0; display: flex; flex-direction: column; align-items: center; gap: calc(6 * var(--u)); }
  .art {
    position: relative; width: 100%; height: calc(84 * var(--u));
    display: flex; align-items: center; justify-content: center; gap: calc(2 * var(--u));
  }
  .art img { height: 100%; max-width: 100%; object-fit: contain; min-width: 0; }
  /* Wide icons (the SNES courses' map tiles) are scaled down to match the 3D icons' visual weight. */
  .art img.wide { height: 72%; }
  .art.route img { height: 80%; max-width: 47%; }
  .art .arrow { font-size: calc(22 * var(--u)); color: #c9ccd1; }
  .art .abbr {
    font-size: calc(22 * var(--u)); font-weight: 600; padding: calc(4 * var(--u)) calc(6 * var(--u));
    border-radius: calc(8 * var(--u)); background: rgba(255, 255, 255, 0.08);
  }
  /* Placement and points sit in their own row under the icon, large enough to read when the
     stream is watched on a phone. Each fits a ~125-unit slot even at "10th +3" or "1st +15". */
  .result {
    display: flex; align-items: center; justify-content: center; gap: calc(6 * var(--u));
    height: calc(44 * var(--u)); white-space: nowrap;
  }
  .place {
    min-width: calc(42 * var(--u)); padding: 0 calc(7 * var(--u)); box-sizing: border-box;
    font-size: calc(34 * var(--u)); font-weight: 800; line-height: calc(42 * var(--u));
    text-align: center; border-radius: calc(9 * var(--u));
    background: #4a4e57; color: #ffffff;
  }
  .place small { font-size: 0.6em; font-weight: 700; margin-left: calc(1 * var(--u)); }
  .place.p1 { background: #f0b232; color: #3b2600; }
  .place.p2 { background: #d4d7dc; color: #23262b; }
  .place.p3 { background: #c9824b; color: #2e1504; }
  /* One step down a 1.25 type scale from the placement (34 / 1.25), so it reads as secondary. */
  .pts {
    font-size: calc(27 * var(--u)); font-weight: 700; color: #ffffff; line-height: 1;
    text-shadow: 0 calc(1 * var(--u)) calc(3 * var(--u)) rgba(0, 0, 0, 0.8);
  }
  .slot.empty .art {
    border: 2px dashed rgba(255, 255, 255, 0.16); border-radius: calc(10 * var(--u));
    box-sizing: border-box; width: 72%; font-size: calc(22 * var(--u)); color: rgba(255, 255, 255, 0.3);
  }
  .slot.empty .result { visibility: hidden; }
  .no-points .pts { display: none; }
  .slot.new .art { animation: pop 0.6s ease-out; }
  @keyframes pop { 0% { transform: scale(0.6); opacity: 0; } 70% { transform: scale(1.08); } 100% { transform: scale(1); opacity: 1; } }

  /* The HUD style (?newui): styled after the in-game HUD (the coin and lap counters): a see-through dark box with
     a grey ring drawn just inside its edge, and shadowed white text instead of grey. */
  .newui .bar {
    position: relative; border: none; border-radius: calc(30 * var(--u));
    background: rgba(24, 24, 24, var(--bg-alpha, 0.68));
    padding: calc(16 * var(--u)) calc(24 * var(--u));
    text-shadow: calc(2 * var(--u)) calc(2 * var(--u)) calc(4 * var(--u)) rgba(0, 0, 0, 0.8);
  }
  .newui .bar::before {
    content: ""; position: absolute; inset: calc(4 * var(--u)); pointer-events: none;
    border: calc(3 * var(--u)) solid rgba(115, 115, 115, 0.84); border-radius: calc(26 * var(--u));
  }
  .newui .side.start { border-right-color: rgba(115, 115, 115, 0.6); }
  .newui .side.end { border-left-color: rgba(115, 115, 115, 0.6); }
  .newui .label { color: #e4e4e4; font-weight: 600; }
  .newui .mode, .newui .total { font-weight: 800; }
  .newui .place { text-shadow: none; }
  .newui .art .abbr { background: rgba(255, 255, 255, 0.12); }
  /* Team scores. Compact sits above the bar, with the player's own team on the left and the others taking turns on the
     right. The row sits there too, with every team next to each other. Full is a list in its own browser source (?teams), 420 units wide,
     and full_compact is a thinner one without the gaps. */
  .board { position: relative; background: rgba(18, 19, 22, var(--bg-alpha, 0.82)); border: 1px solid rgba(255, 255, 255, 0.12); line-height: 1; }
  .board[hidden] { display: none !important; }
  .board .place { flex: none; }
  .board .points { font-weight: 800; font-variant-numeric: tabular-nums; }
  .board .gap { color: #d5d7db; font-weight: 600; font-variant-numeric: tabular-nums; }
  /* The padding keeps the tails of letters like g from being cut off. */
  .board .tag { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding-bottom: 0.2em; margin-bottom: -0.2em; }
  #compact {
    align-self: flex-end; display: flex; align-items: center; gap: calc(18 * var(--u));
    margin: 0 calc(16 * var(--u)) calc(10 * var(--u)); padding: calc(12 * var(--u)) calc(24 * var(--u));
    border-radius: calc(14 * var(--u)); font-size: calc(38 * var(--u)); font-weight: 700;
  }
  #compact .team { display: flex; align-items: center; gap: calc(12 * var(--u)); }
  /* All the other teams share one spot, so it's always as wide as the widest. */
  .board .others { display: grid; }
  .board .others .team { grid-area: 1 / 1; opacity: 0; transition: opacity 0.4s ease; }
  .board .others .team.on { opacity: 1; }
  #compact .others { padding-left: calc(18 * var(--u)); border-left: 1px solid rgba(255, 255, 255, 0.3); }
  #compact .others .gap { margin-left: auto; font-size: 0.8em; }
  #row { display: flex; justify-content: space-evenly; margin: 0 calc(16 * var(--u)) calc(10 * var(--u)); padding: calc(12 * var(--u)) calc(16 * var(--u)); border-radius: calc(14 * var(--u)); font-size: calc(37 * var(--u)); font-weight: 700; }
  #row .team {
    flex: 1 1 auto; min-width: 0; max-width: calc(440 * var(--u)); box-sizing: border-box; display: flex; align-items: center; justify-content: center; gap: calc(12 * var(--u));
    padding: calc(5 * var(--u)) calc(12 * var(--u)); border-radius: calc(12 * var(--u));
  }
  #row .team[hidden], #row.tight .gap, #row .own .gap { display: none; }
  #row .gap { font-size: 0.72em; }
  #row .own { background: rgba(240, 178, 50, 0.9); color: #241700; text-shadow: none; }
  #full { margin: 0; padding: calc(22 * var(--u)); border-radius: calc(20 * var(--u)); font-size: calc(37 * var(--u)); font-weight: 700; }
  #full .head { display: flex; justify-content: space-between; align-items: baseline; padding: 0 calc(12 * var(--u)) calc(12 * var(--u)); font-size: calc(31 * var(--u)); font-weight: 800; }
  #full .head span { font-size: calc(23 * var(--u)); font-weight: 600; color: #d5d7db; }
  #full .team {
    display: grid; grid-template-columns: calc(46 * var(--u)) 1fr auto calc(74 * var(--u)); gap: calc(14 * var(--u));
    align-items: center; padding: calc(8 * var(--u)) calc(12 * var(--u)); border-radius: calc(14 * var(--u));
  }
  #full .team[hidden] { display: none; }
  #full .gap { font-size: 0.75em; text-align: right; }
  #full .own { background: rgba(240, 178, 50, 0.9); color: #241700; text-shadow: none; }
  body.teams-only { --u: calc(var(--fit, 1) * 100vw / 420); justify-content: flex-start; }
  body.teams-only #full { box-sizing: border-box; width: calc(420 * var(--u)); align-self: flex-start; }
  body.teams-only #full.thin { width: calc(308 * var(--u)); }
  #full.thin .team { grid-template-columns: calc(46 * var(--u)) 1fr auto; gap: calc(10 * var(--u)); }
  #full.thin .gap { display: none; }
  body.teams-only .bar { display: none; }
  .newui .board {
    border: none; background: rgba(24, 24, 24, var(--bg-alpha, 0.68));
    text-shadow: calc(2 * var(--u)) calc(2 * var(--u)) calc(4 * var(--u)) rgba(0, 0, 0, 0.8);
  }
  .newui .board::before {
    content: ""; position: absolute; inset: calc(4 * var(--u)); pointer-events: none;
    border: calc(3 * var(--u)) solid rgba(115, 115, 115, 0.84); border-radius: calc(26 * var(--u));
  }
  .newui #compact, .newui #row, .newui #full { border-radius: calc(30 * var(--u)); }

  .newui .slot.empty .art { border-color: rgba(255, 255, 255, 0.28); color: rgba(255, 255, 255, 0.5); }
</style>
</head>
<body>
<div class="board" id="full" hidden></div>
<div class="board" id="compact" hidden></div>
<div class="board" id="row" hidden></div>
<div class="bar hidden" id="bar">
  <div class="side start"><span class="label">Mogi</span><span class="mode" id="mode"></span></div>
  <div class="slots" id="slots"></div>
  <div class="side end"><span class="label">Points</span><span class="total" id="total">0</span><span class="label" id="count"></span></div>
</div>
<script>
const params = new URLSearchParams(location.search);
// ?preview is the customise page's iframe: sample races, styled by that page instead of the bot.
const preview = params.has("preview");
const hideIdle = params.get("idle") === "hide" && !preview;
// ?teams is the team scores' own browser source.
const teamsOnly = params.has("teams");
document.body.classList.toggle("teams-only", teamsOnly);
const DEFAULT_LOOK = { style: "classic", opacity: null, show_points: true, teams: "off" };
const NEXT_TEAM_MS = 4000, NEXT_PAGE_MS = 6000, TEAMS_AT_ONCE = 6;
let teamStyle = "off", teamScores = null, lastTeams = null, teamPage = 0;

// Applies the saved settings. Anything set in the URL wins over them: ?newui, ?points, ?opacity.
function applyLook(settings) {
  let hud = settings.style === "hud";
  let showPoints = settings.show_points;
  let opacity = settings.opacity;
  if (!preview) {
    if (params.has("newui")) hud = params.get("newui").toLowerCase() !== "false";
    if (params.get("points") === "off") showPoints = false;
    if (params.get("points") === "on") showPoints = true;
    const urlOpacity = Number.parseFloat(params.get("opacity"));
    if (Number.isFinite(urlOpacity)) opacity = Math.min(Math.max(urlOpacity, 0), 100);
  }
  document.body.classList.toggle("newui", hud);
  teamStyle = settings.teams || "off";
  renderTeams();
  document.body.classList.toggle("no-points", !showPoints);
  // With no opacity set, the CSS falls back to the style's own default (82, or 68 for the HUD).
  if (opacity === null) document.documentElement.style.removeProperty("--bg-alpha");
  else document.documentElement.style.setProperty("--bg-alpha", opacity / 100);
}
function span(className, text) {
  const element = document.createElement("span");
  element.className = className;
  element.textContent = text;
  return element;
}

function teamRow(team, small) {
  const row = document.createElement("div");
  row.className = "team" + (team.own ? " own" : "");
  row.dataset.order = team.order;
  const badge = span("place" + (team.place <= 3 ? " p" + team.place : ""), team.place);
  if (small) {
    const ending = document.createElement("small");
    ending.textContent = suffix(team.place);
    badge.append(ending);
  }
  row.append(badge, span("tag", team.tag), span("points", team.points));
  if (!team.own || !small) row.append(span("gap", team.own ? "" : team.gap > 0 ? "+" + team.gap : team.gap < 0 ? "\u2212" + -team.gap : "="));
  return row;
}

function renderTeams() {
  const style = !teamScores || teamsOnly !== teamStyle.startsWith("full") ? "off" : teamStyle;
  const key = JSON.stringify([style, teamScores]);
  if (key === lastTeams) return;
  lastTeams = key;
  const [compact, line, full] = ["compact", "row", "full"].map((id) => document.getElementById(id));
  compact.hidden = style !== "compact";
  line.hidden = style !== "row";
  full.hidden = !style.startsWith("full");
  full.classList.toggle("thin", style === "full_compact");
  if (style === "off") return;
  const own = teamScores.teams.find((team) => team.own);
  const teams = teamScores.teams.map((team, order) => ({
    ...team,
    order,
    place: 1 + teamScores.teams.filter((other) => other.points > team.points).length,
    gap: team.points - own.points,
  }));
  if (style === "compact") {
    const others = document.createElement("div");
    others.className = "others";
    others.append(...teams.filter((team) => !team.own).map((team) => teamRow(team, true)));
    others.firstChild.classList.add("on");
    compact.replaceChildren(teamRow(teams.find((team) => team.own), true), others);
  } else if (style === "row") {
    line.replaceChildren(...teams.map((team) => teamRow(team, false)));
    showTeamPage(false);
  } else {
    const head = document.createElement("div");
    head.className = "head";
    head.append("Teams", span("", (style === "full" ? "Race " : "") + teamScores.races + " / 12"));
    full.replaceChildren(head, ...teams.map((team) => teamRow(team, false)));
    showTeamPage(false);
  }
}

// The full list and the row take turns showing part of the teams if they don't all fit. The player's own team always stays:
// in its place next to the others shown, or else first.
function showTeamPage(moving) {
  const board = document.querySelector("#row:not([hidden]), #full:not([hidden])"), rows = [...(board?.querySelectorAll(".team") || [])];
  if (!rows.length) return;
  rows.sort((a, b) => a.dataset.order - b.dataset.order);
  for (const row of rows) row.hidden = false;
  board.append(...rows);
  if (board.id === "full") showPart(rows, roomInList(board, rows), moving);
  else {
    showPart(rows, TEAMS_AT_ONCE, moving);
    // Long tags need the space of the gaps.
    board.classList.remove("tight");
    board.classList.toggle("tight", rows.some((row) => !row.hidden && row.querySelector(".tag").scrollWidth > row.querySelector(".tag").clientWidth));
  }
}

// How many teams fit in the full list. If it's taller than its source, it gets smaller until 6 do.
function roomInList(full, rows) {
  fitList(full, Math.max(0, rows.length - TEAMS_AT_ONCE));
  return Math.floor((innerHeight - full.offsetHeight) / rows[0].offsetHeight + rows.length + 0.01);
}

// Makes the list smaller if it's taller than its source, not counting some of its rows.
function fitList(full, without) {
  document.body.style.setProperty("--fit", 1);
  const needed = full.offsetHeight - full.querySelector(".team").offsetHeight * without;
  // A little smaller than it has to be, as heights are rounded.
  if (needed > innerHeight) document.body.style.setProperty("--fit", (0.99 * innerHeight) / needed);
}

function showPart(rows, room, moving) {
  if (room >= rows.length || room < 2) return;
  const own = rows.findIndex((row) => row.classList.contains("own")), others = rows.filter((_, i) => i !== own), size = room - 1;
  teamPage %= Math.ceil(others.length / size);
  // The last part is always full too.
  const from = Math.min(teamPage * size, others.length - size), shown = others.slice(from, from + size);
  for (const row of others) row.hidden = !shown.includes(row);
  if (own > rows.indexOf(shown.at(-1)) + 1) rows[0].before(rows[own]);
  if (moving) for (const row of shown) row.animate([{ opacity: 0, transform: "translateY(60%)" }, { opacity: 1, transform: "none" }], { duration: 400, easing: "ease-out" });
}
setInterval(() => {
  teamPage++;
  showTeamPage(true);
}, NEXT_PAGE_MS);
addEventListener("resize", () => showTeamPage(false));

// The closest to the top comes first, then the rest in order.
setInterval(() => {
  const shown = document.querySelector("#compact:not([hidden]) .others .on");
  if (!shown) return;
  shown.classList.remove("on");
  (shown.nextSibling || shown.parentElement.firstChild).classList.add("on");
}, NEXT_TEAM_MS);
applyLook(DEFAULT_LOOK);

const stateUrl = location.pathname.replace(/\\/$/, "") + "/state.json";
const bar = document.getElementById("bar");
const slots = document.getElementById("slots");
let lastKey = null;
let lastRaceCount = 0;
let lastMogi = null;

function suffix(n) {
  const tens = n % 100;
  if (tens >= 11 && tens <= 13) return "th";
  return { 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th";
}

function trackArt(abbr) {
  const img = document.createElement("img");
  // ?v= sidesteps copies browsers cached when icons were served with a one-day max-age.
  img.src = "/icons/" + encodeURIComponent(abbr) + ".png?v=2";
  img.alt = abbr;
  img.onload = () => {
    // 3D course icons are at most ~1.35:1 once trimmed; the SNES map tiles are ~1.6:1.
    if (img.naturalWidth > img.naturalHeight * 1.5) img.classList.add("wide");
  };
  img.onerror = () => {
    const text = document.createElement("span");
    text.className = "abbr";
    text.textContent = abbr;
    img.replaceWith(text);
  };
  return img;
}

function raceSlot(race, isNew) {
  const slot = document.createElement("div");
  slot.className = "slot" + (isNew ? " new" : "");
  slot.title = race.name;
  const art = document.createElement("div");
  art.className = "art" + (race.route ? " route" : "");
  art.append(trackArt(race.tracks[0]));
  if (race.route) {
    const arrow = document.createElement("span");
    arrow.className = "arrow";
    arrow.textContent = "\\u203a";
    art.append(arrow, trackArt(race.tracks[1]));
  }
  slot.append(art, resultRow(race.placement, race.points));
  return slot;
}

function resultRow(placement, points) {
  const result = document.createElement("div");
  result.className = "result";
  const place = document.createElement("span");
  place.className = "place" + (placement <= 3 ? " p" + placement : "");
  const ending = document.createElement("small");
  ending.textContent = suffix(placement);
  place.append(String(placement), ending);
  const pts = document.createElement("span");
  pts.className = "pts";
  pts.textContent = "+" + points;
  result.append(place, pts);
  return result;
}

function emptySlot(number) {
  const slot = document.createElement("div");
  slot.className = "slot empty";
  const art = document.createElement("div");
  art.className = "art";
  art.textContent = number;
  // Hidden, but keeps empty slots the same height as filled ones.
  slot.append(art, resultRow(12, 0));
  return slot;
}

// Before a user's first mogi, show an empty bar so the source can be placed and sized in OBS.
const NO_MOGI = { id: null, gamemode: null, total_points: 0, races: [], max_races: 12, active: false };

function render(state) {
  const mogi = state.mogi || NO_MOGI;
  teamScores = mogi.active || !hideIdle ? mogi.teams || null : null;
  renderTeams();
  bar.classList.toggle("hidden", !(mogi.active || !hideIdle));

  const key = JSON.stringify(mogi);
  if (key === lastKey) return;
  const sameMogi = lastMogi === mogi.id;
  lastKey = key;
  lastMogi = mogi.id;

  document.getElementById("mode").textContent = mogi.gamemode ? mogi.gamemode + "p" : "\\u2013";
  document.getElementById("total").textContent = mogi.total_points;
  document.getElementById("count").textContent = mogi.races.length + " / " + mogi.max_races;

  slots.replaceChildren();
  mogi.races.forEach((race, index) => {
    slots.append(raceSlot(race, sameMogi && index >= lastRaceCount));
  });
  for (let n = mogi.races.length + 1; n <= mogi.max_races; n++) slots.append(emptySlot(n));
  lastRaceCount = mogi.races.length;
}

// Without a time limit, one request that never gets an answer would freeze the overlay. Older OBS versions don't have
// AbortSignal.timeout. `read` is inside the limit too, as an answer can stop halfway. Gives null if the bot says no.
const LONGEST_WAIT_MS = 10000;
async function load(url, read) {
  const limit = new AbortController();
  const timer = setTimeout(() => limit.abort(), LONGEST_WAIT_MS);
  try {
    const response = await fetch(url, { cache: "no-store", signal: limit.signal });
    return response.ok ? await read(response) : null;
  } finally {
    clearTimeout(timer);
  }
}

// The version of this page, which changes when an update changes the page.
const VERSION = "__VERSION__", RETRY_RELOAD_MS = 30000;
let triedReload = -Infinity;

// OBS keeps a page open for days, so it reloads itself after an update. It checks that the new page is really there first:
// if a reload fails, OBS shows an error until someone refreshes the source.
async function reloadIfUpdated(version) {
  if (!version || version === VERSION || performance.now() - triedReload < RETRY_RELOAD_MS) return;
  triedReload = performance.now();
  const page = await load(location.href, (response) => response.text());
  if (page && page.includes('"' + version + '"')) location.reload();
}

async function poll() {
  try {
    const state = await load(stateUrl, (response) => response.json());
    if (state) {
      // Every poll, as settings can be saved without the mogi changing.
      applyLook(state.settings || DEFAULT_LOOK);
      render(state);
      await reloadIfUpdated(state.version);
    }
  } catch (error) {
    // Keep showing the last state if the bot is briefly unreachable.
  }
  setTimeout(poll, 2000);
}

const SAMPLE_RACES = [
  { name: "Mario Bros. Circuit", tracks: ["MBC"], route: false, placement: 3, points: 10 },
  { name: "Crown City", tracks: ["CC"], route: false, placement: 1, points: 15 },
  { name: "Whistlestop Summit to Koopa Troopa Beach", tracks: ["WS", "rKTB"], route: true, placement: 5, points: 8 },
  { name: "DK Spaceport", tracks: ["DKS"], route: false, placement: 2, points: 12 },
  { name: "Desert Hills", tracks: ["rDH"], route: false, placement: 8, points: 5 },
  { name: "Rainbow Road", tracks: ["RR"], route: false, placement: 4, points: 9 },
  { name: "Bowser's Castle", tracks: ["BC"], route: false, placement: 11, points: 2 },
];

const SAMPLE_TEAMS = {
  races: 7,
  teams: [["D", 109], ["M", 104], ["K", 98], ["P", 92], ["A", 87], ["F", 84]].map(([tag, points]) => ({ tag, points, own: tag === "M" })),
};

if (preview) {
  addEventListener("message", (event) => {
    if (event.origin === location.origin && event.source === parent && event.data && event.data.style) {
      applyLook(event.data);
    }
  });
  render({ mogi: { id: 0, gamemode: 12, active: true, races: SAMPLE_RACES, max_races: 12, total_points: 61, teams: SAMPLE_TEAMS } });
  parent.postMessage("overlay-ready", location.origin);
} else {
  poll();
}
</script>
</body>
</html>
"""

OVERLAY_VERSION = hashlib.sha256(OVERLAY_PAGE.encode()).hexdigest()[:12]
OVERLAY_PAGE = OVERLAY_PAGE.replace("__VERSION__", OVERLAY_VERSION)

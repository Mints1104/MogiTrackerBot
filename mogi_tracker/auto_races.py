"""Races sent by auto mode, to the overlay's web server: from the dashboard's Auto mode page (mogi_tracker/auto_js/), or
from the program on the player's PC (auto_mode/), to /auto/race.

Each request from the program carries the player's key, made on the dashboard. The key is the only access control, so it can only add
races to their own current mogi. The bot saves the race and posts it in Discord (`MogiTrackerBot.add_auto_race`)."""
from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from aiohttp import web

from mogi_tracker.database import MAX_MOGI_RACES, TRACK_SEED, Database
from mogi_tracker.points import POINTS_BY_GAMEMODE
from mogi_tracker.routes import is_valid_route, route_abbr, split_route

# For races that don't say, which are from the PC program. It only reads 12p.
DEFAULT_GAMEMODE = 12
MAX_TEAMS = 12
MAX_TAG_LENGTH = 8
# The same as PROBLEMS in auto_js/report.js.
REPORT_PROBLEMS = frozenset({"track", "place", "missed", "scores", "obs", "other"})
MAX_PICTURE_BYTES = 350_000
# Name in command_usage, next to the bot's commands.
AUTO_RACE = "auto:race"
RACE_ID_PATTERN = re.compile(r"[0-9a-f]{32}")
MAX_AGE_SECONDS = 24 * 3600
NO_STORE = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"}
TRACK_ABBRS = {name: abbr for abbr, name in TRACK_SEED}


@dataclass(frozen=True)
class AutoRace:
    # Made by auto mode and the same on every try, so a race sent twice is only added once.
    race_id: str
    gamemode: int
    # A track or a route.
    track_abbr: str
    placement: int
    # How long ago the track's map and the result were on screen. Ages, because the PC's clock may be wrong.
    started_ago: float
    finished_ago: float


# Saves the race for the user with this ID, and returns the answer for auto mode: {"status", "message"}.
OnAutoRace = Callable[[int, AutoRace], Awaitable[dict[str, Any]]]


def _course_abbr(name: Any) -> str | None:
    """The abbreviation of a track's full name, or of a route written "Boo Cinema → Acorn Heights"."""
    if not isinstance(name, str):
        return None
    if name in TRACK_ABBRS:
        return TRACK_ABBRS[name]
    origin, destination = (TRACK_ABBRS.get(part) for part in split_route(name) or (None, None))
    if origin is None or destination is None or not is_valid_route(origin, destination):
        return None
    return route_abbr(origin, destination)


def parse_auto_race(body: Any) -> AutoRace:
    """Raises ValueError if anything is missing or wrong."""
    if not isinstance(body, dict):
        raise ValueError("expected an object")
    race_id, placement = body.get("id"), body.get("placement")
    gamemode = body.get("gamemode", DEFAULT_GAMEMODE)
    track_abbr = _course_abbr(body.get("track"))
    if not isinstance(race_id, str) or not RACE_ID_PATTERN.fullmatch(race_id):
        raise ValueError("id must be 32 hex digits")
    if track_abbr is None:
        raise ValueError("track must be a track's full name, or a route between two")
    # type() rather than isinstance(), because True counts as an int.
    if type(gamemode) is not int or gamemode not in POINTS_BY_GAMEMODE:
        raise ValueError("gamemode must be 12 or 24")
    if type(placement) is not int or not 1 <= placement <= gamemode:
        raise ValueError(f"placement must be 1 to {gamemode}")
    ages = [body.get("started_ago"), body.get("finished_ago")]
    if any(type(age) not in (int, float) or not 0 <= age <= MAX_AGE_SECONDS for age in ages):
        raise ValueError("started_ago and finished_ago must be seconds, up to a day")
    return AutoRace(race_id, gamemode, track_abbr, placement, *ages)


def parse_unclear_route(body: Any) -> tuple[str, int, int]:
    """The finish of a route whose start the page couldn't work out, and where its name was, from {"finish", "x", "y"}.
    Raises ValueError if anything is off."""
    if not isinstance(body, dict):
        raise ValueError("expected an object")
    finish, x, y = _course_abbr(body.get("finish")), body.get("x"), body.get("y")
    if finish is None or type(x) is not int or type(y) is not int or not (0 <= x <= 1280 and 0 <= y <= 720):
        raise ValueError("expected a track and a spot on the picture")
    return finish, x, y


@dataclass(frozen=True)
class AutoReport:
    problem: str
    note: str
    race: int | None
    details: str
    # JPEGs of the race's map and results.
    map_picture: bytes | None
    result_picture: bytes | None


def _picture(value: Any) -> bytes | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > MAX_PICTURE_BYTES * 4 // 3 + 4:
        raise ValueError("a picture must be base64, up to 350 kB")
    picture = base64.b64decode(value, validate=True)
    if not picture.startswith(b"\xff\xd8\xff"):
        raise ValueError("a picture must be a JPEG")
    return picture


def parse_report(body: Any) -> AutoReport:
    """What someone sent with "Report a problem". Raises ValueError if anything is off."""
    if not isinstance(body, dict):
        raise ValueError("expected an object")
    problem, note, race, details = body.get("problem"), body.get("note"), body.get("race"), body.get("details")
    if not isinstance(problem, str) or problem not in REPORT_PROBLEMS:
        raise ValueError("unknown problem")
    if not isinstance(note, str) or len(note) > 500 or not isinstance(details, str) or len(details) > 8000:
        raise ValueError("note and details must be text, up to 500 and 8000 characters")
    if race is not None and (type(race) is not int or not 1 <= race <= MAX_MOGI_RACES):
        raise ValueError("race must be a race's number")
    return AutoReport(problem, note, race, details, _picture(body.get("map")), _picture(body.get("result")))


def parse_team_scores(body: Any) -> tuple[int, int, list[dict[str, Any]] | None]:
    """The mogi, how many races the scores cover, and each team, from {"mogi", "races", "teams": [{"tag", "points",
    "own"}] or null}. Raises ValueError if anything is off."""
    if not isinstance(body, dict):
        raise ValueError("expected an object")
    mogi_id, races, teams = body.get("mogi"), body.get("races"), body.get("teams")
    # type() rather than isinstance(), because True counts as an int.
    if type(mogi_id) is not int or not 0 < mogi_id < 10**18:
        raise ValueError("mogi must be a mogi's ID")
    if type(races) is not int or not 1 <= races <= MAX_MOGI_RACES:
        raise ValueError("races must be a number of races")
    if teams is None:
        return mogi_id, races, None
    if not isinstance(teams, list) or not 2 <= len(teams) <= MAX_TEAMS:
        raise ValueError("teams must list the teams")
    checked = []
    for team in teams:
        if not isinstance(team, dict):
            raise ValueError("each team must be an object")
        tag, points, own = team.get("tag"), team.get("points"), team.get("own")
        if not isinstance(tag, str) or not 1 <= len(tag) <= MAX_TAG_LENGTH:
            raise ValueError("tag must be a short text")
        if type(points) is not int or not 0 <= points <= 1000:
            raise ValueError("points must be a number of points")
        if not isinstance(own, bool):
            raise ValueError("own must be true or false")
        checked.append({"tag": tag, "points": points, "own": own})
    if sum(team["own"] for team in checked) != 1:
        raise ValueError("one team must be the player's own")
    return mogi_id, races, sorted(checked, key=lambda team: -team["points"])


def add_auto_routes(app: web.Application, db: Database, on_race: OnAutoRace) -> None:
    def require_user(request: web.Request) -> int:
        scheme, _, key = request.headers.get("Authorization", "").partition(" ")
        user_id = db.get_auto_key_user(key) if scheme == "Bearer" and key else None
        if user_id is None:
            raise web.HTTPUnauthorized(headers=NO_STORE)
        return user_id

    async def check(request: web.Request) -> web.Response:
        """Lets auto mode say straight away whether its key works and a mogi is running."""
        active = db.get_active_mogi(0, require_user(request))
        mogi = None
        if active is not None:
            mogi = {"gamemode": active.gamemode, "races": len(db.list_entries(active.mogi_id))}
        return web.json_response({"mogi": mogi}, headers=NO_STORE)

    async def race(request: web.Request) -> web.Response:
        user_id = require_user(request)
        try:
            parsed = parse_auto_race(await request.json())
        except (ValueError, LookupError, RecursionError) as error:  # malformed JSON, unknown charset, absurd nesting
            raise web.HTTPBadRequest(text=str(error))
        return web.json_response(await on_race(user_id, parsed), headers=NO_STORE)

    app.router.add_get("/auto/check", check)
    app.router.add_post("/auto/race", race)

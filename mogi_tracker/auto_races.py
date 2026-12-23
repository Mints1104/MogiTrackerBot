"""Races sent by auto mode (auto_mode/, a program on the player's PC), to /auto/race on the overlay's web server.

Each request carries the player's key, made on the dashboard. The key is the only access control, so it can only add
races to their own current mogi. The bot saves the race and posts it in Discord (`MogiTrackerBot.add_auto_race`)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from aiohttp import web

from mogi_tracker.database import TRACK_SEED, Database

AUTO_GAMEMODE = 12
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
    track_abbr: str
    placement: int
    # How long ago the track's map and the result were on screen. Ages, because the PC's clock may be wrong.
    started_ago: float
    finished_ago: float


# Saves the race for the user with this ID, and returns the answer for auto mode: {"status", "message"}.
OnAutoRace = Callable[[int, AutoRace], Awaitable[dict[str, Any]]]


def parse_auto_race(body: Any) -> AutoRace:
    """Raises ValueError if anything is missing or wrong."""
    if not isinstance(body, dict):
        raise ValueError("expected an object")
    race_id, track, placement = body.get("id"), body.get("track"), body.get("placement")
    if not isinstance(race_id, str) or not RACE_ID_PATTERN.fullmatch(race_id):
        raise ValueError("id must be 32 hex digits")
    if not isinstance(track, str) or track not in TRACK_ABBRS:
        raise ValueError("track must be a track's full name")
    # type() rather than isinstance(), because True counts as an int.
    if type(placement) is not int or not 1 <= placement <= AUTO_GAMEMODE:
        raise ValueError(f"placement must be 1 to {AUTO_GAMEMODE}")
    ages = [body.get("started_ago"), body.get("finished_ago")]
    if any(type(age) not in (int, float) or not 0 <= age <= MAX_AGE_SECONDS for age in ages):
        raise ValueError("started_ago and finished_ago must be seconds, up to a day")
    return AutoRace(race_id, TRACK_ABBRS[track], placement, *ages)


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

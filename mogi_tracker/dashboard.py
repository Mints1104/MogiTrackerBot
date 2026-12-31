"""The web dashboard: Discord login and a JSON API over the user's stats, served by the overlay's web server
under /dashboard. The page itself is in dashboard_page.py."""
from __future__ import annotations

import asyncio
import hmac
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone, tzinfo
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiohttp
from aiohttp import web

from mogi_tracker.admin import AdminData, AdminSource
from mogi_tracker.admin_page import ADMIN_PAGE
from mogi_tracker.auto_races import (
    FindPostPlace,
    OnAutoRace,
    parse_auto_race,
    parse_report,
    parse_start,
    parse_team_scores,
    parse_unclear_route,
)
from mogi_tracker.config import OverlaySettings
from mogi_tracker.dashboard_page import DASHBOARD_PAGE
from mogi_tracker.database import (
    MAX_MOGI_RACES,
    ROUTE_KIND,
    STATUS_ACTIVE,
    STATUS_COMPLETED,
    STATUS_PARTIAL,
    TRACK_KIND,
    TRACK_SEED,
    Database,
    MogiRecord,
    MogiSummary,
    RaceChange,
    WebSession,
    route_full_name,
)
from mogi_tracker.errors import save_error
from mogi_tracker.points import POINTS_BY_GAMEMODE, placement_points
from mogi_tracker.practice import PRACTICE_DAYS, find_practice_tracks, practice_since
from mogi_tracker.routes import ROUTES, route_abbr

DISCORD_API = "https://discord.com/api/v10"
SESSION_COOKIE = "mt_session"
STATE_COOKIE = "mt_oauth_state"
COOKIE_PATH = "/dashboard"
SESSION_MAX_AGE = 30 * 24 * 3600
STATE_MAX_AGE = 600
# Same rules as /profile: tracks need this many races to be ranked best or worst, and this many are shown.
MIN_RANKED_RACES = 3
RANKED_TRACKS_SHOWN = 5
PRACTICE_TRACKS_SHOWN = 5
RECENT_MOGIS_SHOWN = 5
# Names in command_usage, next to the bot's commands.
WEB_EDIT = "web:edit mogi"
WEB_DELETE = "web:delete mogi"
WEB_DELETE_RACE = "web:delete race"
WEB_START = "web:start mogi"
WEB_CANCEL = "web:cancel mogi"
AUTO_JS = Path(__file__).with_name("auto_js")
MONTH_PATTERN = re.compile(r"20[0-9]{2}-(0[1-9]|1[0-2])")
# Every track and route a race can be changed to, by abbreviation.
COURSE_NAMES = {
    **dict(TRACK_SEED),
    **{route_abbr(origin, destination): route_full_name(origin, destination) for origin, destination in ROUTES},
}
NO_STORE = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex", "Referrer-Policy": "no-referrer"}


@dataclass(frozen=True)
class DiscordUser:
    """Who logged in, as Discord describes them."""

    id: int
    name: str
    avatar: str | None


# Swapped out in tests: turns an OAuth code into the Discord user who approved the login.
FetchUser = Callable[[str], Awaitable[DiscordUser]]


def redirect(location: str) -> web.Response:
    return web.Response(status=302, headers={"Location": location, **NO_STORE})


def redirect_uri(settings: OverlaySettings) -> str:
    return f"{settings.public_url.rstrip('/')}{COOKIE_PATH}/callback"


def discord_fetcher(settings: OverlaySettings) -> FetchUser:
    """The real `FetchUser`: swaps the login code for a token, then asks Discord who it belongs to."""

    async def fetch_user(code: str) -> DiscordUser:
        auth = aiohttp.BasicAuth(settings.discord_client_id, settings.discord_client_secret)
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            async with http.post(
                f"{DISCORD_API}/oauth2/token",
                auth=auth,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri(settings),
                },
            ) as response:
                response.raise_for_status()
                access_token = (await response.json())["access_token"]
            async with http.get(
                f"{DISCORD_API}/users/@me", headers={"Authorization": f"Bearer {access_token}"}
            ) as response:
                response.raise_for_status()
                user = await response.json()
            # The token isn't saved, and expires by itself. Don't revoke it: that removes the bot from the person's Discord apps.
        return DiscordUser(
            id=int(user["id"]),
            name=user.get("global_name") or user["username"],
            avatar=user.get("avatar"),
        )

    return fetch_user


def avatar_url(session: WebSession) -> str:
    if session.avatar:
        return f"https://cdn.discordapp.com/avatars/{session.user_id}/{session.avatar}.png?size=64"
    # Discord's default avatars for accounts without a picture.
    return f"https://cdn.discordapp.com/embed/avatars/{(session.user_id >> 22) % 6}.png"


def user_tz(db: Database, user_id: int) -> tzinfo:
    name = db.get_user_timezone(user_id)
    if name is None:
        return timezone.utc
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return timezone.utc


def local_date(utc_timestamp: str, tz: tzinfo) -> str:
    return datetime.fromisoformat(utc_timestamp).astimezone(tz).strftime("%Y-%m-%d")


def parse_mode(request: web.Request) -> int:
    value = request.query.get("mode", "12")
    if value not in ("12", "24"):
        raise web.HTTPBadRequest(text="mode must be 12 or 24")
    return int(value)


def parse_month(request: web.Request) -> str | None:
    value = request.query.get("month", "all")
    if value == "all":
        return None
    if not MONTH_PATTERN.fullmatch(value):
        raise web.HTTPBadRequest(text="month must be all or YYYY-MM")
    return value


def mogi_json(mogi: MogiSummary, tz: tzinfo) -> dict[str, Any]:
    """One mogi for the page's lists."""
    return {
        "id": mogi.mogi_id,
        "date": local_date(mogi.created_at, tz),
        "points": mogi.total_points,
        "average": mogi.average_placement,
        "best": min(mogi.placements) if mogi.placements else None,
        "worst": max(mogi.placements) if mogi.placements else None,
        "races": mogi.races,
    }


def completed_mogis(
    db: Database, user_id: int, gamemode: int, month: str | None, tz: tzinfo
) -> list[MogiSummary]:
    """The user's completed mogis in this gamemode (and month, in their timezone), oldest first."""
    mogis = [
        mogi
        for mogi in db.list_mogi_summaries_for_user(user_id)
        if mogi.status == STATUS_COMPLETED and mogi.gamemode == gamemode
    ]
    if month is not None:
        mogis = [mogi for mogi in mogis if local_date(mogi.created_at, tz)[:7] == month]
    return mogis[::-1]


def build_me(db: Database, session: WebSession) -> dict[str, Any]:
    """What the page needs first: who's logged in, how many mogis they have, and their live mogi."""
    tz = user_tz(db, session.user_id)
    mogis = db.list_mogi_summaries_for_user(session.user_id)
    modes = {}
    for gamemode in (12, 24):
        modes[str(gamemode)] = {
            "mogis": sum(1 for m in mogis if m.status == STATUS_COMPLETED and m.gamemode == gamemode),
            # Includes mogis stopped early, whose races count in track stats.
            "track_mogis": sum(
                1 for m in mogis if m.status in (STATUS_COMPLETED, STATUS_PARTIAL) and m.gamemode == gamemode
            ),
            "months": db.get_track_stats_months_for_user(0, session.user_id, gamemode, tz)[::-1],
        }
    live = next((m for m in mogis if m.status == STATUS_ACTIVE), None)
    return {
        "user": {"id": str(session.user_id), "name": session.name, "avatar": avatar_url(session)},
        "timezone": db.get_user_timezone(session.user_id) or "UTC",
        "modes": modes,
        "live": None
        if live is None
        else {
            "id": live.mogi_id,
            "gamemode": live.gamemode,
            "races": live.races,
            "max_races": MAX_MOGI_RACES,
            "points": live.total_points,
        },
    }


def build_overview(
    db: Database, user_id: int, gamemode: int, month: str | None
) -> dict[str, Any]:
    """The Overview page's numbers, for all time or one month."""
    tz = user_tz(db, user_id)
    mogis = completed_mogis(db, user_id, gamemode, month, tz)
    placements = [place for mogi in mogis for place in mogi.placements]
    spread = [0] * gamemode
    for place in placements:
        if 1 <= place <= gamemode:
            spread[place - 1] += 1
    best = max(mogis, key=lambda m: (m.total_points, -m.mogi_id), default=None)

    tracks = db.get_track_stats_for_user(0, user_id, gamemode, TRACK_KIND, month, tz)
    ranked = [track for track in tracks if track.races >= MIN_RANKED_RACES]
    best_tracks = ranked[:RANKED_TRACKS_SHOWN]
    worst_tracks = ranked[RANKED_TRACKS_SHOWN:][-RANKED_TRACKS_SHOWN:][::-1]

    # Practice looks at recent races unless a month is picked.
    since = practice_since() if month is None else None
    races = db.get_track_placements_for_user(user_id, gamemode, month, tz, since)
    practice = find_practice_tracks(races, gamemode, PRACTICE_TRACKS_SHOWN)

    def track_json(track: Any) -> dict[str, Any]:
        return {"abbr": track.track_abbr, "name": track.track_name, "average": track.average_placement}

    return {
        "mogis": len(mogis),
        "average_points": sum(m.total_points for m in mogis) / len(mogis) if mogis else None,
        "average_placement": sum(placements) / len(placements) if placements else None,
        "best": None if best is None else mogi_json(best, tz),
        "scores": [{"id": m.mogi_id, "date": local_date(m.created_at, tz), "points": m.total_points} for m in mogis],
        "spread": spread,
        "best_tracks": [track_json(track) for track in best_tracks],
        "worst_tracks": [track_json(track) for track in worst_tracks],
        "practice": {
            "days": PRACTICE_DAYS if month is None else None,
            "average_points": practice.average_points,
            "tracks": [
                {
                    **track_json(track),
                    "races": track.races,
                    "points": track.average_points,
                    "lost": track.points_lost,
                }
                for track in practice.tracks
            ],
        },
        "recent": [mogi_json(m, tz) for m in mogis[::-1][:RECENT_MOGIS_SHOWN]],
    }


def build_courses(
    db: Database, user_id: int, gamemode: int, kind: str, month: str | None
) -> list[dict[str, Any]]:
    """The user's stats on each track or route."""
    tz = user_tz(db, user_id)
    return [
        {
            "abbr": row.track_abbr,
            "name": row.track_name,
            "races": row.races,
            "average": row.average_placement,
            "best": row.best_placement,
            "worst": row.worst_placement,
        }
        for row in db.get_track_stats_for_user(0, user_id, gamemode, kind, month, tz)
    ]


def build_history(
    db: Database, user_id: int, gamemode: int, abbr: str, month: str | None = None
) -> list[dict[str, Any]]:
    """The user's races on one track, for its chart."""
    tz = user_tz(db, user_id)
    return [
        {"placement": point.placement, "date": local_date(point.played_at, tz)}
        for point in db.get_track_history_for_user(0, user_id, gamemode, abbr, month, tz)
    ]


def build_mogi(db: Database, user_id: int, mogi_id: int) -> dict[str, Any] | None:
    """One mogi with its races. None if it isn't the user's, or was deleted."""
    mogi = db.get_mogi_for_user(0, user_id, mogi_id)
    if mogi is None or mogi.status not in (STATUS_ACTIVE, STATUS_COMPLETED, STATUS_PARTIAL):
        return None
    return {
        "id": mogi.mogi_id,
        "gamemode": mogi.gamemode,
        "races": [
            {
                "id": entry.entry_id,
                "number": entry.race_number,
                "abbr": entry.track_abbr,
                "name": entry.track_name,
                "placement": entry.placement,
                "points": placement_points(mogi.gamemode, entry.placement),
            }
            for entry in db.list_entries(mogi.mogi_id)
        ],
    }


def build_auto_mogi(db: Database, user_id: int) -> dict[str, Any] | None:
    """The user's active mogi, or their latest finished one, and which races auto mode added."""
    record = db.get_overlay_mogi(user_id)
    if record is None:
        return None
    added = db.get_auto_race_numbers(record.mogi_id)
    return {
        "id": record.mogi_id,
        "gamemode": record.gamemode,
        "active": record.status == STATUS_ACTIVE,
        "races": [
            {
                "id": entry.entry_id,
                "number": entry.race_number,
                "abbr": entry.track_abbr,
                "name": entry.track_name,
                "placement": entry.placement,
                "points": placement_points(record.gamemode, entry.placement),
                "auto": entry.race_number in added,
            }
            for entry in db.list_entries(record.mogi_id)
        ],
    }


def parse_race_changes(body: Any, gamemode: int) -> list[RaceChange]:
    """The edited races from a request body, {"races": [{"number", "placement", "abbr"?}]}. `abbr` is only
    there when the track changed. Raises ValueError if anything is off."""
    races = body.get("races") if isinstance(body, dict) else None
    if not isinstance(races, list) or not 1 <= len(races) <= MAX_MOGI_RACES:
        raise ValueError("races must list the changed races")
    changes = []
    for race in races:
        if not isinstance(race, dict):
            raise ValueError("each race must be an object")
        number, placement, abbr = race.get("number"), race.get("placement"), race.get("abbr")
        # type() rather than isinstance(), because True counts as an int.
        if type(number) is not int or not 1 <= number <= MAX_MOGI_RACES:
            raise ValueError("number must be a race number")
        if type(placement) is not int or not 1 <= placement <= gamemode:
            raise ValueError(f"placement must be 1 to {gamemode}")
        if abbr is not None and (not isinstance(abbr, str) or abbr not in COURSE_NAMES):
            raise ValueError("abbr must be a track or route")
        changes.append(RaceChange(number, placement, abbr))
    if len({change.race_number for change in changes}) != len(changes):
        raise ValueError("a race is listed twice")
    return changes


def add_dashboard_routes(
    app: web.Application,
    db: Database,
    settings: OverlaySettings,
    fetch_user: FetchUser | None = None,
    admin_source: AdminSource | None = None,
    on_auto_race: OnAutoRace | None = None,
    find_post_place: FindPostPlace | None = None,
) -> None:
    """Adds /dashboard, and /dashboard/admin when there's an `admin_source` and ADMIN_USER_IDS is set.
    The Auto mode page is on when there are admins or testers."""
    fetch = fetch_user or discord_fetcher(settings)
    admin_data = AdminData(db, admin_source) if admin_source is not None and settings.admin_user_ids else None
    secure = settings.public_url.startswith("https://")

    def set_cookie(response: web.StreamResponse, name: str, value: str, max_age: int) -> None:
        response.set_cookie(
            name, value, max_age=max_age, path=COOKIE_PATH, httponly=True, secure=secure, samesite="Lax"
        )

    def session_for(request: web.Request) -> WebSession | None:
        token = request.cookies.get(SESSION_COOKIE)
        return db.get_web_session(token) if token else None

    def require_session(request: web.Request) -> WebSession:
        session = session_for(request)
        if session is None:
            raise web.HTTPUnauthorized(headers=NO_STORE)
        return session

    def require_own_page(request: web.Request) -> None:
        """Refuse changes sent by another website. The SameSite cookie already blocks most of those, but not
        ones from other mogitracker.com subdomains."""
        origin = urlsplit(request.headers.get("Origin", ""))
        if not origin.netloc or origin.netloc != request.host:
            raise web.HTTPForbidden(text="wrong origin")

    def own_mogi(request: web.Request, session: WebSession, statuses: tuple[str, ...]) -> MogiRecord:
        """The mogi in the URL, if it's the user's and has one of these statuses."""
        found = db.get_mogi_for_user(0, session.user_id, int(request.match_info["mogi_id"]))
        if found is None or found.status not in statuses:
            raise web.HTTPNotFound()
        return found

    def is_admin(session: WebSession) -> bool:
        return admin_data is not None and session.user_id in settings.admin_user_ids

    def count_use(action: str, user_id: int, ok: bool = True) -> None:
        """Count a dashboard edit or delete next to the bot's commands. Never breaks the request."""
        try:
            db.record_command_use(action, user_id, ok)
        except Exception:
            logging.exception("Could not record a use of %s", action)

    @web.middleware
    async def save_failures(request: web.Request, handler: Any) -> web.StreamResponse:
        """Save unexpected errors for the admin page. aiohttp still logs them and answers with a 500."""
        try:
            return await handler(request)
        except (web.HTTPException, ConnectionError):  # normal replies, and visitors who disconnected
            raise
        except Exception as error:
            # The route's pattern, because the real path can hold an overlay's secret token.
            resource = request.match_info.route.resource
            route = resource.canonical if resource is not None else "?"
            try:
                session = session_for(request)
            except Exception:
                session = None
            save_error(db, f"web: {request.method} {route}", error, session.user_id if session else None)
            action = {"PUT": WEB_EDIT, "DELETE": WEB_DELETE}.get(request.method) if route.endswith("{mogi_id}") else None
            if action is not None and session is not None:
                count_use(action, session.user_id, ok=False)
            raise

    app.middlewares.append(save_failures)

    async def page(request: web.Request) -> web.Response:
        return web.Response(text=DASHBOARD_PAGE, content_type="text/html", headers=NO_STORE)

    async def to_dashboard(request: web.Request) -> web.Response:
        return redirect(COOKIE_PATH)

    async def login(request: web.Request) -> web.Response:
        """Send the user to Discord to log in. `state` is a random code that `callback` checks, so nobody can be logged in
        with a link someone else made."""
        state = secrets.token_urlsafe(24)
        query = urlencode(
            {
                "client_id": settings.discord_client_id,
                "redirect_uri": redirect_uri(settings),
                "response_type": "code",
                "scope": "identify",
                "state": state,
                "prompt": "none",
            }
        )
        response = redirect(f"https://discord.com/oauth2/authorize?{query}")
        set_cookie(response, STATE_COOKIE, state, STATE_MAX_AGE)
        return response

    async def callback(request: web.Request) -> web.Response:
        """Where Discord sends the user back to. Logs them in with a cookie."""
        expected = request.cookies.get(STATE_COOKIE, "")
        state = request.query.get("state", "")
        code = request.query.get("code", "")
        # The state cookie proves this browser started the login, so nobody can log you in as them.
        # Compared as bytes, because compare_digest refuses text with non-ASCII characters.
        matches = hmac.compare_digest(expected.encode(errors="replace"), state.encode(errors="replace"))
        if not expected or not matches or not code:
            response = redirect(f"{COOKIE_PATH}?login=failed")
            response.del_cookie(STATE_COOKIE, path=COOKIE_PATH)
            return response
        try:
            user = await fetch(code)
        # asyncio.TimeoutError isn't a ClientError on Python 3.9.
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, ValueError) as error:
            logging.exception("Dashboard login failed talking to Discord")
            save_error(db, "web: login", error)
            response = redirect(f"{COOKIE_PATH}?login=failed")
            response.del_cookie(STATE_COOKIE, path=COOKIE_PATH)
            return response
        old_token = request.cookies.get(SESSION_COOKIE)
        if old_token:
            db.delete_web_session(old_token)
        token = db.create_web_session(user.id, user.name, user.avatar)
        response = redirect(COOKIE_PATH)
        response.del_cookie(STATE_COOKIE, path=COOKIE_PATH)
        set_cookie(response, SESSION_COOKIE, token, SESSION_MAX_AGE)
        return response

    async def logout(request: web.Request) -> web.Response:
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            db.delete_web_session(token)
        response = redirect(COOKIE_PATH)
        response.del_cookie(SESSION_COOKIE, path=COOKIE_PATH)
        return response

    async def me(request: web.Request) -> web.Response:
        session = require_session(request)
        return web.json_response({**build_me(db, session), "admin": is_admin(session), "auto": settings.can_use_auto_mode(session.user_id), "auto_public": settings.auto_mode_public}, headers=NO_STORE)

    async def overlay(request: web.Request) -> web.Response:
        """Where the user's own overlay is, for the Overlay tab. The path is secret, so only they may get it."""
        session = require_session(request)
        return web.json_response({"path": f"/overlay/{db.get_overlay_token(session.user_id)}"}, headers=NO_STORE)

    async def overview(request: web.Request) -> web.Response:
        session = require_session(request)
        data = build_overview(db, session.user_id, parse_mode(request), parse_month(request))
        return web.json_response(data, headers=NO_STORE)

    async def courses(request: web.Request) -> web.Response:
        session = require_session(request)
        kind = request.query.get("kind", TRACK_KIND)
        if kind not in (TRACK_KIND, ROUTE_KIND):
            raise web.HTTPBadRequest(text="kind must be track or route")
        data = build_courses(db, session.user_id, parse_mode(request), kind, parse_month(request))
        return web.json_response(data, headers=NO_STORE)

    async def history(request: web.Request) -> web.Response:
        session = require_session(request)
        abbr = request.query.get("abbr", "")
        return web.json_response(build_history(db, session.user_id, parse_mode(request), abbr, parse_month(request)), headers=NO_STORE)

    async def mogis(request: web.Request) -> web.Response:
        session = require_session(request)
        tz = user_tz(db, session.user_id)
        found = completed_mogis(db, session.user_id, parse_mode(request), parse_month(request), tz)
        return web.json_response([mogi_json(m, tz) for m in found[::-1]], headers=NO_STORE)

    async def mogi(request: web.Request) -> web.Response:
        session = require_session(request)
        data = build_mogi(db, session.user_id, int(request.match_info["mogi_id"]))
        if data is None:
            raise web.HTTPNotFound()
        return web.json_response(data, headers=NO_STORE)

    async def edit_mogi(request: web.Request) -> web.Response:
        """Save changed races."""
        session = require_session(request)
        require_own_page(request)
        found = own_mogi(request, session, (STATUS_ACTIVE, STATUS_COMPLETED, STATUS_PARTIAL))
        try:
            changes = parse_race_changes(await request.json(), found.gamemode)
        except ValueError as error:  # includes invalid JSON
            raise web.HTTPBadRequest(text=str(error))
        if not db.edit_mogi(session.user_id, found.mogi_id, changes):
            raise web.HTTPNotFound()
        count_use(WEB_EDIT, session.user_id)
        return web.json_response(build_mogi(db, session.user_id, found.mogi_id), headers=NO_STORE)

    async def delete_mogi(request: web.Request) -> web.Response:
        session = require_session(request)
        require_own_page(request)
        found = own_mogi(request, session, (STATUS_COMPLETED,))
        if not db.soft_delete_mogi_for_user(0, session.user_id, found.mogi_id):
            raise web.HTTPNotFound()
        count_use(WEB_DELETE, session.user_id)
        return web.json_response({"deleted": found.mogi_id}, headers=NO_STORE)

    async def edit_options(request: web.Request) -> web.Response:
        require_session(request)
        return web.json_response({"courses": COURSE_NAMES, "points": POINTS_BY_GAMEMODE}, headers=NO_STORE)

    def require_admin(request: web.Request) -> WebSession:
        session = require_session(request)
        if not is_admin(session):
            raise web.HTTPNotFound()
        return session

    async def admin_page(request: web.Request) -> web.Response:
        session = session_for(request)
        if session is None:
            return redirect(COOKIE_PATH)
        if not is_admin(session):
            raise web.HTTPNotFound()
        return web.Response(text=ADMIN_PAGE, content_type="text/html", headers=NO_STORE)

    async def admin_api(request: web.Request) -> web.Response:
        require_admin(request)
        return web.json_response(await admin_data.load(), headers=NO_STORE)

    def require_auto_user(request: web.Request) -> WebSession:
        """Auto mode is only for admins and testers until it's public."""
        session = require_session(request)
        if not settings.can_use_auto_mode(session.user_id):
            raise web.HTTPNotFound()
        return session

    async def auto_file(request: web.Request) -> web.Response:
        """The Auto mode page's scripts."""
        path = AUTO_JS / f"{request.match_info['name']}.js"
        if not path.is_file():
            # Cloudflare remembers a plain 404 for hours, which would hide a script added since.
            raise web.HTTPNotFound(headers=NO_STORE)
        text = path.read_text(encoding="utf-8")
        return web.Response(text=text, content_type="text/javascript", headers=NO_STORE)

    async def auto_mogi(request: web.Request) -> web.Response:
        session = require_auto_user(request)
        place = find_post_place(session.user_id) if find_post_place is not None else None
        return web.json_response({"mogi": build_auto_mogi(db, session.user_id), "posts_in": place}, headers=NO_STORE)

    async def start_auto_mogi(request: web.Request) -> web.Response:
        """Starts a mogi in the same place as the user's last one. If one is already running, that one carries on."""
        session = require_auto_user(request)
        require_own_page(request)
        try:
            gamemode = parse_start(await request.json())
        except (ValueError, LookupError, RecursionError) as error:
            raise web.HTTPBadRequest(text=str(error))
        guild_id, channel_id = db.get_last_mogi_place(session.user_id)
        _, created = db.create_mogi_or_get_active(guild_id, session.user_id, gamemode, channel_id)
        if created:
            count_use(WEB_START, session.user_id)
        return web.json_response({}, headers=NO_STORE)

    async def cancel_auto_mogi(request: web.Request) -> web.Response:
        session = require_auto_user(request)
        require_own_page(request)
        if not db.cancel_empty_mogi(session.user_id, int(request.match_info["mogi_id"])):
            raise web.HTTPNotFound()
        count_use(WEB_CANCEL, session.user_id)
        return web.json_response({}, headers=NO_STORE)

    async def auto_race(request: web.Request) -> web.Response:
        session = require_auto_user(request)
        require_own_page(request)
        try:
            race = parse_auto_race(await request.json())
        except (ValueError, LookupError, RecursionError) as error:  # malformed JSON, unknown charset, absurd nesting
            raise web.HTTPBadRequest(text=str(error))
        return web.json_response(await on_auto_race(session.user_id, race), headers=NO_STORE)

    async def auto_unclear_route(request: web.Request) -> web.Response:
        """Keeps where a route's name was with the errors, so its start can be fixed."""
        session = require_auto_user(request)
        require_own_page(request)
        try:
            finish, x, y = parse_unclear_route(await request.json())
        except (ValueError, LookupError, RecursionError) as error:
            raise web.HTTPBadRequest(text=str(error))
        if not db.add_unclear_route(session.user_id, finish, x, y):
            raise web.HTTPTooManyRequests()
        return web.json_response({}, headers=NO_STORE)

    async def auto_report(request: web.Request) -> web.Response:
        """Keeps a "Report a problem" for the admin page."""
        session = require_auto_user(request)
        require_own_page(request)
        try:
            report = parse_report(await request.json())
        except (ValueError, LookupError, RecursionError) as error:
            raise web.HTTPBadRequest(text=str(error))
        saved = await asyncio.to_thread(
            db.add_auto_report, session.user_id, report.problem, report.note, report.race, report.details,
            report.map_picture, report.result_picture,
        )
        if not saved:
            raise web.HTTPTooManyRequests()
        return web.json_response({}, headers=NO_STORE)

    async def report_picture(request: web.Request) -> web.Response:
        require_admin(request)
        picture = db.get_auto_report_picture(int(request.match_info["report_id"]), request.match_info["kind"])
        if picture is None:
            raise web.HTTPNotFound()
        return web.Response(body=picture, content_type="image/jpeg", headers={**NO_STORE, "X-Content-Type-Options": "nosniff"})

    async def delete_auto_race(request: web.Request) -> web.Response:
        session = require_auto_user(request)
        require_own_page(request)
        if not db.delete_active_race(session.user_id, int(request.match_info["race_id"])):
            raise web.HTTPNotFound()
        count_use(WEB_DELETE_RACE, session.user_id)
        return web.json_response({}, headers=NO_STORE)

    async def auto_teams(request: web.Request) -> web.Response:
        session = require_auto_user(request)
        require_own_page(request)
        try:
            mogi_id, races, teams = parse_team_scores(await request.json())
        except (ValueError, LookupError, RecursionError) as error:
            raise web.HTTPBadRequest(text=str(error))
        if not db.set_team_scores(session.user_id, mogi_id, races, teams):
            raise web.HTTPNotFound()
        return web.json_response({"saved": teams is not None}, headers=NO_STORE)

    app.router.add_get(COOKIE_PATH, page)
    app.router.add_get(f"{COOKIE_PATH}/", to_dashboard)
    app.router.add_get(f"{COOKIE_PATH}/login", login)
    app.router.add_get(f"{COOKIE_PATH}/callback", callback)
    app.router.add_post(f"{COOKIE_PATH}/logout", logout)
    app.router.add_get(f"{COOKIE_PATH}/api/me", me)
    app.router.add_get(f"{COOKIE_PATH}/api/overview", overview)
    app.router.add_get(f"{COOKIE_PATH}/api/overlay", overlay)
    app.router.add_get(f"{COOKIE_PATH}/api/courses", courses)
    app.router.add_get(f"{COOKIE_PATH}/api/history", history)
    app.router.add_get(f"{COOKIE_PATH}/api/mogis", mogis)
    if admin_data is not None:
        app.router.add_get(f"{COOKIE_PATH}/admin", admin_page)
        app.router.add_get(f"{COOKIE_PATH}/api/admin", admin_api)
        app.router.add_get(COOKIE_PATH + "/api/admin/report/{report_id:[0-9]{1,18}}/{kind:map|result}.jpg", report_picture)
    if settings.auto_mode_enabled:
        app.router.add_get(COOKIE_PATH + "/auto/{name:[a-z_]+}.js", auto_file)
        app.router.add_get(f"{COOKIE_PATH}/api/auto/mogi", auto_mogi)
        app.router.add_post(f"{COOKIE_PATH}/api/auto/mogi", start_auto_mogi)
        app.router.add_delete(COOKIE_PATH + "/api/auto/mogi/{mogi_id:[0-9]{1,18}}", cancel_auto_mogi)
        app.router.add_post(f"{COOKIE_PATH}/api/auto/teams", auto_teams)
        app.router.add_delete(COOKIE_PATH + "/api/auto/race/{race_id:[0-9]{1,18}}", delete_auto_race)
        app.router.add_post(f"{COOKIE_PATH}/api/auto/unclear_route", auto_unclear_route)
        app.router.add_post(f"{COOKIE_PATH}/api/auto/report", auto_report)
        if on_auto_race is not None:
            app.router.add_post(f"{COOKIE_PATH}/api/auto/race", auto_race)
    # 18 digits at most, so the ID always fits in an SQLite integer.
    mogi_path = COOKIE_PATH + "/api/mogi/{mogi_id:[0-9]{1,18}}"
    app.router.add_get(mogi_path, mogi)
    app.router.add_put(mogi_path, edit_mogi)
    app.router.add_delete(mogi_path, delete_mogi)
    app.router.add_get(f"{COOKIE_PATH}/api/edit_options", edit_options)

"""Run the stream overlay on this PC with an example mogi, to see changes before deploying.

    .venv/Scripts/python.exe scripts/preview_overlay.py [--port 8796]

Then open http://127.0.0.1:8796/ for the customise page, /overlay/demo for the overlay itself, or
/demo-login for the web dashboard (logged in without Discord, with a few months of example mogis). That login is
also an admin, so /dashboard/admin works, with made-up players and servers.
Uses a temporary database, so nothing is saved. Courses show as abbreviations unless overlay_icons/
exists (see fetch_track_icons.py). Restart it to pick up code changes.
"""
from __future__ import annotations

import argparse
import random
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aiohttp import web  # noqa: E402

from mogi_tracker.admin import AdminSource, UserName  # noqa: E402
from mogi_tracker.auto_races import AutoRace  # noqa: E402
from mogi_tracker.config import OverlaySettings  # noqa: E402
from mogi_tracker.dashboard import COOKIE_PATH, SESSION_COOKIE  # noqa: E402
from mogi_tracker.database import TRACK_SEED, Database  # noqa: E402
from mogi_tracker.overlay import create_overlay_app  # noqa: E402
from mogi_tracker.routes import ROUTES  # noqa: E402

USER_ID = 1
TOKEN = "demo"
RACES = [("rMC", 3), ("CC", 1), ("WS→rKTB", 10), ("DKS", 2), ("rDH", 8), ("rDH2", 4), ("RR", 12)]
EXAMPLE_MOGIS = 60
# The admin page's other players. One name has HTML in it, to check the page shows it as text.
PLAYERS = {1: "Demo racer", 2: "Zoe", 3: "adam", 4: "<b>Mia</b>"}
COMMANDS = {"typed:race": 60, "race": 25, "mogi_start": 9, "mogi_stats": 4, "track_stats": 3, "overlay": 1}


def add_example_history(db: Database) -> None:
    """Completed mogis spread over the last few months, so the dashboard has something to show."""
    rng = random.Random(7)
    tracks = [abbr for abbr, _ in TRACK_SEED[:30]]
    routes = [f"{origin}→{destination}" for origin, destination in ROUTES[:25]]
    # Some tracks go better than others, so the best/worst lists mean something.
    skill = {abbr: rng.uniform(-2.5, 2.5) for abbr in tracks + routes}
    conn = db.connect()
    for index in range(EXAMPLE_MOGIS):
        gamemode = 24 if index % 6 == 5 else 12
        mogi_id, _ = db.create_mogi_or_get_active(0, USER_ID, gamemode)
        for _ in range(12):
            course = rng.choice(routes) if rng.random() < 0.3 else rng.choice(tracks)
            centre = gamemode * 0.42 + skill[course] - index * 0.02
            db.add_race_entry(mogi_id, course, max(1, min(gamemode, round(rng.gauss(centre, gamemode / 6)))))
        db.stop_mogi(mogi_id)
        when = f"2026-{9 + index * 4 // EXAMPLE_MOGIS:02d}-{1 + index % 27:02d}T19:{index % 60:02d}:00+00:00"
        with conn:
            conn.execute("UPDATE mogis SET created_at = ? WHERE id = ?", (when, mogi_id))
            conn.execute("UPDATE race_entries SET created_at = ? WHERE mogi_id = ?", (when, mogi_id))
    conn.close()


def add_example_players(db: Database) -> None:
    """Other people's mogis and command uses over the last six weeks, for the admin page."""
    rng = random.Random(8)
    now = datetime.now(timezone.utc)
    conn = db.connect()
    for user_id in list(PLAYERS)[1:]:
        for _ in range(12 * user_id):
            gamemode = rng.choice((12, 12, 24))
            mogi_id, _ = db.create_mogi_or_get_active(0, user_id, gamemode)
            for _ in range(rng.choice((12, 12, 12, 5))):
                db.add_race_entry(mogi_id, rng.choice(TRACK_SEED[:30])[0], rng.randint(1, gamemode))
            db.stop_mogi(mogi_id)
            when = (now - timedelta(hours=rng.uniform(1, 1000))).isoformat()
            with conn:
                conn.execute("UPDATE mogis SET created_at = ? WHERE id = ?", (when, mogi_id))
    with conn:
        for command, weight in COMMANDS.items():
            for _ in range(weight * 5):
                used = (now - timedelta(hours=rng.uniform(0, 1000))).isoformat()
                conn.execute(
                    "INSERT INTO command_usage (command, user_id, used_at, ok) VALUES (?, ?, ?, ?)",
                    (command, str(rng.choice(list(PLAYERS))), used, int(rng.random() > 0.03)),
                )
    conn.close()


def add_example_errors(db: Database) -> None:
    trace = 'Traceback (most recent call last):\n  File "bot.py", line 1, in race\n    ...\n'
    for _ in range(3):
        db.record_error("/leaderboard", "TimeoutError: ", trace + "TimeoutError", 2)
    db.record_error("recap card", "ValueError: <b>bad</b> glyph", trace + "ValueError: <b>bad</b> glyph", 4)
    db.record_error("web: login", "ClientError: Discord did not answer", trace + "ClientError")


async def example_name(user_id: int) -> UserName:
    return UserName(PLAYERS[user_id], f"player{user_id}")


async def example_servers() -> list[dict[str, object]]:
    return [{"id": "1", "name": "Demo Lounge", "members": 1520}, {"id": "2", "name": "Friends", "members": 8}]


def main() -> None:
    """Fill a temporary database with examples and serve the real pages from it."""
    parser = argparse.ArgumentParser(description="Preview the stream overlay with an example mogi.")
    parser.add_argument("--port", type=int, default=8796)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        db = Database(str(Path(folder) / "preview.db"))
        db.initialize()
        db.get_overlay_token(USER_ID)
        conn = db.connect()
        with conn:
            conn.execute("UPDATE overlay_tokens SET token = ?", (TOKEN,))
        conn.close()
        add_example_history(db)
        add_example_players(db)
        add_example_errors(db)
        mogi_id, _ = db.create_mogi_or_get_active(0, USER_ID, 12)
        for track, placement in RACES:
            db.add_race_entry(mogi_id, track, placement)

        async def home(request: web.Request) -> web.Response:
            raise web.HTTPFound(f"/overlay/{TOKEN}/customise")

        async def demo_login(request: web.Request) -> web.Response:
            response = web.Response(status=302, headers={"Location": COOKIE_PATH})
            token = db.create_web_session(USER_ID, "Demo racer", None)
            response.set_cookie(SESSION_COOKIE, token, path=COOKIE_PATH, httponly=True, samesite="Lax")
            return response

        async def save_race(user_id: int, race: AutoRace) -> dict[str, Any]:
            result = db.add_auto_race(
                user_id, race.gamemode, race.race_id, race.track_abbr, race.placement, race.started_ago, race.finished_ago
            )
            return {"status": result.status, "message": f"Not added ({result.status})."}

        # Dummy credentials: Log in with Discord won't work here, so /demo-login stands in for it.
        settings = OverlaySettings("127.0.0.1", args.port, f"http://127.0.0.1:{args.port}", "", "demo", "demo", frozenset({USER_ID}))
        admin = AdminSource(example_name, example_servers, lambda: [*list(COMMANDS)[1:], "help"])
        app = create_overlay_app(db, str(ROOT / "overlay_icons"), settings, admin, save_race, lambda user_id: "#mogi-chat")
        app.router.add_get("/", home)
        app.router.add_get("/demo-login", demo_login)
        web.run_app(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()

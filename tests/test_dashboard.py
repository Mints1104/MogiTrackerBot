from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from aiohttp.test_utils import TestClient, TestServer

from mogi_tracker.config import OverlaySettings
from mogi_tracker.dashboard import (
    SESSION_COOKIE,
    STATE_COOKIE,
    DiscordUser,
    add_dashboard_routes,
    build_overview,
)
from mogi_tracker.database import MAX_MOGI_RACES, Database
from mogi_tracker.overlay import create_overlay_app

USER = 77
OTHER = 88
SETTINGS = OverlaySettings("127.0.0.1", 0, "http://127.0.0.1:8080", "", "client", "secret")


def build_db(tmp_path: Path) -> Database:
    db = Database(str(tmp_path / "dashboard.db"))
    db.initialize()
    return db


def complete_mogi(db: Database, user: int = USER, placements: list[int] | None = None, track: str = "FO") -> int:
    mogi_id, _ = db.create_mogi_or_get_active(0, user, 12)
    for placement in placements or [1] * MAX_MOGI_RACES:
        db.add_race_entry(mogi_id, track, placement)
    db.stop_mogi(mogi_id)
    return mogi_id


def run(db: Database, scenario, user: DiscordUser | None = None) -> None:
    async def fetch_user(code: str) -> DiscordUser:
        assert code == "good-code"
        return user or DiscordUser(USER, "Racer", None)

    async def main() -> None:
        app = create_overlay_app(db, "")
        add_dashboard_routes(app, db, SETTINGS, fetch_user)
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            await scenario(client)
        finally:
            await client.close()

    asyncio.run(main())


async def log_in(client: TestClient) -> None:
    login = await client.get("/dashboard/login", allow_redirects=False)
    assert login.status == 302
    state = parse_qs(urlparse(login.headers["Location"]).query)["state"][0]
    callback = await client.get(f"/dashboard/callback?code=good-code&state={state}", allow_redirects=False)
    assert callback.status == 302
    assert callback.headers["Location"] == "/dashboard"


def test_web_sessions_store_only_a_hash_and_expire(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    token = db.create_web_session(USER, "Racer", "abc")

    session = db.get_web_session(token)
    assert session is not None and session.user_id == USER and session.avatar == "abc"
    with sqlite3.connect(db.db_path) as conn:
        stored = conn.execute("SELECT token_hash FROM web_sessions").fetchone()[0]
        assert stored != token
        conn.execute("UPDATE web_sessions SET expires_at = '2000-01-01T00:00:00+00:00'")
    assert db.get_web_session(token) is None

    db.initialize()  # prunes expired sessions
    with sqlite3.connect(db.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM web_sessions").fetchone()[0] == 0


def test_dashboard_is_off_without_discord_credentials(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def main() -> None:
        client = TestClient(TestServer(create_overlay_app(db, "", OverlaySettings("h", 1, "http://x", ""))))
        await client.start_server()
        try:
            assert (await client.get("/dashboard")).status == 404
        finally:
            await client.close()

    asyncio.run(main())


def test_login_redirects_to_discord_with_state_cookie(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def scenario(client: TestClient) -> None:
        response = await client.get("/dashboard/login", allow_redirects=False)
        location = urlparse(response.headers["Location"])
        query = parse_qs(location.query)
        assert location.netloc == "discord.com"
        assert query["client_id"] == ["client"]
        assert query["scope"] == ["identify"]
        assert query["redirect_uri"] == ["http://127.0.0.1:8080/dashboard/callback"]
        cookie = response.cookies[STATE_COOKIE]
        assert cookie.value == query["state"][0]
        assert cookie["httponly"] and cookie["path"] == "/dashboard"

    run(db, scenario)


def test_callback_rejects_a_wrong_state(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def scenario(client: TestClient) -> None:
        await client.get("/dashboard/login", allow_redirects=False)
        response = await client.get("/dashboard/callback?code=good-code&state=forged", allow_redirects=False)
        assert response.headers["Location"] == "/dashboard?login=failed"
        assert SESSION_COOKIE not in response.cookies
        assert (await client.get("/dashboard/api/me")).status == 401

    run(db, scenario)


def test_api_needs_a_login_and_logout_ends_it(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def scenario(client: TestClient) -> None:
        assert (await client.get("/dashboard/api/me")).status == 401
        assert (await client.get("/dashboard")).status == 200  # the page shows the login screen itself
        await log_in(client)
        me = await (await client.get("/dashboard/api/me")).json()
        assert me["user"]["name"] == "Racer"
        assert me["user"]["id"] == str(USER)
        slash = await client.get("/dashboard/", allow_redirects=False)
        assert slash.headers["Location"] == "/dashboard"
        await client.post("/dashboard/logout", allow_redirects=False)
        assert (await client.get("/dashboard/api/me")).status == 401

    run(db, scenario)


def test_api_only_shows_the_logged_in_users_data(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mine = complete_mogi(db, USER, [2] * MAX_MOGI_RACES)
    theirs = complete_mogi(db, OTHER, [1] * MAX_MOGI_RACES)

    async def scenario(client: TestClient) -> None:
        await log_in(client)
        mogis = await (await client.get("/dashboard/api/mogis?mode=12")).json()
        assert [m["id"] for m in mogis] == [mine]
        assert (await client.get(f"/dashboard/api/mogi/{theirs}")).status == 404
        detail = await (await client.get(f"/dashboard/api/mogi/{mine}")).json()
        assert [race["placement"] for race in detail["races"]] == [2] * MAX_MOGI_RACES
        courses = await (await client.get("/dashboard/api/courses?mode=12&kind=track")).json()
        assert courses == [{"abbr": "FO", "name": "Faraway Oasis", "races": 12, "average": 2.0, "best": 2, "worst": 2}]
        history = await (await client.get("/dashboard/api/history?mode=12&abbr=FO")).json()
        assert [point["placement"] for point in history] == [2] * MAX_MOGI_RACES

    run(db, scenario)


def test_api_rejects_bad_parameters(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def scenario(client: TestClient) -> None:
        await log_in(client)
        assert (await client.get("/dashboard/api/overview?mode=13")).status == 400
        assert (await client.get("/dashboard/api/overview?mode=12&month=2026-13")).status == 400
        assert (await client.get("/dashboard/api/courses?kind=cup")).status == 400
        for month in ("0000-01", "9999-12", "2026-12%0A"):
            assert (await client.get(f"/dashboard/api/courses?month={month}")).status == 400, month
        for mogi in ("abc", "-1", "99999999999999999999"):
            assert (await client.get(f"/dashboard/api/mogi/{mogi}")).status == 404, mogi
        garbled = await client.get("/dashboard/callback?state=%C3%A9&code=x", allow_redirects=False)
        assert garbled.headers["Location"] == "/dashboard?login=failed"

    run(db, scenario)


def test_overview_counts_completed_mogis_and_ranks_tracks(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    complete_mogi(db, placements=[1] * 6 + [3] * 6)
    complete_mogi(db, placements=[12] * MAX_MOGI_RACES, track="RR")
    partial, _ = db.create_mogi_or_get_active(0, USER, 12)
    db.add_race_entry(partial, "CC", 1)
    db.stop_mogi(partial)

    overview = build_overview(db, USER, 12, None)

    assert overview["mogis"] == 2
    assert overview["spread"][0] == 6 and overview["spread"][2] == 6 and overview["spread"][11] == 12
    assert overview["average_placement"] == (6 * 1 + 6 * 3 + 12 * 12) / 24
    assert [t["abbr"] for t in overview["best_tracks"]] == ["FO", "RR"]
    assert overview["recent"][0]["points"] < overview["recent"][1]["points"]
    assert build_overview(db, USER, 24, None)["mogis"] == 0


def test_logging_in_again_ends_the_old_session(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def scenario(client: TestClient) -> None:
        await log_in(client)
        first = client.session.cookie_jar.filter_cookies(client.make_url("/dashboard"))[SESSION_COOKIE].value
        await log_in(client)
        assert db.get_web_session(first) is None
        assert (await client.get("/dashboard/api/me")).status == 200

    run(db, scenario)


def test_track_history_follows_the_chosen_month(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    november = complete_mogi(db, placements=[5] * MAX_MOGI_RACES)
    complete_mogi(db, placements=[2] * MAX_MOGI_RACES)
    with sqlite3.connect(db.db_path) as conn:
        conn.execute("UPDATE mogis SET created_at = '2026-11-10T20:00:00+00:00' WHERE id = ?", (november,))
        conn.execute("UPDATE mogis SET created_at = '2026-12-10T20:00:00+00:00' WHERE id != ?", (november,))

    async def scenario(client: TestClient) -> None:
        await log_in(client)
        december = await (await client.get("/dashboard/api/history?mode=12&abbr=FO&month=2026-12")).json()
        assert [point["placement"] for point in december] == [2] * MAX_MOGI_RACES
        everything = await (await client.get("/dashboard/api/history?mode=12&abbr=FO")).json()
        assert len(everything) == 2 * MAX_MOGI_RACES
        assert (await client.get("/dashboard/api/history?mode=12&abbr=FO&month=bad")).status == 400

    run(db, scenario)

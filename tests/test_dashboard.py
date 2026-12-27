from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from mogi_tracker import dashboard
from mogi_tracker.config import OverlaySettings
from mogi_tracker.dashboard import (
    SESSION_COOKIE,
    STATE_COOKIE,
    COURSE_NAMES,
    DiscordUser,
    add_dashboard_routes,
    build_overview,
)
from mogi_tracker.database import MAX_MOGI_RACES, STATUS_ACTIVE, STATUS_COMPLETED, STATUS_DELETED, Database, RaceChange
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


def test_the_overlay_tab_gets_only_your_own_link(tmp_path: Path) -> None:
    """The link is the only thing protecting someone's overlay settings."""
    db = build_db(tmp_path)
    other = db.get_overlay_token(OTHER)

    async def scenario(client: TestClient) -> None:
        assert (await client.get("/dashboard/api/overlay")).status == 401
        await log_in(client)
        response = await client.get("/dashboard/api/overlay")
        assert response.headers["Cache-Control"] == "no-store"
        path = (await response.json())["path"]
        # The same link as /overlay gives in Discord, so overlays already in OBS keep working.
        assert path == f"/overlay/{db.get_overlay_token(USER)}" and other not in path
        assert (await client.get(path + "/state.json")).status == 200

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


def own_origin(client: TestClient) -> dict[str, str]:
    return {"Origin": str(client.make_url("/")).rstrip("/")}


def placements(db: Database, mogi_id: int) -> list[int]:
    return [entry.placement for entry in db.list_entries(mogi_id)]


def test_editing_a_mogi_changes_only_the_listed_races(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id = complete_mogi(db)

    async def scenario(client: TestClient) -> None:
        await log_in(client)
        races = [{"number": 3, "placement": 7}, {"number": 5, "placement": 1, "abbr": "WS→rKTB"}]
        response = await client.put(
            f"/dashboard/api/mogi/{mogi_id}", json={"races": races}, headers=own_origin(client)
        )
        assert response.status == 200
        saved = (await response.json())["races"]
        assert (saved[2]["abbr"], saved[2]["placement"], saved[2]["points"]) == ("FO", 7, 6)
        assert (saved[4]["abbr"], saved[4]["placement"]) == ("WS→rKTB", 1)

    run(db, scenario)
    assert placements(db, mogi_id) == [1, 1, 7] + [1] * 9


def test_a_mogi_can_be_edited_while_its_being_played(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    others, _ = db.create_mogi_or_get_active(0, OTHER, 12)
    for mogi in (mogi_id, others):
        db.add_race_entry(mogi, "FO", 11)
    body = {"races": [{"number": 1, "placement": 9}]}

    async def scenario(client: TestClient) -> None:
        await log_in(client)
        page = own_origin(client)
        assert (await client.put(f"/dashboard/api/mogi/{mogi_id}", json=body, headers=page)).status == 200
        assert (await client.put(f"/dashboard/api/mogi/{others}", json=body, headers=page)).status == 404
        db.stop_mogi(mogi_id)  # stopped early
        again = {"races": [{"number": 1, "placement": 2}]}
        assert (await client.put(f"/dashboard/api/mogi/{mogi_id}", json=again, headers=page)).status == 200

    run(db, scenario)
    assert (placements(db, mogi_id), placements(db, others)) == ([2], [11])


def test_bad_edits_change_nothing(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id = complete_mogi(db)
    good = {"number": 1, "placement": 2}
    bodies = [
        None,
        {},
        {"races": []},
        {"races": ["x"]},
        {"races": [good, {"number": 2, "placement": 13}]},
        {"races": [good, {"number": 2, "placement": True}]},
        {"races": [good, {"number": 2, "placement": "3"}]},
        {"races": [good, {"number": 13, "placement": 3}]},
        {"races": [good, {"number": 2, "placement": 3, "abbr": "Nowhere"}]},
        {"races": [good, {"number": 2, "placement": 3, "abbr": ["FO"]}]},
        {"races": [good, good]},
    ]

    async def scenario(client: TestClient) -> None:
        await log_in(client)
        url = f"/dashboard/api/mogi/{mogi_id}"
        for body in bodies:
            response = await client.put(url, json=body, headers=own_origin(client))
            assert response.status == 400, body
        broken = await client.put(url, data=b"\xff{", headers=own_origin(client))
        assert broken.status == 400

    run(db, scenario)
    assert placements(db, mogi_id) == [1] * MAX_MOGI_RACES


def test_deleting_a_mogi_takes_it_out_of_the_stats(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id = complete_mogi(db)

    async def scenario(client: TestClient) -> None:
        await log_in(client)
        url = f"/dashboard/api/mogi/{mogi_id}"
        assert (await client.delete(url, headers=own_origin(client))).status == 200
        assert (await (await client.get("/dashboard/api/mogis?mode=12")).json()) == []
        assert (await client.delete(url, headers=own_origin(client))).status == 404

    run(db, scenario)
    assert db.get_mogi_for_user(0, USER, mogi_id).status == STATUS_DELETED


def test_only_your_own_mogis_can_be_changed(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    theirs = complete_mogi(db, OTHER)
    active, _ = db.create_mogi_or_get_active(0, USER, 12)
    db.add_race_entry(active, "FO", 1)

    async def scenario(client: TestClient) -> None:
        body = {"races": [{"number": 1, "placement": 9}]}
        assert (await client.put(f"/dashboard/api/mogi/{theirs}", json=body)).status == 401
        assert (await client.delete(f"/dashboard/api/mogi/{theirs}")).status == 401
        await log_in(client)
        assert (await client.put(f"/dashboard/api/mogi/{theirs}", json=body, headers=own_origin(client))).status == 404
        for mogi_id in (theirs, active):
            url = f"/dashboard/api/mogi/{mogi_id}"
            assert (await client.delete(url, headers=own_origin(client))).status == 404

    run(db, scenario)
    assert placements(db, theirs) == [1] * MAX_MOGI_RACES
    assert db.get_mogi_for_user(0, OTHER, theirs).status == STATUS_COMPLETED
    assert db.get_mogi_for_user(0, USER, active).status == STATUS_ACTIVE


def test_changes_from_other_websites_are_refused(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id = complete_mogi(db)

    async def scenario(client: TestClient) -> None:
        await log_in(client)
        url = f"/dashboard/api/mogi/{mogi_id}"
        body = {"races": [{"number": 1, "placement": 9}]}
        for headers in ({}, {"Origin": "https://evil.example"}, {"Origin": "null"}):
            assert (await client.put(url, json=body, headers=headers)).status == 403
            assert (await client.delete(url, headers=headers)).status == 403

    run(db, scenario)
    assert placements(db, mogi_id) == [1] * MAX_MOGI_RACES


def test_edit_missing_a_race_rolls_back(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id = complete_mogi(db)
    assert not db.edit_mogi(USER, mogi_id, [RaceChange(1, 5), RaceChange(99, 5)])
    assert placements(db, mogi_id) == [1] * MAX_MOGI_RACES


def test_edit_options_can_be_typed_in_any_case(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def scenario(client: TestClient) -> None:
        assert (await client.get("/dashboard/api/edit_options")).status == 401
        await log_in(client)
        options = await (await client.get("/dashboard/api/edit_options")).json()
        assert options["courses"] == COURSE_NAMES
        assert options["points"]["12"][0] == 15 and len(options["points"]["24"]) == 24

    run(db, scenario)
    # The page looks up what was typed in lower case, so no two may only differ by case.
    assert len({abbr.lower() for abbr in COURSE_NAMES}) == len(COURSE_NAMES)
    assert len({name.lower() for name in COURSE_NAMES.values()}) == len(COURSE_NAMES)


def test_logging_in_leaves_the_bot_in_the_persons_apps(monkeypatch: pytest.MonkeyPatch) -> None:
    """Revoking the login's token would remove the bot from their Discord apps."""
    asked: list[str] = []

    async def token(request: web.Request) -> web.Response:
        asked.append(request.path)
        return web.json_response({"access_token": "secret"})

    async def me(request: web.Request) -> web.Response:
        asked.append(request.path)
        assert request.headers["Authorization"] == "Bearer secret"
        return web.json_response({"id": "5", "username": "mints", "global_name": "Mints", "avatar": None})

    async def revoke(request: web.Request) -> web.Response:
        asked.append(request.path)
        return web.json_response({})

    async def scenario() -> DiscordUser:
        app = web.Application()
        app.router.add_post("/oauth2/token", token)
        app.router.add_get("/users/@me", me)
        app.router.add_post("/oauth2/token/revoke", revoke)
        async with TestServer(app) as server:
            monkeypatch.setattr(dashboard, "DISCORD_API", str(server.make_url("")).rstrip("/"))
            return await dashboard.discord_fetcher(SETTINGS)("code")

    user = asyncio.run(scenario())
    assert (user.id, user.name) == (5, "Mints")
    assert asked == ["/oauth2/token", "/users/@me"]

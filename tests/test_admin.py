from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

from bot import MogiTrackerBot
from mogi_tracker.admin import AdminData, AdminSource, UserName
from mogi_tracker.config import parse_user_ids
from mogi_tracker.dashboard import DiscordUser, add_dashboard_routes
from mogi_tracker.database import Database
from mogi_tracker.overlay import create_overlay_app
from test_dashboard import OTHER, SETTINGS, USER, build_db, complete_mogi, log_in

PAGE = "/dashboard/admin"
API = "/dashboard/api/admin"


def make_source(lookups: list[int] | None = None, broken: tuple[int, ...] = ()) -> AdminSource:
    async def fetch_name(user_id: int) -> UserName:
        if lookups is not None:
            lookups.append(user_id)
        if user_id in broken:
            raise RuntimeError("no such user")
        return UserName(f"Name {user_id}", f"user{user_id}")

    async def fetch_servers() -> list[dict[str, object]]:
        return [{"id": "1", "name": "Lounge", "members": 5}]

    return AdminSource(fetch_name, fetch_servers, lambda: ["race", "help"])


def run_as(db: Database, scenario, admins: frozenset[int]) -> None:
    async def fetch_user(code: str) -> DiscordUser:
        return DiscordUser(USER, "Racer", None)

    async def main() -> None:
        app = create_overlay_app(db, "")
        add_dashboard_routes(app, db, replace(SETTINGS, admin_user_ids=admins), fetch_user, make_source())
        async with TestClient(TestServer(app)) as client:
            await scenario(client)

    asyncio.run(main())


def test_admin_can_open_the_page_until_they_log_out(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    complete_mogi(db, OTHER)

    async def scenario(client: TestClient) -> None:
        await log_in(client)
        assert (await (await client.get("/dashboard/api/me")).json())["admin"] is True
        page = await client.get(PAGE)
        assert page.status == 200
        assert page.headers["Cache-Control"] == "no-store"
        data = await (await client.get(API)).json()
        assert [user["name"] for user in data["users"]] == [f"Name {OTHER}"]
        assert data["servers"] == [{"id": "1", "name": "Lounge", "members": 5}]
        assert data["commands"] == ["help", "race"]
        await client.post("/dashboard/logout", allow_redirects=False)
        assert (await client.get(API)).status == 401

    run_as(db, scenario, frozenset({USER}))


@pytest.mark.parametrize("admins", [frozenset({OTHER}), frozenset()])
def test_other_users_get_not_found(tmp_path: Path, admins: frozenset[int]) -> None:
    async def scenario(client: TestClient) -> None:
        await log_in(client)
        assert (await (await client.get("/dashboard/api/me")).json())["admin"] is False
        for path in (PAGE, API):
            response = await client.get(path)
            assert response.status == 404
            assert "Name" not in await response.text()

    run_as(build_db(tmp_path), scenario, admins)


def test_logged_out_visitors_are_sent_to_the_login(tmp_path: Path) -> None:
    async def scenario(client: TestClient) -> None:
        page = await client.get(PAGE, allow_redirects=False)
        assert page.status == 302
        assert page.headers["Location"] == "/dashboard"
        assert (await client.get(API)).status == 401

    run_as(build_db(tmp_path), scenario, frozenset({USER}))


def test_track_totals_include_mogis_stopped_early_but_activity_does_not(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    complete_mogi(db, USER, [1] * 12)
    complete_mogi(db, OTHER, [3, 1])  # stopped after two races
    cancelled, _ = db.create_mogi_or_get_active(0, OTHER, 12)
    db.stop_mogi(cancelled)
    deleted = complete_mogi(db, OTHER, [2] * 12)
    db.soft_delete_mogi_for_user(0, OTHER, deleted)

    totals = db.get_all_track_totals()
    # races, placement total, points total, wins
    assert {row[3]: row[4:] for row in totals["rows"]} == {str(USER): [12, 12, 180, 12], str(OTHER): [2, 4, 25, 1]}
    assert totals["courses"]["FO"] == ["Faraway Oasis", "track"]
    assert [mogi["user"] for mogi in db.get_all_mogi_starts()] == [str(USER)]
    assert {user["id"]: user["completed"] for user in db.get_all_users()} == {str(USER): 1, str(OTHER): 0}


def test_command_usage_is_grouped_by_day_command_and_user(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    db.record_command_use("race", USER)
    db.record_command_use("race", USER, ok=False)
    db.record_command_use("race", OTHER)
    assert sorted(row[1:5] for row in db.get_command_usage()) == [["race", str(USER), 2, 1], ["race", str(OTHER), 1, 0]]


def test_people_who_only_used_a_command_get_a_name(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    db.record_command_use("help", USER)
    db.record_command_use("race", OTHER)
    data = asyncio.run(AdminData(db, make_source(broken=(OTHER,))).load())
    assert data["users"] == []
    assert data["names"] == {str(USER): [f"Name {USER}", f"user{USER}"]}


def test_names_are_remembered_and_a_failed_lookup_is_retried(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    complete_mogi(db, USER)
    complete_mogi(db, OTHER)
    lookups: list[int] = []

    async def main() -> None:
        data = AdminData(db, make_source(lookups, broken=(OTHER,)))
        first = await data.load()
        assert {user["id"]: user["name"] for user in first["users"]} == {str(USER): f"Name {USER}", str(OTHER): None}
        await data.load()

    asyncio.run(main())
    assert sorted(lookups) == [USER, OTHER, OTHER]


def test_slow_name_lookups_do_not_hold_up_the_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = build_db(tmp_path)
    complete_mogi(db, USER)
    monkeypatch.setattr("mogi_tracker.admin.NAME_LOOKUP_SECONDS", 0.05)

    async def never(user_id: int) -> UserName:
        await asyncio.sleep(60)
        raise AssertionError

    async def main() -> None:
        data = await asyncio.wait_for(AdminData(db, replace(make_source(), fetch_name=never)).load(), 5)
        assert data["users"][0]["name"] is None

    asyncio.run(main())


def test_a_typo_in_admin_ids_is_skipped() -> None:
    assert parse_user_ids(" 123, 456 ,") == frozenset({123, 456})
    assert parse_user_ids("123, me") == frozenset({123})
    assert parse_user_ids("") == frozenset()


def test_bot_supplies_names_servers_and_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def guilds(**kwargs: object):
        assert kwargs == {"limit": None}  # every server, not just the first 200
        yield SimpleNamespace(id=5, name="Lounge", approximate_member_count=20)

    async def main() -> None:
        bot = MogiTrackerBot(build_db(tmp_path), None)
        bot.register_commands()
        display = AsyncMock(return_value=SimpleNamespace(name="racer1", global_name="Racer"))
        monkeypatch.setattr(bot, "fetch_user", display)
        monkeypatch.setattr(bot, "fetch_guilds", guilds)
        source = bot.admin_source()
        assert await source.fetch_name(USER) == UserName("Racer", "racer1")
        display.return_value = SimpleNamespace(name="racer1", global_name=None)
        assert await source.fetch_name(USER) == UserName("racer1", "racer1")
        assert await source.fetch_servers() == [{"id": "5", "name": "Lounge", "members": 20}]
        assert "mogi_start" in source.command_names()

    asyncio.run(main())

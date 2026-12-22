from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp.test_utils import TestClient
from discord import app_commands

import bot as bot_module
from bot import LeaderboardView, MogiTrackerBot, UndoMogiStopButton, recap_file
from mogi_tracker import database
from mogi_tracker.database import Database
from mogi_tracker.errors import save_error
from test_admin import API, run_as
from test_dashboard import OTHER, USER, build_db, complete_mogi, log_in, own_origin, run


def boom(*args: object, **kwargs: object) -> None:
    raise RuntimeError("boom")


def sources(db: Database) -> list[tuple[str, str, str | None]]:
    return [(error["source"], error["message"], error["user"]) for error in db.get_all_errors()]


def failures(db: Database) -> list[tuple[str, int]]:
    return [(row[1], row[4]) for row in db.get_command_usage()]


def click(client: MogiTrackerBot) -> MagicMock:
    interaction = MagicMock(client=client, guild_id=5)
    interaction.user.id = USER
    interaction.response.is_done.return_value = True
    interaction.followup.send = AsyncMock()
    return interaction


def test_repeats_count_up_and_old_errors_go(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = build_db(tmp_path)
    for user in (USER, USER, OTHER, None, None):
        save_error(db, "/race", RuntimeError("x"), user)
    assert sorted((str(error["user"]), error["times"]) for error in db.get_all_errors()) == [
        (str(USER), 2), (str(OTHER), 1), ("None", 2)
    ]
    with sqlite3.connect(db.db_path) as conn:
        conn.execute("UPDATE error_log SET last_at = '2020-01-01T00:00:00+00:00' WHERE user_id IS NULL")
    assert len(db.get_all_errors()) == 2
    db.initialize()
    with sqlite3.connect(db.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM error_log").fetchone()[0] == 2

    monkeypatch.setattr(database, "MAX_SAVED_ERRORS", 3)
    for number in range(6):
        save_error(db, f"job {number}", RuntimeError("x"))
    assert [source for source, _, _ in sources(db)] == ["job 5", "job 4", "job 3"]


def test_saving_an_error_never_raises(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    db.record_error = boom
    save_error(db, "/race", RuntimeError("x"))


def test_failed_commands_and_buttons_are_saved_and_counted(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        interaction = click(client)
        interaction.command.qualified_name = "race"
        try:
            boom()
        except RuntimeError as error:
            command = MagicMock()
            command.name = "race"
            await client.on_app_command_error(interaction, app_commands.CommandInvokeError(command, error))
        assert sources(db) == [("/race", "RuntimeError: boom", str(USER))]
        assert "in boom" in db.get_all_errors()[0]["details"]

        view = LeaderboardView(12)
        await view.on_error(interaction, RuntimeError("boom"), view.children[0])
        client.undo_mogi_stop = AsyncMock(side_effect=RuntimeError("boom"))
        await UndoMogiStopButton(USER, 1).callback(interaction)
        assert {source for source, _, _ in sources(db)} == {"/race", "button: join leaderboard", "button: undo stop"}
        assert sorted(failures(db)) == [("button:join leaderboard", 1), ("button:undo stop", 1), ("race", 1)]

    asyncio.run(check())


def test_errors_in_typed_entries_and_recap_cards_are_saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = build_db(tmp_path)
    mogi_id = complete_mogi(db)
    monkeypatch.setattr(bot_module, "render_recap_card", boom)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        try:
            boom()
        except RuntimeError:
            await client.on_error("on_message", SimpleNamespace(author=SimpleNamespace(id=OTHER)))
        user = SimpleNamespace(id=USER, display_name="Me", name="me")
        assert await recap_file(db, user, mogi_id, None) is None

    asyncio.run(check())
    assert {(source, user) for source, _, user in sources(db)} == {("typed entry", str(OTHER)), ("recap card", str(USER))}


def test_dashboard_changes_are_counted_and_their_errors_saved(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id = complete_mogi(db)

    async def scenario(client: TestClient) -> None:
        await log_in(client)
        url = f"/dashboard/api/mogi/{mogi_id}"
        body = {"races": [{"number": 1, "placement": 4}]}
        assert (await client.put(url, json=body, headers=own_origin(client))).status == 200
        assert (await client.put(url, json={}, headers=own_origin(client))).status == 400
        assert sources(db) == []
        db.edit_completed_mogi = boom
        assert (await client.put(url, json=body, headers=own_origin(client))).status == 500
        assert (await client.delete(url, headers=own_origin(client))).status == 200

        db.get_overlay_user = boom
        assert (await client.get("/overlay/secret-token")).status == 500

    run(db, scenario)
    assert {(source, user) for source, _, user in sources(db)} == {
        ("web: PUT /dashboard/api/mogi/{mogi_id}", str(USER)),
        ("web: GET /overlay/{token}", None),
    }
    assert "secret-token" not in str(db.get_all_errors())
    usage = {row[1]: tuple(row[3:5]) for row in db.get_command_usage()}
    assert usage == {"web:edit mogi": (2, 1), "web:delete mogi": (1, 0)}


def test_admin_page_gets_errors_with_names(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    save_error(db, "/race", RuntimeError("x"), OTHER)
    save_error(db, "web: login", RuntimeError("y"))

    async def scenario(client: TestClient) -> None:
        await log_in(client)
        errors = (await (await client.get(API)).json())["errors"]
        assert [(error["source"], error["name"]) for error in errors] == [("web: login", None), ("/race", f"Name {OTHER}")]

    run_as(db, scenario, frozenset({USER}))

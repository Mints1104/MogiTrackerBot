from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import bot as bot_module
from bot import DM_GUILD_ID, OVERLAY_CUSTOMISE_NOTICE, LeaderboardPromptView, MogiTrackerBot
from mogi_tracker.config import OverlaySettings
from mogi_tracker.database import MAX_MOGI_RACES, ActiveMogi, Database

ME = 42
SERVER = 500
DASHBOARD = OverlaySettings("h", 1, "https://overlay.example.com", "", "client", "secret")


@pytest.fixture
def db(tmp_path: Path) -> Database:
    db = Database(str(tmp_path / "once.db"))
    db.initialize()
    return db


@pytest.fixture(autouse=True)
def quick_cards(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bot_module, "render_recap_card", lambda recap, names: b"png")


def user(user_id: int = ME) -> SimpleNamespace:
    return SimpleNamespace(id=user_id, display_name="Me", name="me")


def interaction(client: MogiTrackerBot, bot_dm: bool = True, guild_id: int | None = None) -> MagicMock:
    made = MagicMock(client=client, guild_id=guild_id, user=user())
    made.context.dm_channel = bot_dm
    made.message.interaction_metadata = None
    for name in ("defer", "send_message"):
        setattr(made.response, name, AsyncMock())
    made.followup.send = AsyncMock()
    made.edit_original_response = AsyncMock()
    return made


def start(client: MogiTrackerBot) -> str:
    made = interaction(client)
    asyncio.run(client.tree.get_command("mogi_start").callback(made, 12))
    client.db.stop_mogi(client.db.get_active_mogi(0, ME).mogi_id)
    return made.response.send_message.await_args.args[0]


def finish(client: MogiTrackerBot, board_id: int = DM_GUILD_ID, send: AsyncMock | None = None) -> AsyncMock:
    mogi_id, _ = client.db.create_mogi_or_get_active(board_id, ME, 12)
    for _ in range(MAX_MOGI_RACES):
        client.record_race_entry(ActiveMogi(mogi_id, 12), "FO", 1)
    send = send or AsyncMock()
    asyncio.run(client.send_mogi_saved(send, "Saved", user(), ActiveMogi(mogi_id, 12), board_id))
    return send


def labels(view: discord.ui.View) -> list[str]:
    return [item.label for item in view.children]


def test_dashboard_notice_shows_once(db: Database) -> None:
    client = MogiTrackerBot(db, None, DASHBOARD)
    client.register_commands()
    first = start(client)
    assert "[web dashboard](<https://overlay.example.com/dashboard>)" in first and len(first) < 2000
    assert "dashboard" not in start(client)


def test_dashboard_notice_waits_for_the_overlay_one(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    client = MogiTrackerBot(db, None, DASHBOARD)
    client.register_commands()
    monkeypatch.setattr(bot_module, "overlay_customise_notice", lambda db, user_id: OVERLAY_CUSTOMISE_NOTICE)
    text = start(client)
    assert OVERLAY_CUSTOMISE_NOTICE in text and "dashboard" not in text
    monkeypatch.setattr(bot_module, "overlay_customise_notice", lambda db, user_id: None)
    assert "web dashboard" in start(client)


def test_no_dashboard_notice_when_the_dashboard_is_off(db: Database) -> None:
    for overlay in (None, OverlaySettings("h", 1, "https://overlay.example.com", "")):
        assert MogiTrackerBot(db, None, overlay).dashboard_notice(ME) is None


def test_first_finished_mogi_offers_the_leaderboard_once(db: Database) -> None:
    client = MogiTrackerBot(db, None)
    sent = finish(client).await_args
    assert "Anyone who uses Mogi Tracker will be able to see your name" in sent.args[0]
    assert "file" in sent.kwargs and isinstance(sent.kwargs["view"], LeaderboardPromptView)
    assert sent.kwargs["view"].is_persistent()
    assert finish(client).await_args.args == ("Saved",)
    assert "view" not in finish(client, SERVER).await_args.kwargs


def test_offer_is_for_the_place_the_mogi_finished(db: Database) -> None:
    client = MogiTrackerBot(db, None)
    db.join_leaderboard(DM_GUILD_ID, ME, "Me")
    assert "view" not in finish(client).await_args.kwargs  # already on it, so nothing to offer
    sent = finish(client, SERVER).await_args
    assert "this server's leaderboard? People here" in sent.args[0] and "view" in sent.kwargs


def test_offer_survives_a_card_that_cant_be_sent_and_repeats_if_nothing_was(db: Database) -> None:
    client = MogiTrackerBot(db, None)
    forbidden = discord.Forbidden(MagicMock(status=403, reason="Forbidden"), "Missing Permissions")
    with pytest.raises(discord.Forbidden):
        finish(client, send=AsyncMock(side_effect=[forbidden, forbidden]))
    sent = finish(client, send=AsyncMock(side_effect=[forbidden, None])).await_args
    assert "Races" in sent.args[0] and "global leaderboard?" in sent.args[0] and "view" in sent.kwargs


def test_the_offers_button_joins_and_goes_away_only_in_dms(db: Database) -> None:
    client = MogiTrackerBot(db, None)

    async def check() -> None:
        in_dm = interaction(client)
        await client.join_from_prompt(in_dm, 12)
        assert db.is_on_leaderboard(DM_GUILD_ID, ME)
        in_dm.edit_original_response.assert_awaited_once_with(view=None)
        in_server = interaction(client, bot_dm=False, guild_id=SERVER)
        await client.join_from_prompt(in_server, 12)
        assert db.is_on_leaderboard(SERVER, ME)
        in_server.edit_original_response.assert_not_awaited()

    asyncio.run(check())


def test_bot_dms_show_only_the_button_you_need(db: Database) -> None:
    client = MogiTrackerBot(db, None)
    client.register_commands()

    async def check() -> None:
        async def shown(**where: object) -> list[str]:
            made = interaction(client, **where)
            await client.tree.get_command("leaderboard").callback(made, 12)
            return labels(made.followup.send.await_args.kwargs["view"])

        assert await shown() == ["Join"]
        click = interaction(client)
        await client.change_leaderboard_membership(click, 12, joining=True)
        assert labels(click.edit_original_response.await_args.kwargs["view"]) == ["Leave"]
        assert await shown() == ["Leave"]
        assert await shown(bot_dm=False) == ["Join", "Leave"]  # a DM with a friend
        assert await shown(bot_dm=False, guild_id=SERVER) == ["Join", "Leave"]

        again = interaction(client, bot_dm=False)
        await client.change_leaderboard_membership(again, 12, joining=True)
        reply = again.followup.send.await_args.args[0]
        assert reply.startswith("You're already on the global leaderboard.\n\nYou'll be ranked once")
        assert labels(again.edit_original_response.await_args.kwargs["view"]) == ["Join", "Leave"]

        click = interaction(client)
        await client.change_leaderboard_membership(click, 12, joining=False)
        assert labels(click.edit_original_response.await_args.kwargs["view"]) == ["Join"]

    asyncio.run(check())


PUBLIC = replace(DASHBOARD, auto_mode_public=True)


def test_auto_mode_is_mentioned_once_after_the_leaderboard_invite(db: Database) -> None:
    client = MogiTrackerBot(db, None, PUBLIC)
    texts = [finish(client).await_args.args[0] for _ in range(3)]
    assert ["/auto_mode" in text for text in texts] == [False, True, False]


def test_auto_mode_users_arent_told_about_it(db: Database) -> None:
    client = MogiTrackerBot(db, None, PUBLIC)
    finish(client)
    db.create_mogi_or_get_active(0, ME, 12)
    assert db.add_auto_race(ME, 12, "a" * 32, "FO", 1, 0, 0).status == "saved"
    db.stop_mogi(db.get_active_mogi(0, ME).mogi_id)
    assert "/auto_mode" not in finish(client).await_args.args[0]


@pytest.mark.parametrize("settings, public", [(DASHBOARD, False), (PUBLIC, True)])
def test_auto_mode_only_shows_once_its_public(db: Database, settings: OverlaySettings, public: bool) -> None:
    client = MogiTrackerBot(db, None, settings)
    client.register_commands()
    command = client.tree.get_command("auto_mode")
    assert (command is not None) == public
    message = client.overlay_link_message(ME, reset=False)
    assert ("/auto_mode" in message) == public and len(message) < 2000
    fields = [field.name for embed in bot_module.build_help_embeds(client.auto_mode_on) for field in embed.fields]
    assert ("auto_mode" in fields) == public
    if public:
        made = interaction(client)
        asyncio.run(command.callback(made))
        sent = made.response.send_message.await_args.kwargs
        assert sent["ephemeral"]
        assert [button.url for button in sent["view"].children] == [
            "https://overlay.example.com/dashboard#auto", "https://mogitracker.com/docs/#auto-mode"
        ]

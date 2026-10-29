from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord
from discord import app_commands

import bot as bot_module
from bot import (
    ERROR_NOTICE,
    TRACK_STATS_PAGE_SIZE,
    EmbedPaginationView,
    MogiTrackerBot,
    TrackStatsView,
)
from mogi_tracker.config import OverlaySettings
from mogi_tracker.database import MAX_MOGI_RACES, ROUTE_KIND, TRACK_KIND, Database
from mogi_tracker.routes import ROUTES, route_abbr

USER = 42
EMBED_DESCRIPTION_LIMIT = 4096


def build_db(tmp_path: Path) -> Database:
    db = Database(str(tmp_path / "views.db"))
    db.initialize()
    return db


def play_every_route(db: Database) -> None:
    """Complete enough 12p mogis to race every route at least once."""
    courses = [route_abbr(origin, destination) for origin, destination in ROUTES]
    while courses:
        mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
        for index in range(MAX_MOGI_RACES):
            course = courses.pop() if courses else "FO"
            db.add_race_entry(mogi_id, course, index + 1)
        db.stop_mogi(mogi_id)


def fake_interaction(user_id: int = USER, done: bool = False) -> MagicMock:
    interaction = MagicMock()
    interaction.user.id = user_id
    interaction.response.is_done.return_value = done
    interaction.response.send_message = AsyncMock()
    interaction.followup.send = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    return interaction


def track_stats_view(db: Database, output_mode: str = "table") -> TrackStatsView:
    return TrackStatsView(
        db=db,
        author_id=USER,
        guild_id=0,
        user_id=USER,
        gamemode=12,
        output_mode=output_mode,
        months=db.get_track_stats_months_for_user(0, USER, 12),
        initial_month="2000-01",
    )


def test_track_stats_pages_every_route_within_embed_limit(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    play_every_route(db)

    async def check(output_mode: str) -> None:
        view = track_stats_view(db, output_mode)
        view.kind = ROUTE_KIND
        view.showing_all_time = True
        view.refresh()

        expected_pages = -(-len(ROUTES) // TRACK_STATS_PAGE_SIZE)
        assert len(view.pages) == expected_pages
        assert view.page_prev_button in view.children
        assert view.page_prev_button.disabled
        assert not view.page_next_button.disabled

        shown = 0
        for index in range(expected_pages):
            view.page_index = index
            view._update_buttons()
            embed = view.build_embed()
            assert len(embed.description) <= EMBED_DESCRIPTION_LIMIT
            assert embed.footer.text == f"All Time · Page {index + 1}/{expected_pages}"
            shown += len(view.pages[index])
        assert shown == len(ROUTES)
        assert view.page_next_button.disabled

        # Switching back to tracks fits on one page, so the page buttons go away again.
        view.kind = TRACK_KIND
        view.refresh()
        assert view.page_index == 0
        assert view.page_prev_button not in view.children
        assert view.page_next_button not in view.children
        assert view.build_embed().footer.text == "All Time"

    asyncio.run(check("table"))
    asyncio.run(check("pt"))


def test_track_stats_single_page_has_no_page_buttons(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    for _ in range(MAX_MOGI_RACES):
        db.add_race_entry(mogi_id, "FO", 1)
    db.stop_mogi(mogi_id)

    async def check() -> None:
        view = track_stats_view(db)
        assert view.page_prev_button not in view.children
        assert "FO" in view.build_embed().description

    asyncio.run(check())


def test_views_reject_other_users() -> None:
    async def check() -> None:
        view = EmbedPaginationView([discord.Embed(title="a")], USER)
        stranger = fake_interaction(user_id=USER + 1)
        assert not await view.interaction_check(stranger)
        stranger.response.send_message.assert_awaited_once()
        assert view.last_interaction is None

        author = fake_interaction()
        assert await view.interaction_check(author)
        assert view.last_interaction is author

    asyncio.run(check())


def test_view_timeout_disables_buttons() -> None:
    async def check() -> None:
        view = EmbedPaginationView([discord.Embed(title="a"), discord.Embed(title="b")], USER)
        interaction = fake_interaction()
        view.last_interaction = interaction

        await view.on_timeout()

        assert all(item.disabled for item in view.children)
        interaction.edit_original_response.assert_awaited_once_with(view=view)

    asyncio.run(check())


def test_view_timeout_ignores_a_deleted_message() -> None:
    async def check() -> None:
        view = EmbedPaginationView([discord.Embed(title="a")], USER)
        interaction = fake_interaction()
        interaction.edit_original_response.side_effect = discord.NotFound(
            MagicMock(status=404, reason="Not Found"), "Unknown Message"
        )
        view.last_interaction = interaction

        await view.on_timeout()

    asyncio.run(check())


def test_app_command_errors_get_an_ephemeral_reply(tmp_path: Path) -> None:
    bot = MogiTrackerBot(build_db(tmp_path), None)
    error = app_commands.AppCommandError("boom")

    fresh = fake_interaction()
    asyncio.run(bot.on_app_command_error(fresh, error))
    fresh.response.send_message.assert_awaited_once_with(ERROR_NOTICE, ephemeral=True)

    # After a defer the initial response is used up, so the notice goes out as a follow-up.
    deferred = fake_interaction(done=True)
    asyncio.run(bot.on_app_command_error(deferred, error))
    deferred.followup.send.assert_awaited_once_with(ERROR_NOTICE, ephemeral=True)


def test_overlay_links_are_withheld_when_the_server_cannot_listen(
    tmp_path: Path, monkeypatch
) -> None:
    settings = OverlaySettings("0.0.0.0", 8080, "http://203.0.113.5:8080", "overlay_icons")
    bot = MogiTrackerBot(build_db(tmp_path), None, settings)
    monkeypatch.setattr(bot_module, "start_overlay_server", AsyncMock(return_value=None))
    monkeypatch.setattr(bot.tree, "sync", AsyncMock())

    asyncio.run(bot.setup_hook())

    assert bot.overlay_link_message(USER, reset=False) == (
        "The stream overlay isn't turned on for this bot."
    )

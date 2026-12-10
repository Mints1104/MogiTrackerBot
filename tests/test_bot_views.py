from __future__ import annotations

import asyncio
from datetime import timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import discord
from discord import app_commands

import bot as bot_module
from bot import (
    ERROR_NOTICE,
    find_timezone,
    match_timezones,
    TRACK_STATS_PAGE_SIZE,
    DeleteAllMogisView,
    UndoMogiStopButton,
    UndoMogiStopView,
    EmbedPaginationView,
    MogiPickerView,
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
    interaction.response.edit_message = AsyncMock()
    interaction.followup.send = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    return interaction


def track_stats_view(db: Database) -> TrackStatsView:
    return TrackStatsView(
        db=db,
        author_id=USER,
        guild_id=0,
        gamemode=12,
        months=db.get_track_stats_months_for_user(0, USER, 12),
        initial_month="2000-01",
    )


def test_track_stats_pages_every_route_within_embed_limit(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    play_every_route(db)

    async def check() -> None:
        view = track_stats_view(db)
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

    asyncio.run(check())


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


def test_delete_all_mogis_only_deletes_after_the_confirm_button(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    db.add_race_entry(mogi_id, "FO", 1)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        client.register_commands()
        assert client.tree.get_command("mogi_reset") is None
        command = client.tree.get_command("delete_all_mogis")

        interaction = fake_interaction()
        await command.callback(interaction)
        sent = interaction.response.send_message.await_args
        assert "1 mogi and 1 race" in sent.args[0]
        assert "/mogi_stop" in sent.args[0]
        assert sent.kwargs["ephemeral"]
        assert db.count_user_data(USER) == (1, 1)

        cancel = fake_interaction()
        view = sent.kwargs["view"]
        await view.cancel_button.callback(cancel)
        assert view.is_finished()
        assert db.count_user_data(USER) == (1, 1)
        assert cancel.response.edit_message.await_args.kwargs["view"] is None

        confirm = fake_interaction()
        view = DeleteAllMogisView(db, USER)
        await view.delete_button.callback(confirm)
        assert view.is_finished()
        assert db.count_user_data(USER) == (0, 0)
        assert confirm.response.edit_message.await_args.kwargs["content"] == "Deleted 1 mogi and 1 race."

        empty = fake_interaction()
        await command.callback(empty)
        assert "view" not in empty.response.send_message.await_args.kwargs

    asyncio.run(check())


def click(user_id: int = USER, age_seconds: float = 0) -> MagicMock:
    interaction = fake_interaction(user_id)
    interaction.message.created_at = discord.utils.utcnow() - timedelta(seconds=age_seconds)
    return interaction


def test_mogi_stop_cancels_with_an_undo_button(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    db.add_race_entry(mogi_id, "FO", 1)
    db.add_race_entry(mogi_id, "BC", 2)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        client.register_commands()
        stop = client.tree.get_command("mogi_stop")

        interaction = fake_interaction()
        await stop.callback(interaction)
        sent = interaction.response.send_message.await_args
        assert sent.args[0].startswith(f"Mogi #{mogi_id} cancelled after 2 races.")
        assert "don't count toward your stats" in sent.args[0]
        assert db.get_active_mogi(0, USER) is None

        view = sent.kwargs["view"]
        [button] = view.children
        assert button.item.custom_id == f"undo-stop:{USER}:{mogi_id}"

        undo = click()
        undo.client = client
        await button.callback(undo)
        assert view.is_finished()
        assert mogi_id not in client.undo_views
        assert undo.response.edit_message.await_args.kwargs["content"] == (
            f"Mogi #{mogi_id} resumed. Carry on from race 3."
        )
        active = db.get_active_mogi(0, USER)
        assert active is not None and active.mogi_id == mogi_id

    asyncio.run(check())


def test_undo_still_works_after_a_restart_within_five_minutes(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    db.add_race_entry(mogi_id, "FO", 1)
    db.stop_mogi(mogi_id)
    restarted = MogiTrackerBot(db, None)

    async def check() -> None:
        # What discord.py does with a click on a message sent before the restart.
        match = UndoMogiStopButton.__discord_ui_compiled_template__.fullmatch(f"undo-stop:{USER}:{mogi_id}")
        button = await UndoMogiStopButton.from_custom_id(click(), None, match)

        stranger = click(USER + 1)
        assert not await button.interaction_check(stranger)

        late = click(age_seconds=301)
        late.client = restarted
        await button.callback(late)
        assert "too late to undo" in late.response.send_message.await_args.args[0]
        assert db.get_active_mogi(0, USER) is None

        undo = click(age_seconds=240)
        undo.client = restarted
        await button.callback(undo)
        assert undo.response.edit_message.await_args.kwargs["content"] == (
            f"Mogi #{mogi_id} resumed. Carry on from race 2."
        )
        assert db.get_active_mogi(0, USER).mogi_id == mogi_id

    asyncio.run(check())


def test_undo_mogi_stop_refuses_once_another_mogi_started(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    old_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    db.stop_mogi(old_id)
    new_id, _ = db.create_mogi_or_get_active(0, USER, 24)
    client = MogiTrackerBot(db, None)

    async def check() -> None:
        view = UndoMogiStopView(USER, old_id, client.undo_views)
        interaction = click()
        interaction.client = client
        await view.children[0].callback(interaction)
        assert "can't be resumed" in interaction.response.send_message.await_args.args[0]
        assert not view.is_finished()
        assert db.get_active_mogi(0, USER).mogi_id == new_id

        # The timeout greys the button out and forgets the view.
        view.last_interaction = interaction
        await view.on_timeout()
        assert view.children[0].item.disabled
        assert old_id not in client.undo_views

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
    # The status loop waits for a login this test never does.
    monkeypatch.setattr(bot.status_loop, "start", MagicMock())

    asyncio.run(bot.setup_hook())

    assert bot.overlay_link_message(USER, reset=False) == (
        "The stream overlay isn't turned on for this bot."
    )


def test_find_timezone_accepts_loose_spellings() -> None:
    assert find_timezone("europe/london") == "Europe/London"
    assert find_timezone(" America/New York ") == "America/New_York"
    assert find_timezone("Mars/Olympus_Mons") is None


def test_match_timezones_ranks_city_prefix_first() -> None:
    # Europe/London is the only zone whose city starts with "lond".
    assert match_timezones("lond")[0] == "Europe/London"
    assert match_timezones("tokyo") == ["Asia/Tokyo"]
    assert match_timezones("new york") == ["America/New_York"]
    assert len(match_timezones("")) == 25


def test_timezone_command_sets_and_reports_the_zone(tmp_path: Path) -> None:
    bot = MogiTrackerBot(build_db(tmp_path), None)

    assert bot.timezone_message(USER, None).startswith("Your stats use UTC.")
    assert bot.timezone_message(USER, "Nowhere/Land").startswith("Unknown timezone 'Nowhere/Land'")
    assert bot.timezone_message(USER, "europe/london").startswith("Your timezone is now Europe/London.")
    assert bot.timezone_message(USER, None).startswith("Your stats use Europe/London.")
    assert str(bot.user_timezone(USER)) == "Europe/London"
    assert bot.user_timezone(USER + 1) is timezone.utc


def test_track_stats_view_groups_months_in_the_users_timezone(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    for _ in range(MAX_MOGI_RACES):
        db.add_race_entry(mogi_id, "FO", 1)
    with db.connect() as conn:
        conn.execute(
            "UPDATE mogis SET created_at = ? WHERE id = ?",
            ("2026-09-30T23:30:00+00:00", mogi_id),
        )
    db.stop_mogi(mogi_id)
    london = ZoneInfo("Europe/London")

    async def check() -> None:
        view = TrackStatsView(
            db=db,
            author_id=USER,
            guild_id=0,
            gamemode=12,
            months=db.get_track_stats_months_for_user(0, USER, 12, tz=london),
            initial_month="2026-10",
            tz=london,
        )
        embed = view.build_embed()
        assert embed.footer.text == "October 2026"
        assert "FO" in embed.description

    asyncio.run(check())


def picker_db(tmp_path: Path, mogis: int) -> Database:
    db = build_db(tmp_path)
    for _ in range(mogis):
        mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
        for placement in range(1, MAX_MOGI_RACES + 1):
            db.add_race_entry(mogi_id, "FO", placement)
        db.stop_mogi(mogi_id)
    return db


def test_mogi_picker_pages_25_at_a_time_and_opens_a_mogi(tmp_path: Path) -> None:
    db = picker_db(tmp_path, 30)

    async def check() -> None:
        mogis = db.list_mogi_summaries_for_user(USER)
        view = MogiPickerView(db, USER, mogis)
        assert len(view.select.options) == 25
        assert view.select.options[0].label == f"#{mogis[0].mogi_id} · 12p · 82 pts"
        assert "avg 6.5 · completed" in view.select.options[0].description
        assert view.newer_button.disabled and not view.older_button.disabled

        interaction = fake_interaction()
        interaction.response.edit_message = AsyncMock()
        await view.on_older(interaction)
        assert len(view.select.options) == 5
        assert "26–30" in view.build_embed().description

        view.select._values = [view.select.options[0].value]
        await view.on_select(interaction)
        embed = view.build_embed()
        assert embed.title == f"Mogi #{mogis[25].mogi_id} · 12p"
        fields = {field.name: field.value for field in embed.fields}
        assert fields["Score"] == "82 pts"
        assert fields["Best / worst"] == "1st / 12th"
        assert "FO" in fields["Races"] and "12th" in fields["Races"]
        assert view.children == [view.back_button]

        await view.on_back(interaction)
        assert view.page_index == 1 and view.select in view.children

    asyncio.run(check())


def test_mogi_picker_single_page_has_no_page_buttons(tmp_path: Path) -> None:
    db = picker_db(tmp_path, 2)

    async def check() -> None:
        view = MogiPickerView(db, USER, db.list_mogi_summaries_for_user(USER))
        assert view.children == [view.select]
        assert view.build_embed().description == "2 mogis tracked."

    asyncio.run(check())


def test_mogi_picker_timeout_disables_the_menu(tmp_path: Path) -> None:
    db = picker_db(tmp_path, 1)

    async def check() -> None:
        view = MogiPickerView(db, USER, db.list_mogi_summaries_for_user(USER))
        await view.on_timeout()
        assert view.select.disabled

    asyncio.run(check())


def test_mogi_picker_reloads_mogis_changed_while_the_menu_is_open(tmp_path: Path) -> None:
    db = picker_db(tmp_path, 2)

    async def check() -> None:
        mogis = db.list_mogi_summaries_for_user(USER)
        newest, oldest = mogis[0].mogi_id, mogis[1].mogi_id
        view = MogiPickerView(db, USER, mogis)
        interaction = fake_interaction()
        interaction.response.edit_message = AsyncMock()

        # Race 1 was a 1st (15 pts); turning it into a 12th (1 pt) takes 14 off the 82.
        db.update_race_entry(newest, 1, 12)
        view.select._values = [str(newest)]
        await view.on_select(interaction)
        fields = {field.name: field.value for field in view.build_embed().fields}
        assert fields["Score"] == "68 pts"
        assert fields["Best / worst"] == "2nd / 12th ×2"

        db.soft_delete_mogi_for_user(0, USER, oldest)
        await view.on_back(interaction)
        assert [option.value for option in view.select.options] == [str(newest)]

        view.select._values = [str(newest)]
        db.soft_delete_mogi_for_user(0, USER, newest)
        await view.on_select(interaction)
        assert view.selected is None
        assert view.build_embed().title == "No mogis left to view"
        interaction.followup.send.assert_awaited_once()

    asyncio.run(check())


def test_delete_mogi_lists_only_finished_mogis(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    done_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    for _ in range(MAX_MOGI_RACES):
        db.add_race_entry(done_id, "FO", 1)
    db.stop_mogi(done_id)
    active_id, _ = db.create_mogi_or_get_active(0, USER, 12)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        client.register_commands()
        assert client.tree.get_command("mogi_delete") is None
        command = client.tree.get_command("delete_mogi")
        autocomplete = command._params["mogi"].autocomplete

        choices = await autocomplete(fake_interaction(), "")
        assert [choice.value for choice in choices] == [done_id]

        refused = fake_interaction()
        await command.callback(refused, active_id)
        assert "/mogi_stop" in refused.response.send_message.await_args.args[0]

        deleted = fake_interaction()
        await command.callback(deleted, done_id)
        assert deleted.response.send_message.await_args.args[0].startswith(f"Deleted mogi #{done_id}.")

    asyncio.run(check())


def test_race_commands_need_an_active_mogi(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        client.register_commands()
        for name, args, expected in [
            ("race", ("FO", 1), bot_module.NO_ACTIVE_MOGI_MESSAGE),
            ("delete_race", (1,), bot_module.NO_ACTIVE_MOGI_MESSAGE),
            ("edit_race", (1, 1), "You have no active mogi. To fix a finished one, use /mogi_edit_race."),
            ("mogi_stop", (), "You have no active mogi to stop."),
        ]:
            interaction = fake_interaction()
            await client.tree.get_command(name).callback(interaction, *args)
            sent = interaction.response.send_message.await_args
            assert sent.args[0] == expected, name
            assert sent.kwargs["ephemeral"], name

    asyncio.run(check())


def test_stats_commands_explain_when_no_mogi_is_completed(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    db.add_race_entry(mogi_id, "FO", 1)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        client.register_commands()
        for name in ("mogi_stats", "mogi_history", "profile"):
            interaction = fake_interaction()
            await client.tree.get_command(name).callback(interaction, 12)
            sent = interaction.response.send_message.await_args
            assert sent.args[0] == (
                f"No completed 12p mogis found yet. Finish one first, then try /{name}."
            )
            assert sent.kwargs["ephemeral"]

    asyncio.run(check())


def test_mogi_stop_completes_a_full_mogi_without_undo(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    # Added straight to the database, so the mogi stays open after race 12 (/race would close it).
    for _ in range(MAX_MOGI_RACES):
        db.add_race_entry(mogi_id, "FO", 1)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        client.register_commands()
        interaction = fake_interaction()
        await client.tree.get_command("mogi_stop").callback(interaction)
        sent = interaction.response.send_message.await_args
        assert sent.args[0] == (
            f"Mogi #{mogi_id} completed ({MAX_MOGI_RACES}/{MAX_MOGI_RACES} races). "
            "See it in /mogi_stats gamemode:12."
        )
        assert "view" not in sent.kwargs
        assert db.get_active_mogi(0, USER) is None

    asyncio.run(check())


def test_track_stats_buttons_switch_period_kind_and_page(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    play_every_route(db)
    # Another user's races must never show up in this user's stats.
    other_id, _ = db.create_mogi_or_get_active(0, USER + 1, 12)
    for _ in range(MAX_MOGI_RACES):
        db.add_race_entry(other_id, "rMC1", 1)
    db.stop_mogi(other_id)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        client.register_commands()
        interaction = fake_interaction()
        await client.tree.get_command("track_stats").callback(interaction, 12)
        view = interaction.response.send_message.await_args.kwargs["view"]

        async def press(button: discord.ui.Button) -> discord.Embed:
            clicked = fake_interaction()
            await button.callback(clicked)
            edited = clicked.response.edit_message.await_args.kwargs
            assert edited["view"] is view
            return edited["embed"]

        embed = await press(view.all_time_button)
        assert embed.footer.text == "All Time"
        assert view.prev_button.disabled and view.next_button.disabled
        assert "FO" in embed.description and "rMC1" not in embed.description

        embed = await press(view.kind_button)
        assert embed.title == "Route Stats (12p)"
        assert "\u2192" in embed.description
        assert "\nFO " not in embed.description  # no plain track rows (routes like PS\u2192FO are fine)
        route_pages = len(view.pages)
        assert route_pages > 1
        assert embed.footer.text == f"All Time · Page 1/{route_pages}"

        embed = await press(view.page_next_button)
        assert embed.footer.text == f"All Time · Page 2/{route_pages}"
        embed = await press(view.page_prev_button)
        assert embed.footer.text == f"All Time · Page 1/{route_pages}"

        embed = await press(view.kind_button)
        assert embed.title == "Track Stats (12p)"
        assert "\u2192" not in embed.description
        assert not (await press(view.all_time_button)).footer.text.startswith("All Time")

    asyncio.run(check())


def test_pagination_buttons_stop_at_the_first_and_last_page() -> None:
    pages = [discord.Embed(title=str(number)) for number in range(4)]

    async def check() -> None:
        view = EmbedPaginationView(pages, USER)
        assert view.first_button.disabled and view.prev_button.disabled
        titles = []
        for button in (
            view.last_button,
            view.next_button,
            view.first_button,
            view.prev_button,
            view.next_button,
        ):
            clicked = fake_interaction()
            await button.callback(clicked)
            titles.append(clicked.response.edit_message.await_args.kwargs["embed"].title)
        assert titles == ["3", "3", "0", "0", "1"]
        assert view.page_button.label == "2/4"
        assert not view.prev_button.disabled and not view.next_button.disabled

    asyncio.run(check())

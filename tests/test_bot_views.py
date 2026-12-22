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
    DeleteStoppedMogiButton,
    MogiStopView,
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


def shown_embed(interaction: MagicMock, view: discord.ui.View) -> discord.Embed:
    """The embed a button click put on the message, which must have been edited exactly once."""
    interaction.response.edit_message.assert_awaited_once()
    edited = interaction.response.edit_message.await_args.kwargs
    assert edited["view"] is view
    return edited["embed"]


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


def test_mogi_stop_keeps_the_races_and_can_be_undone(tmp_path: Path) -> None:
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
        assert sent.args[0].startswith(f"**Mogi #{mogi_id} stopped after 2 races.**")
        assert "count toward your track stats" in sent.args[0]
        assert db.get_active_mogi(0, USER) is None

        view = sent.kwargs["view"]
        button, delete = view.children
        assert delete.item.custom_id == f"delete-stopped:{USER}:{mogi_id}"
        assert button.item.custom_id == f"undo-stop:{USER}:{mogi_id}"

        undo = click()
        undo.client = client
        await button.callback(undo)
        assert view.is_finished()
        assert mogi_id not in client.stop_views
        assert undo.response.edit_message.await_args.kwargs["content"] == (
            f"**Mogi #{mogi_id} resumed.** Carry on from race 3."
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
            f"**Mogi #{mogi_id} resumed.** Carry on from race 2."
        )
        assert db.get_active_mogi(0, USER).mogi_id == mogi_id

    asyncio.run(check())


def test_mogi_stop_delete_button_drops_the_races_from_stats(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    db.add_race_entry(mogi_id, "FO", 1)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        client.register_commands()
        interaction = fake_interaction()
        await client.tree.get_command("mogi_stop").callback(interaction)
        view = interaction.response.send_message.await_args.kwargs["view"]
        assert [row.races for row in db.get_track_stats_for_user(0, USER, 12)] == [1]

        # Clicked through the custom_id, as it would be after a restart.
        match = DeleteStoppedMogiButton.__discord_ui_compiled_template__.fullmatch(
            f"delete-stopped:{USER}:{mogi_id}"
        )
        button = await DeleteStoppedMogiButton.from_custom_id(click(), None, match)
        assert not await button.interaction_check(click(USER + 1))
        delete = click()
        delete.client = client
        await button.callback(delete)
        assert "deleted" in delete.response.edit_message.await_args.kwargs["content"]
        assert view.is_finished() and mogi_id not in client.stop_views
        assert db.get_track_stats_for_user(0, USER, 12) == []
        assert not db.reopen_stopped_mogi(USER, mogi_id)

    asyncio.run(check())


def test_delete_button_leaves_a_resumed_mogi_alone(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    db.add_race_entry(mogi_id, "FO", 1)
    db.stop_mogi(mogi_id)
    db.reopen_stopped_mogi(USER, mogi_id)

    async def check() -> None:
        interaction = click()
        interaction.client = MogiTrackerBot(db, None)
        await DeleteStoppedMogiButton(USER, mogi_id).callback(interaction)
        assert "can't be deleted" in interaction.response.send_message.await_args.args[0]
        assert db.get_active_mogi(0, USER).mogi_id == mogi_id

    asyncio.run(check())


def test_mogi_stop_without_races_only_offers_undo(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    db.create_mogi_or_get_active(0, USER, 12)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        client.register_commands()
        interaction = fake_interaction()
        await client.tree.get_command("mogi_stop").callback(interaction)
        [button] = interaction.response.send_message.await_args.kwargs["view"].children
        assert isinstance(button, UndoMogiStopButton)

    asyncio.run(check())


def test_undo_mogi_stop_refuses_once_another_mogi_started(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    old_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    db.stop_mogi(old_id)
    new_id, _ = db.create_mogi_or_get_active(0, USER, 24)
    client = MogiTrackerBot(db, None)

    async def check() -> None:
        view = MogiStopView(USER, old_id, client.stop_views, can_delete=False)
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
        assert old_id not in client.stop_views

    asyncio.run(check())


def test_views_reject_other_users() -> None:
    async def check() -> None:
        view = EmbedPaginationView([discord.Embed(title="a")], USER)
        stranger = fake_interaction(user_id=USER + 1)
        assert not await view.interaction_check(stranger)
        stranger.response.send_message.assert_awaited_once_with(
            bot_module.NOT_YOUR_BUTTONS_MESSAGE, ephemeral=True
        )
        assert view.last_interaction is None

        undo = UndoMogiStopButton(USER, 1)
        stranger = fake_interaction(user_id=USER + 1)
        assert not await undo.interaction_check(stranger)
        stranger.response.send_message.assert_awaited_once_with(
            bot_module.NOT_YOUR_BUTTONS_MESSAGE, ephemeral=True
        )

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

        older = fake_interaction()
        await view.on_older(older)
        assert len(view.select.options) == 5
        assert shown_embed(older, view).description == (
            "30 mogis tracked · showing 26–30, newest first."
        )

        newer = fake_interaction()
        await view.on_newer(newer)
        assert "showing 1–25" in shown_embed(newer, view).description
        await view.on_older(fake_interaction())

        view.select._values = [view.select.options[0].value]
        picked = fake_interaction()
        await view.on_select(picked)
        embed = shown_embed(picked, view)
        assert embed.title == f"Mogi #{mogis[25].mogi_id} · 12p"
        fields = {field.name: field.value for field in embed.fields}
        assert fields["Score"] == "82 pts"
        assert fields["Best / worst"] == "1st / 12th"
        assert "FO" in fields["Races"] and "12th" in fields["Races"]
        assert view.children == [view.back_button, view.recap_button]

        recap = fake_interaction()
        recap.response.defer = AsyncMock()
        recap.user.display_name = recap.user.name = "Racer"
        await view.on_recap(recap)
        assert recap.followup.send.await_args.kwargs["file"].filename == f"mogi_{mogis[25].mogi_id}.png"

        back = fake_interaction()
        await view.on_back(back)
        assert view.page_index == 1 and view.select in view.children
        assert "showing 26–30" in shown_embed(back, view).description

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
        gone = fake_interaction()
        await view.on_select(gone)
        assert view.selected is None
        assert shown_embed(gone, view).title == "No mogis left to view"
        gone.followup.send.assert_awaited_once()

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

        again = fake_interaction()
        await command.callback(again, done_id)
        again.response.send_message.assert_awaited_once_with(
            f"Mogi #{done_id} is already deleted.", ephemeral=True
        )

    asyncio.run(check())


def test_race_commands_need_an_active_mogi(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        client.register_commands()
        for name, args, expected in [
            ("race", ("FO", 1), bot_module.NO_ACTIVE_MOGI_MESSAGE),
            ("delete_race", (1,), bot_module.NO_ACTIVE_MOGI_MESSAGE),
            (
                "edit_race",
                (1, 1),
                "You have no active mogi. To fix an earlier one, pick it in the `mogi_id` option.",
            ),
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
                f"No completed 12p mogis found yet. Finish one first, then try `/{name}`."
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
            f"**Mogi #{mogi_id} completed ({MAX_MOGI_RACES}/{MAX_MOGI_RACES} races).** "
            "See it in `/mogi_stats gamemode:12`."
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
            return shown_embed(clicked, view)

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


def test_track_stats_month_buttons_show_that_months_races(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    for month, track in (("2026-08", "FO"), ("2026-09", "BC")):
        mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
        for _ in range(MAX_MOGI_RACES):
            db.add_race_entry(mogi_id, track, 1)
        db.stop_mogi(mogi_id)
        with db.connect() as conn:
            conn.execute(
                "UPDATE mogis SET created_at = ? WHERE id = ?", (f"{month}-15T12:00:00+00:00", mogi_id)
            )

    async def check() -> None:
        view = TrackStatsView(
            db=db,
            author_id=USER,
            guild_id=0,
            gamemode=12,
            months=db.get_track_stats_months_for_user(0, USER, 12),
            initial_month="2026-09",
        )
        assert view.build_embed().footer.text == "September 2026"
        assert view.next_button.disabled and not view.prev_button.disabled

        clicked = fake_interaction()
        await view.prev_button.callback(clicked)
        embed = shown_embed(clicked, view)
        assert embed.footer.text == "August 2026"
        assert "FO" in embed.description and "BC" not in embed.description
        assert view.prev_button.disabled and not view.next_button.disabled

        clicked = fake_interaction()
        await view.next_button.callback(clicked)
        embed = shown_embed(clicked, view)
        assert embed.footer.text == "September 2026"
        assert "BC" in embed.description and "FO" not in embed.description

    asyncio.run(check())


def test_edit_race_with_a_mogi_id_fixes_only_your_own_undeleted_mogis(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    for _ in range(MAX_MOGI_RACES):
        db.add_race_entry(mogi_id, "FO", 5)
    db.stop_mogi(mogi_id)
    # A 24p mogi in progress, which an edit with another mogi's ID must leave alone.
    active_id, _ = db.create_mogi_or_get_active(0, USER, 24)
    for _ in range(4):
        db.add_race_entry(active_id, "PS", 20)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        client.register_commands()
        assert client.tree.get_command("mogi_edit_race") is None
        command = client.tree.get_command("edit_race")
        choices = await command._params["mogi_id"].autocomplete(fake_interaction(), "")
        assert [choice.value for choice in choices] == [active_id, mogi_id]
        not_found = f"I could not find mogi #{mogi_id} for your account."

        edited = fake_interaction()
        await command.callback(edited, 3, 1, mogi_id=mogi_id)
        assert not edited.response.send_message.await_args.kwargs["ephemeral"]
        assert [entry.placement for entry in db.list_entries(mogi_id)][:4] == [5, 5, 1, 5]

        await command.callback(fake_interaction(), 4, 2, "BC", mogi_id)
        fourth = db.list_entries(mogi_id)[3]
        assert (fourth.track_abbr, fourth.placement) == ("BC", 2)

        # Discord allows up to 24, so the 12p limit has to come from the mogi itself.
        too_high = fake_interaction()
        await command.callback(too_high, 3, 20, mogi_id=mogi_id)
        too_high.response.send_message.assert_awaited_once_with(
            f"Placement must be between 1 and 12 for mogi #{mogi_id}.", ephemeral=True
        )

        stranger = fake_interaction(user_id=USER + 1)
        await command.callback(stranger, 3, 12, mogi_id=mogi_id)
        stranger.response.send_message.assert_awaited_once_with(not_found, ephemeral=True)

        db.soft_delete_mogi_for_user(0, USER, mogi_id)
        deleted = fake_interaction()
        await command.callback(deleted, 3, 12, mogi_id=mogi_id)
        deleted.response.send_message.assert_awaited_once_with(not_found, ephemeral=True)
        assert db.list_entries(mogi_id)[2].placement == 1

        assert [entry.placement for entry in db.list_entries(active_id)] == [20] * 4
        await command.callback(fake_interaction(), 3, 18)
        assert [entry.placement for entry in db.list_entries(active_id)] == [20, 20, 18, 20]

    asyncio.run(check())


def test_race_commands_record_edit_delete_and_finish_a_mogi(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)

    async def check() -> None:
        client = MogiTrackerBot(db, None)
        client.register_commands()

        async def run(name: str, *args: object) -> MagicMock:
            interaction = fake_interaction()
            await client.tree.get_command(name).callback(interaction, *args)
            return interaction

        def reply(interaction: MagicMock) -> str:
            return interaction.response.send_message.await_args.args[0]

        def races() -> list[tuple[str, int]]:
            return [(entry.track_abbr, entry.placement) for entry in db.list_entries(mogi_id)]

        first = await run("race", "FO", 3)
        assert reply(first).startswith("Race 1\n")
        first.followup.send.assert_not_awaited()
        await run("race", "BC", 4)
        assert races() == [("FO", 3), ("BC", 4)]

        await run("edit_race", 1, 2, "PS")
        assert races() == [("PS", 2), ("BC", 4)]

        assert reply(await run("delete_race", 1)).startswith("Deleted race 1.")
        assert races() == [("BC", 4)]

        for _ in range(MAX_MOGI_RACES - 2):
            await run("race", "FO", 5)
        last = await run("race", "FO", 1)
        assert reply(last).startswith("Race 12\n")
        last.followup.send.assert_awaited_once()
        saved = last.followup.send.await_args.args[0]
        assert "saved successfully" in saved
        assert f"/edit_race mogi_id:{mogi_id}" in saved

    asyncio.run(check())

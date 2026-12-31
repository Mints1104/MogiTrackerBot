from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from discord import app_commands

from bot import DM_GUILD_ID, SEEN_LEADERBOARD, TYPED_ERROR_NOTICE, MogiTrackerBot
from mogi_tracker.database import MAX_MOGI_RACES, ActiveMogi, Database


@pytest.fixture()
def bot(tmp_path: Path) -> MogiTrackerBot:
    db = Database(str(tmp_path / "entry.db"))
    db.initialize()
    return MogiTrackerBot(db, None)


def start_mogi(bot: MogiTrackerBot, gamemode: int = 12) -> ActiveMogi:
    bot.db.create_mogi_or_get_active(DM_GUILD_ID, 42, gamemode)
    active = bot.db.get_active_mogi(DM_GUILD_ID, 42)
    assert active is not None
    return active


def test_record_race_entry_accepts_routes(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)

    replies = bot.record_race_entry(active, "WS to rKTB", 3)

    assert len(replies) == 1
    assert replies[0].startswith("Race 1\nWhistlestop Summit → Koopa Troopa Beach\nPlacement : 3")
    assert "1: 3rd (WS→rKTB)" in replies[0]


def test_record_race_entry_shows_points_and_running_total(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot, gamemode=12)
    bot.record_race_entry(active, "FO", 1)

    [reply] = bot.record_race_entry(active, "BC", 5)

    assert reply.startswith("Race 2\nBowser's Castle\nPlacement : 5\nPoints : +8 (Total: 23)\n")
    assert reply.endswith("Races\n1: 1st (FO)\n2: 5th (BC)")


def test_record_race_entry_uses_24p_points_table(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot, gamemode=24)

    [reply] = bot.record_race_entry(active, "FO", 5)

    assert "Points : +9 (Total: 9)" in reply


def test_record_race_entry_rejects_out_of_range_placement(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot, gamemode=12)

    assert bot.record_race_entry(active, "FO", 13) == [
        "Invalid placement 13. For this mogi, use a value from 1 to 12."
    ]
    assert bot.db.list_entries(active.mogi_id) == []


def test_record_race_entry_reports_invalid_route(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)

    [reply] = bot.record_race_entry(active, "FO -> RR", 1)

    assert reply.startswith("FO → RR isn't a route in Mario Kart World.")


def test_record_race_entry_saves_mogi_after_final_race(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)
    for _ in range(MAX_MOGI_RACES - 1):
        bot.record_race_entry(active, "FO", 5)

    replies = bot.record_race_entry(active, "FO", 1)

    assert len(replies) == 2
    # The recap card lists the races, so this reply doesn't.
    assert replies[0] == "Race 12\nFaraway Oasis\nPlacement : 1\nPoints : +15 (Total: 103)"
    # 11 x 5th (8 points each) + 1st (15 points)
    assert replies[1].splitlines() == [
        f"**Mogi #{active.mogi_id} has been saved successfully. Total: 103 pts**",
        "",
        "**View your mogi history:** `/mogi_stats gamemode:12`",
        f"**Fix a race in this mogi:** `/edit_race mogi_id:{active.mogi_id}`",
    ]
    assert bot.db.get_active_mogi(DM_GUILD_ID, 42) is None


def test_record_race_entry_refuses_full_and_closed_mogis(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)
    # Added straight to the database, so the mogi stays open after race 12.
    for _ in range(MAX_MOGI_RACES):
        bot.db.add_race_entry(active.mogi_id, "FO", 5)
    assert bot.record_race_entry(active, "FO", 1) == [
        "This mogi already has 12 races recorded. No additional races can be added."
    ]
    assert len(bot.db.list_entries(active.mogi_id)) == MAX_MOGI_RACES

    bot.db.stop_mogi(active.mogi_id)
    closed = start_mogi(bot)
    bot.db.stop_mogi(closed.mogi_id)
    assert bot.record_race_entry(closed, "FO", 1) == [
        "This mogi is already closed. Start a new one with `/mogi_start`."
    ]
    assert bot.db.list_entries(closed.mogi_id) == []


def test_remove_race_entry_renumbers_and_reports(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)
    bot.record_race_entry(active, "FO", 2)
    bot.record_race_entry(active, "BC", 4)

    reply = bot.remove_race_entry(active, 1)

    assert reply == f"Deleted race 1.\nUpdated race order:\nMogi #{active.mogi_id}\nRaces\n1: 4th (BC)"
    assert bot.remove_race_entry(active, 9) == "Race 9 was not found in your active mogi."


def test_commands_are_allowed_in_dms_and_user_installs(bot: MogiTrackerBot) -> None:
    bot.register_commands()

    names = {command.name for command in bot.tree.get_commands()}
    assert {"race", "delete_race", "mogi_start", "mogi_history", "overlay"} <= names
    assert bot.tree.allowed_contexts.dm_channel
    assert bot.tree.allowed_contexts.private_channel
    assert bot.tree.allowed_installs.user
    assert bot.tree.allowed_installs.guild


def test_guild_sync_mode_leaves_contexts_unset(tmp_path: Path) -> None:
    db = Database(str(tmp_path / "guild.db"))
    guild_bot = MogiTrackerBot(db, guild_id=123)

    assert not guild_bot.tree.allowed_contexts.dm_channel
    assert not guild_bot.tree.allowed_installs.user


def test_record_race_entry_ignores_unknown_text_only_when_asked(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)

    assert bot.record_race_entry(active, "gg", 2, ignore_unknown=True) == []
    # Unknown text is ignored even when the number isn't a valid placement.
    assert bot.record_race_entry(active, "lol", 30, ignore_unknown=True) == []
    assert bot.record_race_entry(active, "went home -> later", 3, ignore_unknown=True) == []
    assert bot.db.list_entries(active.mogi_id) == []

    [reply] = bot.record_race_entry(active, "gg", 2)
    assert reply.startswith("Unknown track 'gg'")


def test_record_race_entry_suggests_close_tracks(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)

    # Typed: one strong match, with the message to send instead.
    assert bot.record_race_entry(active, "sgb ", 12, ignore_unknown=True) == [
        "Unknown track 'sgb'. Did you mean **rSGB** (Shy Guy Bazaar)? Send `rSGB 12`."
    ]
    # Slash commands: up to three looser matches.
    assert bot.record_race_entry(active, "wario stadum", 5) == [
        "Unknown track 'wario stadum'. Did you mean **rWS** (Wario Stadium), "
        "**rWS2** (Wario Stadium 2) or **rWSh** (Wario Shipyard)?"
    ]
    # A route with both sides unknown can't be resent with the one fix, so no "Send" hint.
    assert bot.record_race_entry(active, "sgb -> nowhere", 3, ignore_unknown=True) == [
        "Unknown track 'sgb'. Did you mean **rSGB** (Shy Guy Bazaar)?"
    ]
    assert bot.db.list_entries(active.mogi_id) == []


def test_on_message_suggests_a_track_for_a_near_miss(bot: MogiTrackerBot) -> None:
    start_mogi(bot)

    msg = chat_message("sgb 12")
    asyncio.run(bot.on_message(msg))
    msg.reply.assert_awaited_once()
    assert "Did you mean **rSGB** (Shy Guy Bazaar)?" in msg.reply.await_args.args[0]

    chat = chat_message("gg 2")
    asyncio.run(bot.on_message(chat))
    chat.reply.assert_not_awaited()


def test_record_race_entry_reports_route_typos_while_ignoring_unknown(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)

    [reply] = bot.record_race_entry(active, "WS -> rKTBB", 3, ignore_unknown=True)
    assert reply == "Unknown track 'rKTBB'. Did you mean **rKTB** (Koopa Troopa Beach)?"

    [reply] = bot.record_race_entry(active, "WSS -> rKTB", 3, ignore_unknown=True)
    assert reply.startswith("Unknown track 'WSS'")


def test_on_message_stays_quiet_for_chat_and_replies_to_entries(bot: MogiTrackerBot) -> None:
    start_mogi(bot)

    def message(content: str) -> MagicMock:
        msg = MagicMock()
        msg.author.bot = False
        msg.author.id = 42
        msg.guild = None
        msg.content = content
        msg.reply = AsyncMock()
        msg.channel.send = AsyncMock()
        return msg

    chat = message("i got 5")
    asyncio.run(bot.on_message(chat))
    chat.reply.assert_not_awaited()

    entry = message("FO 3")
    asyncio.run(bot.on_message(entry))
    entry.reply.assert_awaited_once()
    assert "Faraway Oasis" in entry.reply.await_args.args[0]


def chat_message(content: str, author_id: int = 42) -> MagicMock:
    msg = MagicMock()
    msg.author.bot = False
    msg.author.id = author_id
    msg.guild = None
    msg.content = content
    msg.reply = AsyncMock()
    msg.channel.send = AsyncMock()
    return msg


def test_typed_entries_accept_the_apostrophes_phones_type(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)

    assert typed_reply(bot, "Toad’s Factory 3").startswith("Race 1\nToad's Factory\nPlacement : 3")
    assert typed_reply(bot, "bowser’s castle 5").startswith("Race 2\nBowser's Castle\nPlacement : 5")
    assert "Did you mean **rTF** (Toad's Factory)?" in typed_reply(bot, "Toad’s Factry 3")
    assert typed_reply(bot, "edit 1 Bowser’s Castle 4") is not None
    assert [(entry.track_abbr, entry.placement) for entry in bot.db.list_entries(active.mogi_id)] == [("BC", 4), ("BC", 5)]

    for chat in ("I’ve got 5", "that’s 3", "don’t know 2", "it’s 12", "we’re 1", "let’s play 24", "who’s in 4"):
        assert typed_reply(bot, chat) is None, chat
    assert len(bot.db.list_entries(active.mogi_id)) == 2


def test_typed_entries_accept_the_full_stop_in_mario_bros(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)

    assert typed_reply(bot, "Mario Bros. Circuit 3").startswith("Race 1\nMario Bros Circuit\nPlacement : 3")
    assert typed_reply(bot, "mario bros. circuit 2 5").startswith("Race 2\nMario Bros Circuit 2\nPlacement : 5")
    assert "Did you mean **MBC** (Mario Bros Circuit)?" in typed_reply(bot, "Mario Bros. Circut 4")
    assert typed_reply(bot, "Mario Bros. Circuit to WS 6").startswith("Race 3\n")
    assert typed_reply(bot, "edit 1 Mario Bros. Circuit 7") is not None
    entries = [(entry.track_abbr, entry.placement) for entry in bot.db.list_entries(active.mogi_id)]
    assert entries == [("MBC", 7), ("MBC2", 5), ("MBC→WS", 6)]

    # The last two would be saved if a full stop was allowed anywhere.
    for chat in ("nice one bros. 5", "ok. 3", "gg. see you at 9", "BC. 4", "D.K. Pass 2"):
        assert typed_reply(bot, chat) is None, chat
    assert len(bot.db.list_entries(active.mogi_id)) == 3


def test_edit_race_entry_changes_placement_and_optionally_course(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)
    bot.record_race_entry(active, "FO", 2)
    bot.record_race_entry(active, "BC", 4)

    edited, reply = bot.edit_race_entry(active.mogi_id, active.gamemode, 2, 7)
    assert edited
    assert reply.startswith(f"Updated mogi #{active.mogi_id} race 2.\nBowser's Castle\nPlacement : 7")

    edited, _ = bot.edit_race_entry(active.mogi_id, active.gamemode, 1, 3, "WS to rKTB")
    assert edited
    assert [(item.track_abbr, item.placement) for item in bot.db.list_entries(active.mogi_id)] == [
        ("WS→rKTB", 3),
        ("BC", 7),
    ]


def test_edit_race_entry_reports_what_was_wrong(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot, gamemode=12)
    bot.record_race_entry(active, "FO", 2)

    assert bot.edit_race_entry(active.mogi_id, 12, 1, 13) == (
        False,
        f"Placement must be between 1 and 12 for mogi #{active.mogi_id}.",
    )
    edited, reply = bot.edit_race_entry(active.mogi_id, 12, 1, 3, "gg")
    assert not edited and reply.startswith("Unknown track 'gg'")
    assert bot.edit_race_entry(active.mogi_id, 12, 5, 3) == (
        False,
        f"Race 5 was not found in mogi #{active.mogi_id}.",
    )
    assert [item.placement for item in bot.db.list_entries(active.mogi_id)] == [2]


def test_on_message_handles_typed_edits_and_deletes(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)
    bot.record_race_entry(active, "FO", 2)
    bot.record_race_entry(active, "BC", 4)

    for content in ("edit 1 6", "EDIT race 2 FO 1"):
        msg = chat_message(content)
        asyncio.run(bot.on_message(msg))
        msg.reply.assert_awaited_once()
        assert msg.reply.await_args.args[0].startswith(f"Updated mogi #{active.mogi_id}")

    # Edits never add a race (ENTRY_PATTERN alone would read "edit 1 6" as a course named "edit 1").
    assert [(item.track_abbr, item.placement) for item in bot.db.list_entries(active.mogi_id)] == [
        ("FO", 6),
        ("FO", 1),
    ]

    deleted = chat_message("delete race 1")
    asyncio.run(bot.on_message(deleted))
    assert deleted.reply.await_args.args[0].startswith("Deleted race 1.")
    assert [item.placement for item in bot.db.list_entries(active.mogi_id)] == [1]

    missing = chat_message("edit 9 3")
    asyncio.run(bot.on_message(missing))
    assert missing.reply.await_args.args[0] == f"Race 9 was not found in mogi #{active.mogi_id}."


def test_typing_the_last_race_sends_the_saved_message(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)
    for _ in range(MAX_MOGI_RACES - 1):
        bot.record_race_entry(active, "FO", 5)

    last = chat_message("FO 1")
    asyncio.run(bot.on_message(last))

    assert last.reply.await_args.args[0].startswith("Race 12")
    last.channel.send.assert_awaited_once()
    saved = last.channel.send.await_args.args[0]
    assert "saved successfully" in saved
    assert f"/edit_race mogi_id:{active.mogi_id}" in saved


def broken(*args, **kwargs):
    raise sqlite3.OperationalError("database is locked")


def forbidden() -> discord.Forbidden:
    return discord.Forbidden(MagicMock(status=403, reason="Forbidden"), "Missing Permissions")


def saved_errors(bot: MogiTrackerBot) -> list[str]:
    return [error["source"] for error in bot.db.get_all_errors()]


@pytest.mark.parametrize(
    ("typed", "fails"),
    [("FO 3", "add_race_entry"), ("edit 1 4", "update_race_entry"), ("delete race 1", "delete_race_entry")],
)
def test_a_typed_entry_that_cannot_be_saved_says_so(bot: MogiTrackerBot, monkeypatch, typed: str, fails: str) -> None:
    active = start_mogi(bot)
    bot.record_race_entry(active, "BC", 5)
    monkeypatch.setattr(bot.db, fails, broken)

    assert typed_reply(bot, typed) == TYPED_ERROR_NOTICE

    assert [entry.placement for entry in bot.db.list_entries(active.mogi_id)] == [5]
    assert saved_errors(bot) == ["typed entry"] and command_uses(bot) == []


def test_the_notice_is_sent_even_if_the_error_cannot_be_saved(bot: MogiTrackerBot, monkeypatch) -> None:
    start_mogi(bot)
    monkeypatch.setattr(bot.db, "add_race_entry", broken)
    monkeypatch.setattr(bot.db, "record_error", broken)
    assert typed_reply(bot, "FO 3") == TYPED_ERROR_NOTICE


def test_errors_after_saving_never_ask_for_the_race_again(bot: MogiTrackerBot, monkeypatch) -> None:
    active = start_mogi(bot)
    with monkeypatch.context() as patch:
        patch.setattr(bot.db, "list_entries", broken)
        assert typed_reply(bot, "FO 3") == "Race 1 was saved, but something went wrong after that. Don't add it again."
        assert typed_reply(bot, "delete race 1") == "Deleted race 1. The races after it have moved up a number."
    assert bot.db.list_entries(active.mogi_id) == []

    for _ in range(MAX_MOGI_RACES - 1):
        bot.record_race_entry(active, "FO", 5)
    with monkeypatch.context() as patch:
        patch.setattr(bot.db, "stop_mogi", broken)
        reply = typed_reply(bot, "FO 1")
    assert reply == "Race 12 was saved, but the mogi couldn't be finished. Use `/mogi_stop` to save it."
    assert bot.db.stop_mogi(active.mogi_id).status == "COMPLETED"


@pytest.mark.parametrize("channel_works", [True, False])
def test_a_failed_reply_is_sent_another_way(bot: MogiTrackerBot, channel_works: bool) -> None:
    active = start_mogi(bot)
    for _ in range(MAX_MOGI_RACES - 1):
        bot.record_race_entry(active, "FO", 5)
    last = chat_message("FO 1")
    last.author.send = AsyncMock()
    last.reply.side_effect = forbidden()
    if not channel_works:
        last.channel.send.side_effect = forbidden()

    asyncio.run(bot.on_message(last))

    # The "mogi saved" message goes the same way.
    used = last.channel.send if channel_works else last.author.send
    answer, saved = [call.args[0] for call in used.await_args_list]
    assert answer.startswith("<@42> Race 12\nFaraway Oasis") and "saved successfully" in saved
    assert last.author.send.await_count == (0 if channel_works else 2)
    assert command_uses(bot) == [("typed:race", "42", 1)] and saved_errors(bot) == []


def test_a_race_nobody_can_be_told_about_is_on_the_admin_page(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)
    msg = chat_message("FO 3")
    msg.author.send = AsyncMock(side_effect=forbidden())
    msg.reply.side_effect = msg.channel.send.side_effect = forbidden()

    asyncio.run(bot.on_message(msg))

    assert len(bot.db.list_entries(active.mogi_id)) == 1
    assert saved_errors(bot) == ["typed entry: reply"] and command_uses(bot) == [("typed:race", "42", 1)]


def typed_reply(bot: MogiTrackerBot, content: str) -> str | None:
    msg = chat_message(content)
    asyncio.run(bot.on_message(msg))
    return msg.reply.await_args.args[0] if msg.reply.await_args else None


def test_fixes_typed_after_the_mogi_ended_say_how_to_make_them(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)
    for _ in range(MAX_MOGI_RACES):
        bot.record_race_entry(active, "FO", 1)
    ended = f"Mogi #{active.mogi_id} has already ended"

    assert typed_reply(bot, "edit 12 3") == (
        f"{ended}. To change race 12, use `/edit_race race_number:12 placement:3 mogi_id:{active.mogi_id}`."
    )
    assert f"placement:3 track:BC mogi_id:{active.mogi_id}`" in typed_reply(bot, "edit race 12 bc 3")
    deleting = typed_reply(bot, "delete race 12")
    assert deleting.startswith(f"{ended}, so its races can't be deleted.")
    assert f"`/edit_race race_number:12 mogi_id:{active.mogi_id}`" in deleting
    assert [entry.placement for entry in bot.db.list_entries(active.mogi_id)] == [1] * MAX_MOGI_RACES

    # Chat, races that aren't in it, and new races.
    for text in ("edit 2 videos by 5", "edit 12 13", "edit 13 3", "delete race 13", "FO 3", "gg 2"):
        assert typed_reply(bot, text) is None, text

    with bot.db.connect() as conn:
        conn.execute("UPDATE mogis SET stopped_at = '2026-01-01T00:00:00+00:00'")
    assert typed_reply(bot, "edit 12 3") is None


def test_fixes_typed_after_mogi_stop_get_a_reply_too(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)
    bot.record_race_entry(active, "FO", 1)
    bot.db.stop_mogi(active.mogi_id)

    assert "To change race 1, use" in typed_reply(bot, "edit 1 3")
    assert typed_reply(bot, "edit 2 3") is None


def test_slash_commands_let_discord_validate_inputs(bot: MogiTrackerBot) -> None:
    bot.register_commands()

    def option(command: str, name: str):
        found = bot.tree.get_command(command)
        assert found is not None, command
        return next(param for param in found.parameters if param.name == name)

    for command in ("mogi_start", "track_stats", "mogi_stats", "track_history", "mogi_history", "profile"):
        assert [choice.value for choice in option(command, "gamemode").choices] == [12, 24]

    for command in ("race", "edit_race"):
        placement = option(command, "placement")
        assert (placement.min_value, placement.max_value) == (1, 24)
    for command in ("delete_race", "edit_race"):
        race_number = option(command, "race_number")
        assert (race_number.min_value, race_number.max_value) == (1, MAX_MOGI_RACES)


def test_refresh_status_only_resends_a_changed_status(bot: MogiTrackerBot, monkeypatch) -> None:
    change_presence = AsyncMock()
    monkeypatch.setattr(bot, "change_presence", change_presence)

    asyncio.run(bot.refresh_status())
    asyncio.run(bot.refresh_status())
    change_presence.assert_awaited_once()
    assert change_presence.await_args.kwargs["activity"].name == "Tracked 0 mogis · 0 servers · 0 users"

    active = start_mogi(bot)
    for _ in range(MAX_MOGI_RACES):
        bot.record_race_entry(active, "FO", 1)
    asyncio.run(bot.refresh_status())

    assert change_presence.await_count == 2
    assert change_presence.await_args.kwargs["activity"].name == "Tracked 1 mogi · 0 servers · 1 user"
    # Kept on the client so a new gateway session starts with it.
    assert bot.activity.name == "Tracked 1 mogi · 0 servers · 1 user"


def command_uses(bot: MogiTrackerBot) -> list[tuple[str, str, int]]:
    with bot.db.connect() as conn:
        return [tuple(row) for row in conn.execute("SELECT command, user_id, ok FROM command_usage ORDER BY id")]


def test_typed_entries_are_counted_but_chat_is_not(bot: MogiTrackerBot) -> None:
    start_mogi(bot)
    for content in ("i got 5", "FO 3", "edit 1 4", "delete race 1", "gg 2"):
        asyncio.run(bot.on_message(chat_message(content)))

    assert command_uses(bot) == [
        ("typed:race", "42", 1),
        ("typed:edit race", "42", 1),
        ("typed:delete race", "42", 1),
    ]


def test_slash_commands_are_counted_with_failures(bot: MogiTrackerBot) -> None:
    bot.register_commands()
    interaction = MagicMock()
    interaction.user.id = 42
    interaction.response.is_done.return_value = False
    interaction.response.send_message = AsyncMock()

    asyncio.run(bot.on_app_command_completion(interaction, bot.tree.get_command("profile")))
    interaction.command = bot.tree.get_command("race")
    asyncio.run(bot.on_app_command_error(interaction, app_commands.AppCommandError("boom")))

    assert command_uses(bot) == [("profile", "42", 1), ("race", "42", 0)]


def test_a_failed_usage_write_never_breaks_the_command(bot: MogiTrackerBot, monkeypatch) -> None:
    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(bot.db, "record_command_use", broken)
    start_mogi(bot)
    msg = chat_message("FO 3")
    asyncio.run(bot.on_message(msg))
    msg.reply.assert_awaited_once()


def test_replies_never_ping_from_typed_text_and_stay_within_discords_limit(bot: MogiTrackerBot) -> None:
    mentions = bot.allowed_mentions
    assert mentions is not None
    assert (mentions.everyone, mentions.users, mentions.roles) == (False, False, False)

    _, reply = bot.edit_race_entry(1, 12, 1, 3, "x" * 6000)
    assert reply.startswith("Unknown track") and len(reply) < 2000
    # Both sides of a route are reported the same way.
    _, reply = bot.edit_race_entry(1, 12, 1, 3, "WS -> " + "x" * 6000)
    assert reply.startswith("Unknown track") and len(reply) < 2000


def finished_mogi(bot: MogiTrackerBot) -> int:
    active = start_mogi(bot)
    for _ in range(MAX_MOGI_RACES):
        bot.record_race_entry(active, "FO", 5)
    return active.mogi_id


def racer() -> MagicMock:
    user = MagicMock(id=42, display_name="Racer")
    user.name = "racer"
    return user


def test_saved_message_has_the_recap_card(bot: MogiTrackerBot) -> None:
    mogi_id = finished_mogi(bot)
    bot.db.mark_notice_seen(42, SEEN_LEADERBOARD)
    send = AsyncMock()

    asyncio.run(bot.send_mogi_saved(send, "Saved", racer(), ActiveMogi(mogi_id, 12), 0))

    send.assert_awaited_once()
    assert send.await_args.args == ("Saved",)
    assert send.await_args.kwargs["file"].filename == f"mogi_{mogi_id}.png"


def test_saved_message_lists_races_when_the_card_cannot_be_sent(bot: MogiTrackerBot) -> None:
    mogi_id = finished_mogi(bot)
    bot.db.mark_notice_seen(42, SEEN_LEADERBOARD)
    forbidden = discord.Forbidden(MagicMock(status=403, reason="Forbidden"), "Missing Permissions")
    send = AsyncMock(side_effect=[forbidden, None])

    asyncio.run(bot.send_mogi_saved(send, "Saved", racer(), ActiveMogi(mogi_id, 12), 0))

    text = send.await_args.args[0]
    assert text.startswith("Saved\n\nRaces\n1: 5th (FO)") and text.endswith("12: 5th (FO)")
    assert "file" not in send.await_args.kwargs

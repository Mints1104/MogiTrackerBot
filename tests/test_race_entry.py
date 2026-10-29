from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot import DM_GUILD_ID, MogiTrackerBot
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

    replies = bot.record_race_entry(active, "WS to KTB", 3)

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
    assert replies[1].startswith(f"Mogi #{active.mogi_id} has been saved successfully.")
    assert bot.db.get_active_mogi(DM_GUILD_ID, 42) is None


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


def test_record_race_entry_reports_route_typos_while_ignoring_unknown(bot: MogiTrackerBot) -> None:
    active = start_mogi(bot)

    [reply] = bot.record_race_entry(active, "WS -> KTBB", 3, ignore_unknown=True)
    assert reply.startswith("Unknown track 'KTBB'")

    [reply] = bot.record_race_entry(active, "WSS -> KTB", 3, ignore_unknown=True)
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

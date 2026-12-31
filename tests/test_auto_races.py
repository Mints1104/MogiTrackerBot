"""What the bot does with the races from auto mode. tests/test_auto_page.py has the page's requests."""
from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import discord
import pytest

import bot as bot_module
from bot import MogiTrackerBot
from mogi_tracker.auto_races import parse_auto_race
from mogi_tracker.database import MAX_MOGI_RACES, ActiveMogi, Database
from tests.test_dashboard import USER

SERVER, CHANNEL = 500, 600
GOOD = {"id": "a" * 32, "gamemode": 12, "track": "Faraway Oasis", "placement": 3, "started_ago": 150.5, "finished_ago": 0}


class Setup:
    """The bot, with a fake Discord channel."""

    def __init__(self, folder: Path) -> None:
        self.db = Database(str(folder / "auto.db"))
        self.db.initialize()
        self.bot = MogiTrackerBot(self.db, None)
        self.channel = SimpleNamespace(send=AsyncMock())
        self.bot.get_partial_messageable = MagicMock(return_value=self.channel)
        self.bot.wait_until_ready = AsyncMock()
        self.allowed = discord.Permissions(view_channel=True, send_messages=True)
        self.guild = MagicMock()
        self.guild.get_channel_or_thread = {CHANNEL: SimpleNamespace(permissions_for=lambda member: self.allowed)}.get
        self.guild.fetch_member = AsyncMock()
        self.bot.get_guild = {SERVER: self.guild}.get
        self.bot.fetch_user = AsyncMock(return_value=SimpleNamespace(id=USER, display_name="Me", name="me"))

    def start_mogi(self, gamemode: int = 12) -> int:
        mogi_id, _ = self.db.create_mogi_or_get_active(SERVER, USER, gamemode, CHANNEL)
        with sqlite3.connect(self.db.db_path) as conn:  # so races that took minutes fit inside it
            conn.execute("UPDATE mogis SET created_at = '2026-01-01T00:00:00+00:00' WHERE id = ?", (mogi_id,))
        return mogi_id

    def send(self, track: str, place: int, **race: Any) -> str:
        """Sends a race that has just finished, and returns what the page then says."""
        parsed = parse_auto_race({**GOOD, "id": uuid4().hex, "track": track, "placement": place, **race})
        return asyncio.run(self.bot.add_auto_race(USER, parsed))["message"]

    def races(self, mogi_id: int) -> list[tuple[str, int]]:
        return [(entry.track_abbr, entry.placement) for entry in self.db.list_entries(mogi_id)]

    def posts(self) -> list[str]:
        return [call.args[0] for call in self.channel.send.await_args_list]


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Setup:
    monkeypatch.setattr(bot_module, "render_recap_card", lambda recap, names: b"png")
    return Setup(tmp_path)


def test_a_race_is_saved_and_posted_where_the_mogi_started(setup: Setup) -> None:
    mogi_id = setup.start_mogi()

    assert setup.send("Faraway Oasis", 3) == "Added to your mogi as race 1."

    assert setup.races(mogi_id) == [("FO", 3)]
    setup.bot.get_partial_messageable.assert_called_once_with(CHANNEL)
    [post] = setup.posts()
    assert post.startswith(f"**Auto mode** · <@{USER}>\nRace 1\nFaraway Oasis\nPlacement : 3")


def test_a_whole_mogi_is_saved_with_its_recap_card(setup: Setup) -> None:
    mogi_id = setup.start_mogi()
    for _ in range(MAX_MOGI_RACES):
        setup.send("Faraway Oasis", 1, started_ago=0)

    assert setup.db.get_mogi_for_user(0, USER, mogi_id).status == "COMPLETED"
    assert len(setup.posts()) == MAX_MOGI_RACES + 1
    assert "has been saved successfully. Total: 180 pts" in setup.posts()[-1]
    assert isinstance(setup.channel.send.await_args.kwargs["file"], discord.File)


@pytest.mark.parametrize("races_before", [0, MAX_MOGI_RACES - 1])
def test_a_lost_answer_never_adds_a_race_twice(setup: Setup, races_before: int) -> None:
    mogi_id = setup.start_mogi()
    for _ in range(races_before):
        setup.db.add_race_entry(mogi_id, "BC", 5)

    # The page sends it again if it doesn't get an answer.
    for _ in range(3):
        assert setup.send("Faraway Oasis", 3, id="b" * 32) == f"Added to your mogi as race {races_before + 1}."

    assert setup.races(mogi_id) == [("BC", 5)] * races_before + [("FO", 3)]


@pytest.mark.parametrize("races_before", [0, MAX_MOGI_RACES - 1])
def test_two_open_pages_add_a_race_once(setup: Setup, races_before: int) -> None:
    mogi_id = setup.start_mogi()
    for _ in range(races_before):
        setup.db.add_race_entry(mogi_id, "BC", 5)

    # Each page has its own ID for the race, and one can be a bit behind or read the place differently.
    for race in ({}, {}, {"started_ago": 160, "finished_ago": 10}):
        assert setup.send("Faraway Oasis", 3, **race) == f"Added to your mogi as race {races_before + 1}."
    setup.send("Faraway Oasis", 4)

    assert setup.races(mogi_id) == [("BC", 5)] * races_before + [("FO", 3)]
    assert sum("Race" in post for post in setup.posts()) == 1


def test_the_same_track_twice_in_a_row_is_two_races(setup: Setup) -> None:
    mogi_id = setup.start_mogi()
    # Both sent at once, after the connection came back.
    setup.send("Faraway Oasis", 3, started_ago=400, finished_ago=250)
    setup.send("Faraway Oasis", 5, started_ago=200, finished_ago=50)
    assert setup.races(mogi_id) == [("FO", 3), ("FO", 5)]


@pytest.mark.parametrize(
    ("typed", "answer"),
    [(3, "You already typed this as race 1."), (4, "You already typed this as race 1, in 4th, so that was kept.")],
)
def test_a_race_typed_first_is_kept(setup: Setup, typed: int, answer: str) -> None:
    mogi_id = setup.start_mogi()
    setup.bot.record_race_entry(ActiveMogi(mogi_id, 12), "FO", typed)

    assert setup.send("Faraway Oasis", 3) == answer
    assert setup.races(mogi_id) == [("FO", typed)] and setup.posts() == []


def test_typing_a_race_after_auto_mode_replaces_it(setup: Setup) -> None:
    mogi_id = setup.start_mogi()
    active = ActiveMogi(mogi_id, 12)
    setup.send("Faraway Oasis", 3)

    assert setup.bot.record_race_entry(active, "FO", 3) == ["Auto mode already added this as race 1, so nothing changed."]
    [reply] = setup.bot.record_race_entry(active, "FO", 4)
    assert reply.startswith("Changed the race auto mode added, from 3rd.\n\nRace 1\nFaraway Oasis\nPlacement : 4")
    assert setup.races(mogi_id) == [("FO", 4)]

    # Another track is another race, and so is the same track much later.
    setup.bot.record_race_entry(active, "BC", 1)
    setup.send("Faraway Oasis", 2, started_ago=0)
    with sqlite3.connect(setup.db.db_path) as conn:
        conn.execute("UPDATE race_entries SET created_at = '2026-01-01T01:00:00+00:00'")
    setup.bot.record_race_entry(active, "FO", 5)
    assert setup.races(mogi_id) == [("FO", 4), ("BC", 1), ("FO", 2), ("FO", 5)]


def test_races_without_a_matching_mogi_are_not_added(setup: Setup) -> None:
    assert setup.send("Faraway Oasis", 3).startswith("Not added: you have no mogi running.")

    setup.db.stop_mogi(setup.start_mogi(24))
    big = setup.start_mogi(24)
    assert "your current mogi is 24p, and this race was 12p" in setup.send("Faraway Oasis", 3)
    assert setup.races(big) == []
    setup.db.stop_mogi(big)

    # Left over from the last mogi, sent once the connection is back.
    fresh, _ = setup.db.create_mogi_or_get_active(SERVER, USER, 12, CHANNEL)
    assert "finished before you started" in setup.send("Faraway Oasis", 3, started_ago=400, finished_ago=250)
    assert setup.races(fresh) == [] and setup.posts() == []


def test_a_13th_race_is_not_added(setup: Setup) -> None:
    mogi_id = setup.start_mogi()
    # The bot stopped after saving race 12, before it could end the mogi.
    for _ in range(MAX_MOGI_RACES - 1):
        setup.db.add_race_entry(mogi_id, "BC", 5)
    assert setup.db.add_auto_race(USER, 12, "b" * 32, "FO", 3, 400, 250).status == "saved"
    races = setup.races(mogi_id)

    assert setup.send("Faraway Oasis", 3, id="b" * 32) == "Added to your mogi as race 12."  # race 12, sent again
    answer = setup.send("Rainbow Road", 1)

    assert answer == "Not added: your current mogi already has 12 races. Run /mogi_stop in Discord to save it."
    assert setup.races(mogi_id) == races and setup.posts() == []
    assert setup.db.stop_mogi(mogi_id).status == "COMPLETED"


@pytest.mark.parametrize("error", [discord.Forbidden, RuntimeError])
def test_a_race_is_saved_even_if_it_cannot_be_posted(setup: Setup, error: type[Exception]) -> None:
    mogi_id = setup.start_mogi()
    raised = RuntimeError("boom")
    if error is discord.Forbidden:
        raised = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "no access")
    setup.channel.send.side_effect = raised

    assert "It couldn't post in the channel" in setup.send("Faraway Oasis", 3)
    assert setup.races(mogi_id) == [("FO", 3)]
    with sqlite3.connect(setup.db.db_path) as conn:
        saved = [row[0] for row in conn.execute("SELECT source FROM error_log")]
    assert saved == ([] if error is discord.Forbidden else ["auto mode: post"])


@pytest.mark.parametrize("why", ["left", "hidden", "timed out", "bot not there"])
def test_nothing_is_posted_where_the_user_cannot_write_any_more(setup: Setup, why: str) -> None:
    mogi_id = setup.start_mogi()
    if why == "left":
        setup.guild.fetch_member.side_effect = discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Unknown Member")
    elif why == "hidden":
        setup.allowed = discord.Permissions(send_messages=True)
    elif why == "timed out":
        setup.allowed = discord.Permissions(view_channel=True)
    else:
        setup.bot.get_guild = {}.get

    assert "It couldn't post in the channel" in setup.send("Faraway Oasis", 3)
    assert setup.races(mogi_id) == [("FO", 3)] and setup.posts() == []


def test_threads_need_their_own_permission_and_dms_need_none(setup: Setup) -> None:
    thread = MagicMock(spec=discord.Thread)
    thread.permissions_for = lambda member: setup.allowed
    setup.guild.get_channel_or_thread = {}.get  # an archived thread isn't in the bot's memory
    setup.bot.fetch_channel = AsyncMock(return_value=thread)
    setup.start_mogi()
    setup.send("Faraway Oasis", 3)
    assert setup.posts() == []
    setup.allowed = discord.Permissions(view_channel=True, send_messages_in_threads=True)
    setup.send("Boo Cinema", 3)
    assert len(setup.posts()) == 1

    setup.db.stop_mogi(setup.db.get_active_mogi(0, USER).mogi_id)
    setup.db.create_mogi_or_get_active(0, USER, 12, CHANNEL)
    setup.guild.fetch_member.reset_mock()
    setup.send("Crown City", 3)
    assert len(setup.posts()) == 2
    setup.guild.fetch_member.assert_not_awaited()


def test_posts_stop_at_the_hourly_limit_but_races_are_saved(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bot_module, "MAX_AUTO_POSTS_PER_HOUR", 2)
    mogi_id = setup.start_mogi()
    # Deleting races doesn't make room for more posts.
    for _ in range(3):
        setup.send("Faraway Oasis", 3, started_ago=0)
        setup.db.delete_race_entry(mogi_id, 1)
    assert len(setup.posts()) == 2
    assert "It couldn't post in the channel" in setup.send("Boo Cinema", 1, started_ago=0)
    assert setup.races(mogi_id) == [("BCi", 1)]

    with sqlite3.connect(setup.db.db_path) as conn:
        conn.execute("UPDATE command_usage SET used_at = '2026-01-01T00:00:00+00:00'")
    setup.send("Crown City", 1, started_ago=0)
    assert len(setup.posts()) == 3


def test_typing_race_12_after_auto_mode_says_how_to_change_it(setup: Setup) -> None:
    mogi_id = setup.start_mogi()
    for _ in range(MAX_MOGI_RACES):
        setup.send("Faraway Oasis", 1, started_ago=0)

    def typed(content: str) -> str | None:
        message = MagicMock(guild=None, content=content, reply=AsyncMock())
        message.author.bot, message.author.id = False, USER
        asyncio.run(setup.bot.on_message(message))
        return message.reply.await_args.args[0] if message.reply.await_args else None

    assert f"`/edit_race race_number:12 placement:3 mogi_id:{mogi_id}`" in typed("FO 3")
    assert typed("FO 1") == "Auto mode already added this as race 12, so nothing changed."
    assert typed("BC 3") is None


def test_a_race_only_reaches_its_own_users_mogi(setup: Setup) -> None:
    others, _ = setup.db.create_mogi_or_get_active(SERVER, USER + 1, 12, CHANNEL)

    assert setup.send("Faraway Oasis", 3).startswith("Not added: you have no mogi running.")
    assert setup.races(others) == []


@pytest.mark.parametrize(
    "change",
    [{"id": "x"}, {"id": None}, {"track": "FO"}, {"track": []}, {"placement": 13}, {"placement": True},
     {"placement": "3"}, {"gamemode": 24, "placement": 25}, {"gamemode": 6}, {"gamemode": "24"}, {"gamemode": None},
     {"track": "Faraway Oasis → Boo Cinema"}, {"track": "Boo Cinema → "}, {"track": "BCi → AH"}, {"started_ago": -1}, {"finished_ago": float("nan")}, {"finished_ago": None}],
)
def test_wrong_requests_are_refused(change: dict[str, Any]) -> None:
    assert parse_auto_race(GOOD).track_abbr == "FO"
    with pytest.raises(ValueError):
        parse_auto_race({**GOOD, **change})


def test_a_24p_route_is_saved_and_can_be_corrected(setup: Setup) -> None:
    mogi_id = setup.start_mogi(24)

    assert setup.send("Boo Cinema → Acorn Heights", 21, gamemode=24) == "Added to your mogi as race 1."
    assert setup.races(mogi_id) == [("BCi→AH", 21)]
    [post] = setup.posts()
    assert "Boo Cinema → Acorn Heights\nPlacement : 21\nPoints : +3" in post

    [reply] = setup.bot.record_race_entry(ActiveMogi(mogi_id, 24), "bci > ah", 20)
    assert reply.startswith("Changed the race auto mode added, from 21st.")
    assert setup.races(mogi_id) == [("BCi→AH", 20)]


def test_a_24p_race_is_not_added_to_a_12p_mogi(setup: Setup) -> None:
    mogi_id = setup.start_mogi()
    assert setup.send("Faraway Oasis", 3, gamemode=24) == "Not added: your current mogi is 12p, and this race was 24p."
    assert setup.races(mogi_id) == []


def test_older_databases_get_the_new_columns(tmp_path: Path) -> None:
    db = Database(str(tmp_path / "old.db"))
    db.initialize()
    with sqlite3.connect(db.db_path) as conn:
        conn.execute("DROP INDEX idx_race_entries_auto_id")
        conn.execute("ALTER TABLE race_entries DROP COLUMN auto_id")
        conn.execute("ALTER TABLE race_entries DROP COLUMN finished_at")
        conn.execute("ALTER TABLE mogis DROP COLUMN channel_id")
        conn.execute("INSERT INTO mogis (guild_id, user_id, gamemode, status, created_at) VALUES ('5', '1', 12, 'ACTIVE', '2026-01-01T00:00:00+00:00')")
    db.initialize()
    db.initialize()
    assert db.get_mogi_place(1) == (5, None)
    assert db.add_auto_race(1, 12, "a" * 32, "FO", 3, 150, 0).status == "saved"


def test_mogi_start_remembers_its_channel(setup: Setup) -> None:
    setup.bot.register_commands()
    interaction = MagicMock(guild_id=SERVER, channel_id=CHANNEL)
    interaction.user.id = USER
    interaction.response.send_message = AsyncMock()
    asyncio.run(setup.bot.tree.get_command("mogi_start").callback(interaction, 12))
    assert setup.db.get_mogi_place(setup.db.get_active_mogi(0, USER).mogi_id) == (SERVER, CHANNEL)


def test_the_page_says_where_races_will_be_posted(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = MagicMock()
    channel.name = "mogis"
    guild = MagicMock()
    guild.get_channel_or_thread = {CHANNEL: channel}.get
    monkeypatch.setattr(setup.bot, "get_guild", {SERVER: guild}.get)

    def place_after(guild_id: int, channel_id: int | None) -> str | None:
        mogi_id, _ = setup.db.create_mogi_or_get_active(guild_id, USER, 12, channel_id)
        setup.db.stop_mogi(mogi_id)
        return setup.bot.post_place(USER)

    assert setup.bot.post_place(USER) is None  # no mogis yet
    assert place_after(SERVER, CHANNEL) == "#mogis"
    assert place_after(SERVER, CHANNEL + 1) == "the same channel as last time"
    assert place_after(0, CHANNEL) == "your DMs with the bot"
    assert place_after(SERVER + 1, CHANNEL) is None  # the bot isn't in that server
    assert place_after(SERVER, None) is None

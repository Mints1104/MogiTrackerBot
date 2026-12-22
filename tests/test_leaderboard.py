from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
from discord import app_commands

from bot import SERVER_ONLY_MESSAGE, MogiTrackerBot, build_compare_embed, find_member_names
from mogi_tracker.database import MAX_MOGI_RACES, Database, TrackStatsRow
from mogi_tracker.leaderboard import PlayerSummary, TrackGap, compare_tracks, rank_players

GUILD = 500
ME = 1
ZOE = 2


def build_db(tmp_path: Path) -> Database:
    db = Database(str(tmp_path / "leaderboard.db"))
    db.initialize()
    return db


def play(db: Database, user: int, placement: int, mogis: int = 5, gamemode: int = 12, days_ago: float = 1) -> None:
    for _ in range(mogis):
        mogi_id, _ = db.create_mogi_or_get_active(0, user, gamemode)
        for _ in range(MAX_MOGI_RACES):
            db.add_race_entry(mogi_id, "FO", placement)
        db.stop_mogi(mogi_id)
        when = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
        with sqlite3.connect(db.db_path) as conn:
            conn.execute("UPDATE mogis SET created_at = ? WHERE id = ?", (when, mogi_id))


def member(user_id: int, name: str) -> MagicMock:
    found = MagicMock(spec=discord.Member)
    found.id = user_id
    found.display_name = name
    return found


def fake_guild(*members: MagicMock) -> MagicMock:
    async def query_members(*, user_ids, limit, cache):
        assert len(user_ids) <= limit <= 100
        return [item for item in members if item.id in user_ids]

    guild = MagicMock(id=GUILD)
    guild.query_members = AsyncMock(side_effect=query_members)
    return guild


def make_bot(db: Database, guild: MagicMock | None) -> MogiTrackerBot:
    client = MogiTrackerBot(db, None)
    client.get_guild = lambda guild_id: guild if guild is not None and guild_id == guild.id else None
    return client


def fake_click(client: MogiTrackerBot, user: int, ran_by: int) -> MagicMock:
    interaction = MagicMock(client=client, guild_id=GUILD)
    interaction.user.id = user
    interaction.message.interaction_metadata = SimpleNamespace(user=SimpleNamespace(id=ran_by))
    interaction.response.defer = AsyncMock()
    interaction.response.send_message = AsyncMock()
    interaction.followup.send = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    return interaction


def test_scores_cover_only_joined_players_recent_completed_mogis(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    assert db.join_leaderboard(GUILD, ME)
    assert not db.join_leaderboard(GUILD, ME)
    db.join_leaderboard(GUILD + 1, ZOE)
    play(db, ME, 1, mogis=2)
    play(db, ME, 12, mogis=1, days_ago=40)
    play(db, ME, 1, mogis=1, gamemode=24)
    play(db, ZOE, 1)
    stopped_early, _ = db.create_mogi_or_get_active(0, ME, 12)
    db.add_race_entry(stopped_early, "FO", 1)
    db.stop_mogi(stopped_early)

    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    assert db.get_leaderboard_scores(GUILD, 12, since) == {ME: [180, 180]}

    assert db.leave_leaderboard(GUILD, ME)
    assert not db.leave_leaderboard(GUILD, ME)
    assert db.get_leaderboard_scores(GUILD, 12, since) == {}
    assert db.is_on_leaderboard(GUILD + 1, ZOE) and not db.is_on_leaderboard(GUILD, ZOE)


def test_ranking_needs_five_mogis_and_skips_people_who_left() -> None:
    scores = {1: [100] * 5, 2: [120] * 4, 3: [130] * 5, 4: [100] * 6, 5: [90] * 5}
    standings = rank_players(scores, {1, 2, 4, 5})
    assert [(item.rank, item.user_id, item.average_points, item.mogis) for item in standings] == [
        (1, 4, 100, 6),
        (2, 1, 100, 5),
        (3, 5, 90, 5),
    ]


def test_member_lookup_goes_in_batches() -> None:
    guild = fake_guild(member(1, "One"), member(150, "Late"))
    assert asyncio.run(find_member_names(guild, list(range(1, 151)))) == {1: "One", 150: "Late"}
    assert guild.query_members.await_count == 2
    assert asyncio.run(find_member_names(guild, [])) == {}


def test_leaderboard_shows_ten_and_the_viewers_own_place(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    users = range(1, 13)
    for user in users:
        db.join_leaderboard(GUILD, user)
        play(db, user, user)
    guild = fake_guild(*(member(user, f"p_{user}") for user in users))

    async def check() -> None:
        client = make_bot(db, guild)
        lines = (await client.leaderboard_embed(guild, 12, viewer_id=12)).description.split("\n")
        assert lines[0] == r"🥇 **p\_1** · 180.0 avg · 5 mogis"
        assert lines[9].startswith("**10.**")
        assert lines[10:] == ["", r"**12.** **p\_12** · 12.0 avg · 5 mogis"]
        embed = await client.leaderboard_embed(guild, 12, viewer_id=3)
        assert len(embed.description.split("\n")) == 10
        assert embed.footer.text.startswith("12 players")
        assert "Nobody is ranked yet" in (await client.leaderboard_embed(guild, 24, 1)).description

    asyncio.run(check())


def test_join_and_leave_buttons_reply_privately_and_refresh_the_message(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    play(db, ME, 1, mogis=3)
    db.join_leaderboard(GUILD, ZOE)
    play(db, ZOE, 2)
    guild = fake_guild(member(ME, "Me"), member(ZOE, "Zoe"))

    async def check() -> None:
        client = make_bot(db, guild)
        click = fake_click(client, ME, ran_by=ZOE)
        await client.change_leaderboard_membership(click, 12, joining=True)
        assert db.is_on_leaderboard(GUILD, ME)
        assert "2 more to go" in click.followup.send.await_args.args[0]
        assert click.followup.send.await_args.kwargs["ephemeral"]
        assert "Zoe" in click.edit_original_response.await_args.kwargs["embed"].description

        play(db, ME, 1, mogis=2)
        click = fake_click(client, ME, ran_by=ZOE)
        await client.change_leaderboard_membership(click, 12, joining=True)
        assert "more to go" not in click.followup.send.await_args.args[0]
        assert click.edit_original_response.await_args.kwargs["embed"].description.startswith("🥇 **Me**")

        click = fake_click(client, ME, ran_by=ZOE)
        await client.change_leaderboard_membership(click, 12, joining=False)
        assert not db.is_on_leaderboard(GUILD, ME)
        assert "Me**" not in click.edit_original_response.await_args.kwargs["embed"].description

    asyncio.run(check())


def test_leaving_still_works_when_the_message_cant_refresh(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    for user in (ME, ZOE):
        db.join_leaderboard(GUILD, user)
        play(db, user, 1)
    guild = fake_guild()
    guild.query_members = AsyncMock(side_effect=asyncio.TimeoutError)

    async def check() -> None:
        click = fake_click(make_bot(db, guild), ME, ran_by=ME)
        await click.client.change_leaderboard_membership(click, 12, joining=False)
        click.followup.send.assert_awaited_once()

    asyncio.run(check())
    assert not db.is_on_leaderboard(GUILD, ME)


def test_leaderboard_needs_a_server_with_the_bot(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def check() -> None:
        client = make_bot(db, None)
        client.register_commands()
        command = client.tree.get_command("leaderboard")
        assert isinstance(command, app_commands.Command)
        click = fake_click(client, ME, ran_by=ME)
        await command.callback(click, 12)
        click.response.send_message.assert_awaited_once_with(SERVER_ONLY_MESSAGE, ephemeral=True)
        await client.change_leaderboard_membership(click, 12, joining=True)
        assert not db.is_on_leaderboard(GUILD, ME)

    asyncio.run(check())


def test_leaderboard_command_and_view_survive_a_restart(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    db.join_leaderboard(GUILD, ME)
    play(db, ME, 1)

    async def check() -> None:
        client = make_bot(db, fake_guild(member(ME, "Me")))
        client.register_commands()
        run = fake_click(client, ME, ran_by=ME)
        await client.tree.get_command("leaderboard").callback(run, 12)
        sent = run.followup.send.await_args.kwargs
        assert "Me" in sent["embed"].description
        assert sent["view"].is_persistent()
        assert {item.custom_id for item in sent["view"].children} == {"leaderboard-join:12", "leaderboard-leave:12"}

    asyncio.run(check())


def test_compare_needs_both_players_to_have_joined(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    play(db, ZOE, 2)

    async def check() -> None:
        client = make_bot(db, fake_guild())
        me, zoe = member(ME, "Me"), member(ZOE, "Zoe")
        assert client.compare_players(None, me, zoe, 12) == SERVER_ONLY_MESSAGE
        assert client.compare_players(GUILD + 1, me, zoe, 12) == SERVER_ONLY_MESSAGE
        assert "someone else" in client.compare_players(GUILD, me, me, 12)
        assert client.compare_players(GUILD, me, zoe, 12).startswith("You need to join")
        db.join_leaderboard(GUILD, ME)
        db.join_leaderboard(GUILD + 1, ZOE)
        assert client.compare_players(GUILD, me, zoe, 12).startswith("Zoe hasn't joined")
        db.join_leaderboard(GUILD, ZOE)
        assert "No completed 12p" in client.compare_players(GUILD, me, zoe, 12)
        play(db, ME, 1, mogis=1)
        embed = client.compare_players(GUILD, me, zoe, 12)
        assert embed.title == "Me vs Zoe (12p)"
        assert "**Me** is ahead on" in embed.description and "**Zoe** is ahead on" not in embed.description
        left = MagicMock(spec=discord.User, id=ZOE, display_name="Zoe")
        assert client.compare_players(GUILD, me, left, 12).startswith("Zoe hasn't joined")

    asyncio.run(check())


def test_compare_tracks_puts_the_biggest_gaps_first() -> None:
    def row(abbr: str, average: float, races: int = 3) -> TrackStatsRow:
        return TrackStatsRow(abbr, abbr, races, average, 1, 12)

    mine = [row("A", 1), row("B", 5), row("C", 9), row("D", 4), row("E", 1, races=2), row("F", 1)]
    theirs = [row("A", 2), row("B", 9), row("C", 3), row("D", 4), row("E", 9)]
    ahead, behind = compare_tracks(mine, theirs, 5)
    assert [gap.track_abbr for gap in ahead] == ["B", "A"]
    assert [gap.track_abbr for gap in behind] == ["C"]
    assert len(compare_tracks(mine, theirs, 1)[0]) == 1


def test_compare_embed_keeps_awkward_names_inside_the_table() -> None:
    summary = PlayerSummary(97.75, 5.125, 124, 50, [91, 102])
    embed = build_compare_embed(
        ("```long_name_here", "Zoe"), (summary, summary), ([TrackGap("rKTB", 2.8, 4.125)], []), 12
    )
    assert embed.description.count("```") == 4
    assert "'''long_n…" in embed.description
    table = embed.description.split("```")[1].strip("\n").split("\n")
    assert len({len(line) for line in table}) == 1
    print(embed.description)

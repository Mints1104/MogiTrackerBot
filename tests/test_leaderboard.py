from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord

from bot import DM_GUILD_ID, MogiTrackerBot, build_compare_embed, find_member_names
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


def fake_click(client: MogiTrackerBot, user: int, ran_by: int, guild_id: int | None = GUILD) -> MagicMock:
    interaction = MagicMock(client=client, guild_id=guild_id)
    interaction.user.id = user
    interaction.user.display_name = {ME: "Me", ZOE: "Zoe"}[user]
    interaction.message.interaction_metadata = SimpleNamespace(user=SimpleNamespace(id=ran_by))
    interaction.response.defer = AsyncMock()
    interaction.response.send_message = AsyncMock()
    interaction.followup.send = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    return interaction


def test_scores_cover_only_joined_players_recent_completed_mogis(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    db.join_leaderboard(GUILD, ME, "Old name")
    db.join_leaderboard(GUILD, ME, "Me")
    assert db.get_leaderboard_names(GUILD) == {ME: "Me"}
    db.refresh_leaderboard_name(GUILD, ZOE, "Zoe")
    assert not db.is_on_leaderboard(GUILD, ZOE)
    db.join_leaderboard(GUILD + 1, ZOE, "Zoe")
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
        db.join_leaderboard(GUILD, user, f"p_{user}")
        play(db, user, user)
    guild = fake_guild(*(member(user, f"p_{user}") for user in users))

    async def check() -> None:
        client = make_bot(db, guild)
        lines = (await client.leaderboard_embed(GUILD, 12, viewer_id=12)).description.split("\n")
        assert lines[0] == r"🥇 **p\_1** · 180.0 avg · 5 mogis"
        assert lines[9].startswith("**10.**")
        assert lines[10:] == ["", r"**12.** **p\_12** · 12.0 avg · 5 mogis"]
        embed = await client.leaderboard_embed(GUILD, 12, viewer_id=3)
        assert len(embed.description.split("\n")) == 10
        assert embed.footer.text.startswith("12 players")
        assert "Nobody is ranked yet" in (await client.leaderboard_embed(GUILD, 24, 1)).description

    asyncio.run(check())


def test_join_and_leave_buttons_reply_privately_and_refresh_the_message(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    play(db, ME, 1, mogis=3)
    db.join_leaderboard(GUILD, ZOE, "Zoe")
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
        db.join_leaderboard(GUILD, user, f"p_{user}")
        play(db, user, 1)
    guild = fake_guild()
    guild.query_members = AsyncMock(side_effect=asyncio.TimeoutError)

    async def check() -> None:
        click = fake_click(make_bot(db, guild), ME, ran_by=ME)
        await click.client.change_leaderboard_membership(click, 12, joining=False)
        click.followup.send.assert_awaited_once()

    asyncio.run(check())
    assert not db.is_on_leaderboard(GUILD, ME)


def test_dms_use_a_separate_global_leaderboard(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    play(db, ME, 1)
    play(db, ZOE, 2)
    db.join_leaderboard(GUILD, ZOE, "Zoe")

    async def check() -> None:
        client = make_bot(db, None)
        click = fake_click(client, ME, ran_by=ME, guild_id=None)
        await client.change_leaderboard_membership(click, 12, joining=True)
        assert "Anyone who uses Mogi Tracker" in click.followup.send.await_args.args[0]
        embed = click.edit_original_response.await_args.kwargs["embed"]
        assert embed.title == "Global mogi leaderboard (12p)"
        assert "Me" in embed.description and "Zoe" not in embed.description
        assert db.is_on_leaderboard(DM_GUILD_ID, ME) and not db.is_on_leaderboard(GUILD, ME)
        # Zoe only joined a server's leaderboard, so she can't be compared with here.
        assert "couldn't find" in await client.compare_players(DM_GUILD_ID, member(ME, "Me"), "Zoe", 12)

    asyncio.run(check())


def test_servers_without_the_bot_use_saved_names(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    play(db, ME, 1)
    db.join_leaderboard(GUILD, ME, "Old name")

    async def check() -> None:
        client = make_bot(db, None)
        client.register_commands()
        run = fake_click(client, ME, ran_by=ME)
        await client.tree.get_command("leaderboard").callback(run, 12)
        embed = run.followup.send.await_args.kwargs["embed"]
        assert embed.title == "Mogi leaderboard (12p)"
        assert "**Me**" in embed.description

    asyncio.run(check())


def test_names_are_added_to_an_older_leaderboard_table(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    with sqlite3.connect(db.db_path) as conn:
        conn.execute("DROP TABLE leaderboard_members")
        conn.execute(
            "CREATE TABLE leaderboard_members (guild_id TEXT NOT NULL, user_id TEXT NOT NULL, "
            "joined_at TEXT NOT NULL, PRIMARY KEY (guild_id, user_id))"
        )
        conn.execute("INSERT INTO leaderboard_members VALUES (?, ?, 'x')", (str(GUILD), str(ME)))
    db.initialize()
    db.initialize()
    assert db.is_on_leaderboard(GUILD, ME) and db.get_leaderboard_names(GUILD) == {}
    db.refresh_leaderboard_name(GUILD, ME, "Me")
    assert db.get_leaderboard_names(GUILD) == {ME: "Me"}


def test_compare_lists_only_others_on_the_same_leaderboard(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def check() -> None:
        client = make_bot(db, None)
        client.register_commands()
        complete = client.tree.get_command("compare")._params["player"].autocomplete
        run = fake_click(client, ME, ran_by=ME, guild_id=None)
        db.join_leaderboard(DM_GUILD_ID, ZOE, "Zoe")
        db.join_leaderboard(DM_GUILD_ID, 3, "adam")
        db.join_leaderboard(GUILD, 4, "Elsewhere")
        assert await complete(run, "") == []  # not on it themselves
        db.join_leaderboard(DM_GUILD_ID, ME, "Me")
        assert [(item.name, item.value) for item in await complete(run, "")] == [("adam", "3"), ("Zoe", "2")]
        assert [item.name for item in await complete(run, "zO")] == ["Zoe"]

    asyncio.run(check())


def test_leaderboard_command_and_view_survive_a_restart(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    db.join_leaderboard(GUILD, ME, "Me")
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
        guild = fake_guild(member(ME, "Me"), member(ZOE, "Zoe"))
        client = make_bot(db, guild)
        me = member(ME, "Me")

        async def compare(player: str = str(ZOE)):
            return await client.compare_players(GUILD, me, player, 12)

        assert (await compare()).startswith("You need to join this server's leaderboard")
        db.join_leaderboard(GUILD, ME, "Me")
        db.join_leaderboard(GUILD + 1, ZOE, "Zoe")
        assert "couldn't find" in await compare()
        db.join_leaderboard(GUILD, ZOE, "Zoe")
        assert "someone else" in await compare(str(ME))
        assert "No completed 12p" in await compare()
        play(db, ME, 1, mogis=1)
        for player in (str(ZOE), " zoe "):
            embed = await compare(player)
            assert embed.title == "Me vs Zoe (12p)"
            assert "**Me** is ahead on" in embed.description and "**Zoe** is ahead on" not in embed.description
        db.join_leaderboard(GUILD, 3, "ZOE")
        assert "couldn't find" in await compare("zoe")  # two players share the name

        guild.query_members = AsyncMock(return_value=[])  # Zoe left the server
        assert "couldn't find" in await compare()
        guild.query_members = AsyncMock(side_effect=asyncio.TimeoutError)
        assert (await compare()).title == "Me vs Zoe (12p)"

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

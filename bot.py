from __future__ import annotations

import logging
import re
from typing import Final

import discord
from discord import app_commands
from dotenv import load_dotenv

from mogi_tracker.config import load_settings
from mogi_tracker.database import (
    Database,
    MAX_MOGI_RACES,
    MogiStatsRow,
    MogiSummary,
    RaceEditResult,
    RaceEntry,
    TrackStatsRow,
)

ENTRY_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^([A-Za-z][A-Za-z'\- ]{1,40})\s+(\d{1,2})$"
)
DELETE_RACE_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^delete\s+race\s+(\d{1,2})$",
    flags=re.IGNORECASE,
)


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


class MogiTrackerBot(discord.Client):
    def __init__(self, db: Database, guild_id: int | None) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.db = db
        self.guild_id = guild_id

    async def setup_hook(self) -> None:
        self.register_commands()
        if self.guild_id is not None:
            guild = discord.Object(id=self.guild_id)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()

    def register_commands(self) -> None:
        @self.tree.command(name="mogi_start", description="Start tracking a new mogi.")
        @app_commands.describe(
            gamemode="Pick either 12 or 24 players",
            debug="Optional debug diagnostics for this command",
        )
        async def mogi_start(
            interaction: discord.Interaction,
            gamemode: int,
            debug: bool = False,
        ) -> None:
            if interaction.guild_id is None:
                await interaction.response.send_message(
                    "This command only works in a server.", ephemeral=True
                )
                return

            if gamemode not in (12, 24):
                await interaction.response.send_message(
                    "Invalid gamemode. Use 12 or 24.", ephemeral=True
                )
                return

            mogi_id, created = self.db.create_mogi_or_get_active(
                guild_id=interaction.guild_id,
                user_id=interaction.user.id,
                gamemode=gamemode,
            )
            if not created:
                await interaction.response.send_message(
                    f"You already have an active mogi (ID: {mogi_id}). Use /mogi_stop first.",
                    ephemeral=True,
                )
                return

            await interaction.response.send_message(
                "\n".join(
                    [
                        f"Started mogi #{mogi_id} ({gamemode} players).",
                        "Now send entries like: FO 3",
                        "I will auto-append each race and confirm your running history.",
                    ]
                )
            )

            if debug:
                await interaction.followup.send(
                    format_start_debug_message(
                        guild_id=interaction.guild_id,
                        user_id=interaction.user.id,
                        gamemode=gamemode,
                        mogi_id=mogi_id,
                    ),
                    ephemeral=True,
                )

        @self.tree.command(name="mogi_stop", description="Stop your active mogi.")
        async def mogi_stop(interaction: discord.Interaction) -> None:
            if interaction.guild_id is None:
                await interaction.response.send_message(
                    "This command only works in a server.", ephemeral=True
                )
                return

            active = self.db.get_active_mogi(interaction.guild_id, interaction.user.id)
            if active is None:
                await interaction.response.send_message(
                    "You have no active mogi to stop.", ephemeral=True
                )
                return

            result = self.db.stop_mogi(active.mogi_id)
            if result is None:
                await interaction.response.send_message(
                    "Could not close your active mogi. Please try again.",
                    ephemeral=True,
                )
                return

            if result.status == "COMPLETED":
                await interaction.response.send_message(
                    "\n".join(
                        [
                            f"Mogi #{active.mogi_id} is now closed as COMPLETED.",
                                f"Recorded races: {result.race_count}/{MAX_MOGI_RACES}.",
                            "All races were already saved as you entered them.",
                            "Use /mogi_list to view completed mogis.",
                        ]
                    )
                )
                return

            await interaction.response.send_message(
                "\n".join(
                    [
                        f"Mogi #{active.mogi_id} is now closed as CANCELLED.",
                        f"Recorded races: {result.race_count}/{MAX_MOGI_RACES}.",
                        "All recorded races remain stored, but this mogi will not appear in /mogi_list.",
                    ]
                )
            )

        @self.tree.command(name="mogi_list", description="List your mogis in this server.")
        async def mogi_list(interaction: discord.Interaction) -> None:
            if interaction.guild_id is None:
                await interaction.response.send_message(
                    "This command only works in a server.", ephemeral=True
                )
                return

            mogis = self.db.list_mogis_for_user(interaction.guild_id, interaction.user.id)
            if not mogis:
                await interaction.response.send_message(
                    "You have no mogis yet. Start one with /mogi_start.",
                    ephemeral=True,
                )
                return

            await interaction.response.send_message(format_mogi_list(mogis))

        @self.tree.command(name="mogi_delete", description="Delete one of your mogis by ID.")
        @app_commands.describe(mogi_id="The mogi ID shown in /mogi_list")
        async def mogi_delete(interaction: discord.Interaction, mogi_id: int) -> None:
            if interaction.guild_id is None:
                await interaction.response.send_message(
                    "This command only works in a server.", ephemeral=True
                )
                return

            mogi = self.db.get_mogi_for_user(
                guild_id=interaction.guild_id,
                user_id=interaction.user.id,
                mogi_id=mogi_id,
            )
            if mogi is None:
                await interaction.response.send_message(
                    f"I could not find mogi #{mogi_id} for your account in this server.",
                    ephemeral=True,
                )
                return

            if mogi.status == "DELETED":
                await interaction.response.send_message(
                    f"Mogi #{mogi_id} is already deleted.",
                    ephemeral=True,
                )
                return

            if mogi.status == "ACTIVE":
                await interaction.response.send_message(
                    f"Mogi #{mogi_id} is active. Run /mogi_stop first, then /mogi_delete {mogi_id}.",
                    ephemeral=True,
                )
                return

            deleted = self.db.soft_delete_mogi_for_user(
                guild_id=interaction.guild_id,
                user_id=interaction.user.id,
                mogi_id=mogi_id,
            )
            if not deleted:
                await interaction.response.send_message(
                    f"Could not delete mogi #{mogi_id}. Please try again.",
                    ephemeral=True,
                )
                return

            await interaction.response.send_message(
                "\n".join(
                    [
                        f"Deleted mogi #{mogi_id}.",
                        "It will no longer appear in /mogi_list.",
                    ]
                )
            )

        @self.tree.command(name="mogi_edit_race", description="Edit placement (and optional track) for a race.")
        @app_commands.describe(
            mogi_id="The mogi ID to edit",
            race_number="The race number inside the mogi",
            placement="New placement value",
            track="Optional new track abbreviation or full track name",
        )
        async def mogi_edit_race(
            interaction: discord.Interaction,
            mogi_id: int,
            race_number: int,
            placement: int,
            track: str | None = None,
        ) -> None:
            if interaction.guild_id is None:
                await interaction.response.send_message(
                    "This command only works in a server.", ephemeral=True
                )
                return

            if race_number < 1:
                await interaction.response.send_message(
                    "Race number must be 1 or higher.",
                    ephemeral=True,
                )
                return

            mogi = self.db.get_mogi_for_user(
                guild_id=interaction.guild_id,
                user_id=interaction.user.id,
                mogi_id=mogi_id,
            )
            if mogi is None or mogi.status == "DELETED":
                await interaction.response.send_message(
                    f"I could not find mogi #{mogi_id} for your account in this server.",
                    ephemeral=True,
                )
                return

            if placement < 1 or placement > mogi.gamemode:
                await interaction.response.send_message(
                    f"Placement must be between 1 and {mogi.gamemode} for mogi #{mogi_id}.",
                    ephemeral=True,
                )
                return

            new_track_abbr: str | None = None
            if track is not None and track.strip():
                resolved = self.db.resolve_track(track)
                if resolved is None:
                    await interaction.response.send_message(
                        f"Unknown track '{track}'. Use a seeded abbreviation or full track name.",
                        ephemeral=True,
                    )
                    return
                new_track_abbr, _ = resolved

            edited = self.db.update_race_entry(
                mogi_id=mogi_id,
                race_number=race_number,
                placement=placement,
                track_abbr=new_track_abbr,
            )
            if edited is None:
                await interaction.response.send_message(
                    f"Race {race_number} was not found in mogi #{mogi_id}.",
                    ephemeral=True,
                )
                return

            await interaction.response.send_message(
                format_race_edit_confirmation(mogi_id, edited)
            )

        @self.tree.command(name="view_mogi", description="Show race history for one mogi ID.")
        @app_commands.describe(mogi_id="The mogi ID to view")
        async def view_mogi(interaction: discord.Interaction, mogi_id: int) -> None:
            if interaction.guild_id is None:
                await interaction.response.send_message(
                    "This command only works in a server.", ephemeral=True
                )
                return

            mogi = self.db.get_mogi_for_user(
                guild_id=interaction.guild_id,
                user_id=interaction.user.id,
                mogi_id=mogi_id,
            )
            if mogi is None or mogi.status == "DELETED":
                await interaction.response.send_message(
                    f"I could not find mogi #{mogi_id} for your account in this server.",
                    ephemeral=True,
                )
                return

            entries = self.db.list_entries(mogi_id)
            if not entries:
                await interaction.response.send_message(
                    f"Mogi #{mogi_id} has no races recorded yet.",
                    ephemeral=True,
                )
                return

            await interaction.response.send_message(format_mogi_race_history(mogi_id, entries))

        @self.tree.command(name="track_stats", description="Show your average, best and worst placement by track.")
        async def track_stats(interaction: discord.Interaction) -> None:
            if interaction.guild_id is None:
                await interaction.response.send_message(
                    "This command only works in a server.", ephemeral=True
                )
                return

            stats = self.db.get_track_stats_for_user(interaction.guild_id, interaction.user.id)
            if not stats:
                await interaction.response.send_message(
                    "No completed mogi races found yet. Finish a mogi first, then try /track_stats.",
                    ephemeral=True,
                )
                return

            await interaction.response.send_message(format_track_stats(stats))

        @self.tree.command(name="mogi_stats", description="Show your performance summary for each completed mogi.")
        async def mogi_stats(interaction: discord.Interaction) -> None:
            if interaction.guild_id is None:
                await interaction.response.send_message(
                    "This command only works in a server.", ephemeral=True
                )
                return

            stats = self.db.get_mogi_stats_for_user(interaction.guild_id, interaction.user.id)
            if not stats:
                await interaction.response.send_message(
                    "No completed mogis found yet. Finish a mogi first, then try /mogi_stats.",
                    ephemeral=True,
                )
                return

            await interaction.response.send_message(format_mogi_stats(stats))

    async def on_ready(self) -> None:
        logging.info("Logged in as %s (%s)", self.user, self.user.id if self.user else "-")

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return
        if message.guild is None:
            return

        active = self.db.get_active_mogi(message.guild.id, message.author.id)
        if active is None:
            return

        delete_match = DELETE_RACE_PATTERN.match(message.content.strip())
        if delete_match is not None:
            race_to_delete = int(delete_match.group(1))
            deleted = self.db.delete_race_entry(active.mogi_id, race_to_delete)
            if not deleted:
                await message.reply(
                    f"Race {race_to_delete} was not found in your active mogi."
                )
                return

            entries_after_delete = self.db.list_entries(active.mogi_id)
            if not entries_after_delete:
                await message.reply(
                    "Deleted race {race_number}. No races are currently recorded.".format(
                        race_number=race_to_delete
                    )
                )
                return

            await message.reply(
                "\n".join(
                    [
                        f"Deleted race {race_to_delete}.",
                        "Updated race order:",
                        format_mogi_race_history(active.mogi_id, entries_after_delete),
                    ]
                )
            )
            return

        match = ENTRY_PATTERN.match(message.content.strip())
        if match is None:
            return

        raw_abbr, placement_text = match.groups()
        placement = int(placement_text)
        if placement < 1 or placement > active.gamemode:
            await message.reply(
                f"Invalid placement {placement}. For this mogi, use a value from 1 to {active.gamemode}."
            )
            return

        resolved = self.db.resolve_track(raw_abbr)
        if resolved is None:
            await message.reply(
                f"Unknown track '{raw_abbr}'. Try a seeded abbreviation (for example: rWS) or full track name (for example: Wario Stadium)."
            )
            return

        track_abbr, _ = resolved
        add_result = self.db.add_race_entry(active.mogi_id, track_abbr, placement)
        if add_result.entry is None:
            if add_result.reason == "limit":
                await message.reply(
                    "This mogi already has 12 races recorded. No additional races can be added."
                )
                return

            if add_result.reason == "closed":
                await message.reply(
                    "This mogi is already closed. Start a new one with /mogi_start."
                )
                return

            await message.reply(
                "Could not record this race. Please try again."
            )
            return

        entry = add_result.entry

        entries = self.db.list_entries(active.mogi_id)

        await message.reply(format_entry_confirmation(entry, entries))

        if entry.race_number == MAX_MOGI_RACES:
            self.db.stop_mogi(active.mogi_id)
            await message.channel.send(
                "\n".join(
                    [
                        f"Mogi #{active.mogi_id} has been saved successfully.",
                        "Use /mogi_list to view your mogi history.",
                    ]
                )
            )


def format_entry_confirmation(entry: RaceEntry, entries: list[RaceEntry]) -> str:
    lines = [
        f"Race {entry.race_number}",
        entry.track_name,
        f"Placement : {entry.placement}",
        "",
        "Races",
    ]

    lines.extend(
        f"{item.race_number}: {ordinal(item.placement)} ({item.track_abbr})" for item in entries
    )
    return "\n".join(lines)


def format_start_debug_message(
    guild_id: int,
    user_id: int,
    gamemode: int,
    mogi_id: int,
) -> str:
    return "\n".join(
        [
            "Debug info for /mogi_start",
            f"guild_id: {guild_id}",
            f"user_id: {user_id}",
            f"gamemode: {gamemode}",
            f"created_mogi_id: {mogi_id}",
            "active_mogi_rule: one ACTIVE mogi per (guild_id, user_id)",
        ]
    )


def format_mogi_list(mogis: list[MogiSummary]) -> str:
    lines = ["Your Mogis"]
    for item in mogis[:20]:
        lines.append(
            f"#{item.mogi_id} | {item.status} | {item.gamemode}p | Races: {item.race_count}"
        )

    remaining = len(mogis) - 20
    if remaining > 0:
        lines.append(f"...and {remaining} more")

    return "\n".join(lines)


def format_mogi_race_history(mogi_id: int, entries: list[RaceEntry]) -> str:
    lines = [f"Mogi #{mogi_id}", "Races"]
    lines.extend(
        f"{item.race_number}: {ordinal(item.placement)} ({item.track_abbr})" for item in entries
    )
    return "\n".join(lines)


def format_race_edit_confirmation(mogi_id: int, result: RaceEditResult) -> str:
    return "\n".join(
        [
            f"Updated mogi #{mogi_id} race {result.race_number}.",
            result.track_name,
            f"Placement : {result.placement}",
            f"Stored as: {result.track_abbr}",
        ]
    )


def format_track_stats(stats: list[TrackStatsRow]) -> str:
    lines = ["Track Stats (Completed Mogis)"]
    for item in stats:
        lines.append(
            "{abbr} | Avg: {avg:.2f} | Best: {best} | Worst: {worst} | Races: {races}".format(
                abbr=item.track_abbr,
                avg=item.average_placement,
                best=item.best_placement,
                worst=item.worst_placement,
                races=item.races,
            )
        )

    return "\n".join(lines)


def format_mogi_stats(stats: list[MogiStatsRow]) -> str:
    lines = ["Mogi Stats (Completed Mogis)"]
    for item in stats:
        lines.append(
            "#{mogi_id} | Avg: {avg:.2f} | Best: {best} | Worst: {worst} | Races: {races}".format(
                mogi_id=item.mogi_id,
                avg=item.average_placement,
                best=item.best_placement,
                worst=item.worst_placement,
                races=item.races,
            )
        )

    return "\n".join(lines)


if __name__ == "__main__":
    load_dotenv()
    settings = load_settings()

    if not settings.token:
        raise RuntimeError("DISCORD_TOKEN is missing. Set it in your environment or .env file.")

    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )

    database = Database(settings.database_path)
    database.initialize()

    bot = MogiTrackerBot(database, settings.command_guild_id)
    bot.run(settings.token)

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import re
from typing import Final, Optional

import discord
from discord import app_commands
from dotenv import load_dotenv

from mogi_tracker.config import load_settings
from mogi_tracker.database import (
    Database,
    MAX_MOGI_RACES,
    MogiStatsRow,
    RaceEditResult,
    RaceEntry,
    ResetUserDataResult,
    TrackStatsRow,
)

ENTRY_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^([A-Za-z][A-Za-z0-9'\- ]{1,40})\s+(\d{1,2})$"
)
DELETE_RACE_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^delete\s+race\s+(\d{1,2})$",
    flags=re.IGNORECASE,
)
MAX_MESSAGE_CHARS: Final[int] = 1800
HELP_PAGE_SIZE: Final[int] = 4


@dataclass(frozen=True)
class HelpCommandInfo:
    name: str
    usage: str
    use_case: str


HELP_COMMANDS: list[HelpCommandInfo] = [
    HelpCommandInfo(
        name="mogi_start",
        usage="/mogi_start gamemode:<12|24> [debug:<true|false>]",
        use_case="Starts a new mogi session for you in this server.",
    ),
    HelpCommandInfo(
        name="mogi_stop",
        usage="/mogi_stop",
        use_case="Closes your active mogi. Completed at 12 races, otherwise cancelled.",
    ),
    HelpCommandInfo(
        name="mogi_delete",
        usage="/mogi_delete mogi_id:<id>",
        use_case="Deletes one of your mogis by ID.",
    ),
    HelpCommandInfo(
        name="mogi_reset",
        usage="/mogi_reset confirm:<true|false>",
        use_case="Permanently deletes ALL of your mogis and race history. Irreversible.",
    ),
    HelpCommandInfo(
        name="mogi_edit_race",
        usage="/mogi_edit_race mogi_id:<id> race_number:<n> placement:<p> [track:<abbr|name>]",
        use_case="Edits a specific race entry in one of your mogis.",
    ),
    HelpCommandInfo(
        name="view_mogi",
        usage="/view_mogi mogi_id:<id>",
        use_case="Shows race-by-race history for the chosen mogi.",
    ),
    HelpCommandInfo(
        name="track_stats",
        usage="/track_stats gamemode:<12|24> [formatting:<table|pt>]",
        use_case="Shows placement by track, month by month. Use the buttons to page between months or switch to All Time.",
    ),
    HelpCommandInfo(
        name="mogi_stats",
        usage="/mogi_stats gamemode:<12|24> [formatting:<table|pt>]",
        use_case="Shows per-mogi performance summary for the selected mode.",
    ),
    HelpCommandInfo(
        name="race entry",
        usage="<track_abbr_or_name> <placement>  e.g.  rMC 3",
        use_case="During active mogi, records a race result immediately.",
    ),
    HelpCommandInfo(
        name="delete race",
        usage="delete race <number>  e.g.  delete race 5",
        use_case="During active mogi, removes that race and renumbers later races.",
    ),
]


class HelpPaginationView(discord.ui.View):
    def __init__(self, pages: list[discord.Embed], author_id: int) -> None:
        super().__init__(timeout=300)
        self.pages = pages
        self.author_id = author_id
        self.page_index = 0
        self._update_buttons()

    def _update_buttons(self) -> None:
        total = len(self.pages)
        at_start = self.page_index == 0
        at_end = self.page_index == total - 1

        self.first_button.disabled = at_start
        self.prev_button.disabled = at_start
        self.next_button.disabled = at_end
        self.last_button.disabled = at_end
        self.page_button.label = f"{self.page_index + 1}/{total}"

    async def _ensure_author(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Only the user who opened this help panel can use these buttons.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="<<", style=discord.ButtonStyle.blurple)
    async def first_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        if not await self._ensure_author(interaction):
            return
        self.page_index = 0
        self._update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.page_index], view=self)

    @discord.ui.button(label="<", style=discord.ButtonStyle.secondary)
    async def prev_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        if not await self._ensure_author(interaction):
            return
        self.page_index = max(0, self.page_index - 1)
        self._update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.page_index], view=self)

    @discord.ui.button(label="1/1", style=discord.ButtonStyle.secondary, disabled=True)
    async def page_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        if not await self._ensure_author(interaction):
            return
        await interaction.response.defer()

    @discord.ui.button(label=">", style=discord.ButtonStyle.secondary)
    async def next_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        if not await self._ensure_author(interaction):
            return
        self.page_index = min(len(self.pages) - 1, self.page_index + 1)
        self._update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.page_index], view=self)

    @discord.ui.button(label=">>", style=discord.ButtonStyle.blurple)
    async def last_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        if not await self._ensure_author(interaction):
            return
        self.page_index = len(self.pages) - 1
        self._update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.page_index], view=self)


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def current_month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def format_month_label(month: str) -> str:
    return datetime.strptime(month, "%Y-%m").strftime("%B %Y")


def resolve_default_month_index(months: list[str], current_month: str) -> int:
    if current_month in months:
        return months.index(current_month)
    return len(months) - 1


class TrackStatsView(discord.ui.View):
    def __init__(
        self,
        db: Database,
        author_id: int,
        guild_id: int,
        user_id: int,
        gamemode: int,
        output_mode: str,
        months: list[str],
        initial_month: str,
    ) -> None:
        super().__init__(timeout=300)
        self.db = db
        self.author_id = author_id
        self.guild_id = guild_id
        self.user_id = user_id
        self.gamemode = gamemode
        self.output_mode = output_mode
        self.months = months
        self.month_index = resolve_default_month_index(months, initial_month)
        self.showing_all_time = False
        self._update_buttons()

    async def _ensure_author(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Only the user who ran this command can use these buttons.",
                ephemeral=True,
            )
            return False
        return True

    def _update_buttons(self) -> None:
        self.prev_button.disabled = self.showing_all_time or self.month_index <= 0
        self.next_button.disabled = (
            self.showing_all_time or self.month_index >= len(self.months) - 1
        )
        self.all_time_button.style = (
            discord.ButtonStyle.green if self.showing_all_time else discord.ButtonStyle.blurple
        )

    def build_embed(self) -> discord.Embed:
        if self.showing_all_time:
            stats = self.db.get_track_stats_for_user(self.guild_id, self.user_id, self.gamemode)
            period_label = "All Time"
        else:
            month = self.months[self.month_index]
            stats = self.db.get_track_stats_for_user_by_month(
                self.guild_id, self.user_id, self.gamemode, month
            )
            period_label = format_month_label(month)

        if not stats:
            body = "No races recorded for this period."
        elif self.output_mode == "pt":
            body = "\n".join(format_track_stats_lines_plaintext(stats))
        else:
            body = "```text\n" + "\n".join(format_track_stats_lines(stats)) + "\n```"

        embed = discord.Embed(
            title=f"Track Stats ({self.gamemode}p)",
            description=body,
            color=discord.Color.blurple(),
        )
        embed.set_footer(text=period_label)
        return embed

    @discord.ui.button(label="◀ Prev", style=discord.ButtonStyle.secondary)
    async def prev_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        if not await self._ensure_author(interaction):
            return
        self.month_index = max(0, self.month_index - 1)
        self._update_buttons()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    @discord.ui.button(label="All Time", style=discord.ButtonStyle.blurple)
    async def all_time_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        if not await self._ensure_author(interaction):
            return
        self.showing_all_time = not self.showing_all_time
        self._update_buttons()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    @discord.ui.button(label="Next ▶", style=discord.ButtonStyle.secondary)
    async def next_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        if not await self._ensure_author(interaction):
            return
        self.month_index = min(len(self.months) - 1, self.month_index + 1)
        self._update_buttons()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)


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
            logging.info("Sync mode: guild-only command sync for guild_id=%s", self.guild_id)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            logging.info("Sync mode: global command sync")
            await self.tree.sync()

    def register_commands(self) -> None:
        @self.tree.command(name="help", description="Show command help and usage examples.")
        async def help_command(interaction: discord.Interaction) -> None:
            pages = build_help_embeds()
            view = HelpPaginationView(pages, interaction.user.id)
            await interaction.response.send_message(
                embed=pages[0],
                view=view,
                ephemeral=True,
            )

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
                        "Send entries e.g. FO 3 or Faraway Oasis 3",
                        "Each race will be tracked and the mogi will be auto-submitted after the 12th race is entered",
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
                            f"Use /mogi_stats gamemode:{active.gamemode} to view completed mogis.",
                        ]
                    )
                )
                return

            await interaction.response.send_message(
                "\n".join(
                    [
                        f"Mogi #{active.mogi_id} is now closed as CANCELLED.",
                        f"Recorded races: {result.race_count}/{MAX_MOGI_RACES}.",
                        "All recorded races remain stored, but this mogi will not appear in stats.",
                    ]
                )
            )

        @self.tree.command(name="mogi_delete", description="Delete one of your mogis by ID.")
        @app_commands.describe(mogi_id="The mogi ID shown in /mogi_stats")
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
                        "It will no longer appear in /mogi_stats.",
                    ]
                )
            )

        @self.tree.command(
            name="mogi_reset",
            description="Permanently delete ALL of your tracked mogi data.",
        )
        @app_commands.describe(
            confirm="Set to true to confirm this irreversible action.",
        )
        async def mogi_reset(interaction: discord.Interaction, confirm: bool) -> None:
            if interaction.guild_id is None:
                await interaction.response.send_message(
                    "This command only works in a server.", ephemeral=True
                )
                return

            if not confirm:
                await interaction.response.send_message(
                    "This permanently deletes ALL your mogis and race history across every server. "
                    "Run /mogi_reset confirm:true to proceed.",
                    ephemeral=True,
                )
                return

            result = self.db.reset_user_data(interaction.user.id)
            await interaction.response.send_message(format_mogi_reset_confirmation(result))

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
            track: Optional[str] = None,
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
                        f"Unknown track '{track}'. Use the track abbreviation or full track name.",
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
        @app_commands.describe(
            gamemode="Choose 12 or 24 player mogi stats",
            formatting="Output style: table (default) or pt",
        )
        @app_commands.choices(
            formatting=[
                app_commands.Choice(name="table", value="table"),
                app_commands.Choice(name="pt", value="pt"),
            ]
        )
        async def track_stats(
            interaction: discord.Interaction,
            gamemode: int,
            formatting: Optional[app_commands.Choice[str]] = None,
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

            months = self.db.get_track_stats_months_for_user(
                interaction.guild_id,
                interaction.user.id,
                gamemode,
            )
            if not months:
                await interaction.response.send_message(
                    f"No completed {gamemode}p mogi races found yet. Finish one first, then try /track_stats.",
                    ephemeral=True,
                )
                return

            output_mode = formatting.value if formatting is not None else "table"
            view = TrackStatsView(
                db=self.db,
                author_id=interaction.user.id,
                guild_id=interaction.guild_id,
                user_id=interaction.user.id,
                gamemode=gamemode,
                output_mode=output_mode,
                months=months,
                initial_month=current_month_key(),
            )
            await interaction.response.send_message(embed=view.build_embed(), view=view)

        @self.tree.command(name="mogi_stats", description="Show your performance summary for each completed mogi.")
        @app_commands.describe(
            gamemode="Choose 12 or 24 player mogi stats",
            formatting="Output style: table (default) or pt",
        )
        @app_commands.choices(
            formatting=[
                app_commands.Choice(name="table", value="table"),
                app_commands.Choice(name="pt", value="pt"),
            ]
        )
        async def mogi_stats(
            interaction: discord.Interaction,
            gamemode: int,
            formatting: Optional[app_commands.Choice[str]] = None,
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

            stats = self.db.get_mogi_stats_for_user(
                interaction.guild_id,
                interaction.user.id,
                gamemode,
            )
            if not stats:
                await interaction.response.send_message(
                    f"No completed {gamemode}p mogis found yet. Finish one first, then try /mogi_stats.",
                    ephemeral=True,
                )
                return

            output_mode = formatting.value if formatting is not None else "table"
            title = f"Mogi Stats ({gamemode}p)"
            if output_mode == "pt":
                lines = format_mogi_stats_lines_plaintext(stats)
                pages = paginate_lines(title, lines)
            else:
                lines = format_mogi_stats_lines(stats)
                pages = paginate_codeblock_lines(title, lines)
            await send_paginated_interaction(interaction, pages)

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
                f"Unknown track '{raw_abbr}'. Ensure you are using either the abbreviation (e.g: rWS) or full track name (e.g: Wario Stadium)."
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
                        f"Use /mogi_stats gamemode:{active.gamemode} to view your mogi history.",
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


def format_mogi_reset_confirmation(result: ResetUserDataResult) -> str:
    race_word = "race" if result.races_deleted == 1 else "races"
    mogi_word = "mogi" if result.mogis_deleted == 1 else "mogis"
    return "\n".join(
        [
            "Your mogi data has been reset.",
            f"Deleted {result.mogis_deleted} {mogi_word} and {result.races_deleted} {race_word}.",
        ]
    )


def format_track_stats(stats: list[TrackStatsRow]) -> str:
    lines = ["Track Stats"]
    lines.extend(format_track_stats_lines(stats))

    return "\n".join(lines)


def format_track_stats_lines(stats: list[TrackStatsRow]) -> list[str]:
    if not stats:
        return []

    track_width = max(len("Track"), max(len(item.track_abbr) for item in stats))
    avg_width = max(len("Avg"), 5)
    count_width = max(len("Count"), max(len(str(item.races)) for item in stats))
    best_width = max(len("Best"), max(len(str(item.best_placement)) for item in stats))
    worst_width = max(len("Worst"), max(len(str(item.worst_placement)) for item in stats))

    header = (
        f"{'Track':<{track_width}} | {'Avg':>{avg_width}} | {'Count':>{count_width}} | "
        f"{'Best':>{best_width}} | {'Worst':>{worst_width}}"
    )
    lines: list[str] = [header, "-" * len(header)]

    for item in stats:
        lines.append(
            f"{item.track_abbr:<{track_width}} | {item.average_placement:>{avg_width}.2f} | "
            f"{item.races:>{count_width}} | {item.best_placement:>{best_width}} | "
            f"{item.worst_placement:>{worst_width}}"
        )

    return lines


def format_track_stats_lines_plaintext(stats: list[TrackStatsRow]) -> list[str]:
    lines: list[str] = []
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

    return lines


def format_mogi_stats(stats: list[MogiStatsRow]) -> str:
    lines = ["Mogi Stats (Completed Mogis)"]
    lines.extend(format_mogi_stats_lines(stats))

    return "\n".join(lines)


def format_mogi_stats_lines(stats: list[MogiStatsRow]) -> list[str]:
    if not stats:
        return []

    mogi_width = max(len("Mogi"), max(len(str(item.mogi_id)) for item in stats))
    avg_width = max(len("Avg"), 5)
    best_width = max(len("Best"), max(len(str(item.best_placement)) for item in stats))
    worst_width = max(len("Worst"), max(len(str(item.worst_placement)) for item in stats))

    header = (
        f"{'Mogi':>{mogi_width}} | {'Avg':>{avg_width}} | "
        f"{'Best':>{best_width}} | {'Worst':>{worst_width}}"
    )
    lines: list[str] = [header, "-" * len(header)]

    for item in stats:
        lines.append(
            f"{item.mogi_id:>{mogi_width}} | {item.average_placement:>{avg_width}.2f} | "
            f"{item.best_placement:>{best_width}} | {item.worst_placement:>{worst_width}}"
        )

    return lines


def format_mogi_stats_lines_plaintext(stats: list[MogiStatsRow]) -> list[str]:
    lines: list[str] = []
    for item in stats:
        lines.append(
            "#{mogi_id} | Avg: {avg:.2f} | Best: {best} | Worst: {worst}".format(
                mogi_id=item.mogi_id,
                avg=item.average_placement,
                best=item.best_placement,
                worst=item.worst_placement,
            )
        )

    return lines


def paginate_lines(title: str, lines: list[str], max_chars: int = MAX_MESSAGE_CHARS) -> list[str]:
    if not lines:
        return [title]

    pages: list[str] = []
    current = title

    for line in lines:
        candidate = f"{current}\n{line}"
        if len(candidate) <= max_chars:
            current = candidate
            continue

        pages.append(current)
        current = f"{title}\n{line}"

    pages.append(current)
    return pages


def paginate_codeblock_lines(
    title: str,
    lines: list[str],
    max_chars: int = MAX_MESSAGE_CHARS,
) -> list[str]:
    if not lines:
        return [title]

    overhead = len(f"{title}\n```text\n\n```")
    body_limit = max(1, max_chars - overhead)

    pages: list[str] = []
    current_lines: list[str] = []
    current_len = 0

    for line in lines:
        line_len = len(line) if not current_lines else len(line) + 1
        if current_len + line_len <= body_limit:
            current_lines.append(line)
            current_len += line_len
            continue

        pages.append(f"{title}\n```text\n" + "\n".join(current_lines) + "\n```")
        current_lines = [line]
        current_len = len(line)

    pages.append(f"{title}\n```text\n" + "\n".join(current_lines) + "\n```")
    return pages


async def send_paginated_interaction(
    interaction: discord.Interaction,
    pages: list[str],
    ephemeral: bool = False,
) -> None:
    await interaction.response.send_message(pages[0], ephemeral=ephemeral)
    for page in pages[1:]:
        await interaction.followup.send(page, ephemeral=ephemeral)


def build_help_embeds() -> list[discord.Embed]:
    pages = chunk_help_commands(HELP_COMMANDS, HELP_PAGE_SIZE)
    embeds: list[discord.Embed] = []

    for index, page in enumerate(pages, start=1):
        embed = discord.Embed(
            title="Mogi Tracker Help",
            description="Commands, usage, and quick use-cases.",
            color=discord.Color.blue(),
        )
        for item in page:
            embed.add_field(
                name=item.name,
                value=(
                    f"Usage: `{item.usage}`\n"
                    f"Use-case: {item.use_case}"
                ),
                inline=False,
            )

        embed.set_footer(text=f"Page {index}/{len(pages)}")
        embeds.append(embed)

    return embeds


def chunk_help_commands(
    commands: list[HelpCommandInfo],
    page_size: int,
) -> list[list[HelpCommandInfo]]:
    if page_size <= 0:
        raise ValueError("page_size must be greater than 0")
    return [commands[i : i + page_size] for i in range(0, len(commands), page_size)]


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

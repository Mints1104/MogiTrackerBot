"""The Discord bot: slash commands, typed race entries like "FO 3", and everything it replies with.

From top to bottom: settings and texts, buttons and menus, reading track names, the bot itself (`MogiTrackerBot`), then
functions that turn stats into messages. The data is in `mogi_tracker/database.py`.

New to the code? Start with CODE_GUIDE.md."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from functools import lru_cache
import io
import logging
import re
import sys
from typing import Final, Literal, Optional, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from aiohttp import web
import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

from mogi_tracker.admin import AdminSource, UserName
from mogi_tracker.auto_races import AUTO_RACE, AutoRace
from mogi_tracker.charts import render_mogi_history_chart, render_track_history_chart
from mogi_tracker.config import OverlaySettings, load_settings
from mogi_tracker.database import (
    ActiveMogi,
    AutoRaceResult,
    Database,
    MAX_MOGI_RACES,
    ROUTE_KIND,
    STATUS_ACTIVE,
    STATUS_CANCELLED,
    STATUS_COMPLETED,
    STATUS_DELETED,
    STATUS_PARTIAL,
    TRACK_KIND,
    TRACK_NAMES,
    TRACK_SEED,
    MogiStatsRow,
    MogiSummary,
    RaceEntry,
    ResetUserDataResult,
    TrackHistoryPoint,
    TrackStatsRow,
    route_full_name,
)
from mogi_tracker.errors import save_error
from mogi_tracker.leaderboard import (
    LEADERBOARD_DAYS,
    MIN_COMPARE_RACES,
    MIN_LEADERBOARD_MOGIS,
    PlayerSummary,
    Standing,
    TrackGap,
    compare_tracks,
    enough_mogis,
    rank_players,
    summarise_player,
)
from mogi_tracker.overlay import customise_url, overlay_url, start_overlay_server
from mogi_tracker.points import placement_points, total_points
from mogi_tracker.practice import (
    MIN_PRACTICE_RACES,
    PRACTICE_DAYS,
    Practice,
    find_practice_tracks,
    practice_since,
)
from mogi_tracker.recap import build_recap, render_recap_card
from mogi_tracker.suggestions import suggest_tracks
from mogi_tracker.routes import (
    ROUTE_SEPARATOR,
    ROUTES,
    destinations_from,
    is_valid_route,
    route_abbr,
    split_route,
)

# Phones type ’ for an apostrophe. A full stop only counts in "Mario Bros. Circuit", so other sentences stay chat.
ENTRY_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^([A-Za-z](?:[A-Za-z0-9'’?\-=>→ ]|(?<=[Bb][Rr][Oo][Ss])\.){1,80})\s+(\d{1,2})$"
)
DELETE_RACE_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^delete\s+race\s+(\d{1,2})$",
    flags=re.IGNORECASE,
)
# "edit 5 3", "edit race 5 3", or with a new course: "edit 5 FO 3".
EDIT_RACE_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^edit\s+(?:race\s+)?(\d{1,2})\s+(?:(.+?)\s+)?(\d{1,2})$",
    flags=re.IGNORECASE,
)
# Slash-command parameter types, so Discord shows a 12/24 picker and rejects out-of-range numbers
# before the command runs. Placement can't go above 24; commands still check it against the
# mogi's own gamemode.
Gamemode = Literal[12, 24]
Placement = app_commands.Range[int, 1, 24]
RaceNumber = app_commands.Range[int, 1, MAX_MOGI_RACES]
HELP_PAGE_SIZE: Final[int] = 4
MOGI_STATS_PAGE_SIZE: Final[int] = 30
# Rows per /track_stats page. The longest route rows run ~60 chars, so 50 stay well under the
# 4096-char embed description limit (there are 202 routes).
TRACK_STATS_PAGE_SIZE: Final[int] = 50
AUTOCOMPLETE_LIMIT: Final[int] = 25
# Every track and route as (abbreviation, full name), built once rather than on each autocomplete keystroke.
ALL_COURSES: Final[list[tuple[str, str]]] = list(TRACK_SEED) + [
    (route_abbr(origin, destination), route_full_name(origin, destination))
    for origin, destination in ROUTES
]
# Discord caps a select menu at 25 options, so /view_mogi lists mogis 25 at a time.
MOGI_PICKER_PAGE_SIZE: Final[int] = 25
MOGI_STATUS_LABELS: Final[dict[str, str]] = {
    STATUS_ACTIVE: "In progress",
    STATUS_COMPLETED: "Completed",
    STATUS_PARTIAL: "Stopped early",
    STATUS_CANCELLED: "Cancelled",
}
RECENT_RACES_WINDOW: Final[int] = 10
RECENT_MOGIS_WINDOW: Final[int] = 10
PROFILE_RECENT_MOGIS: Final[int] = 5
PROFILE_TRACKS_SHOWN: Final[int] = 5
PROFILE_MIN_TRACK_RACES: Final[int] = 3
PRACTICE_TRACKS_SHOWN: Final[int] = 3
LEADERBOARD_SHOWN: Final[int] = 10
COMPARE_RECENT_MOGIS: Final[int] = 5
COMPARE_TRACKS_SHOWN: Final[int] = 5
# Names head the columns of /compare's tables, which have to fit a phone screen.
COMPARE_NAME_LENGTH: Final[int] = 10
# Discord's limit on user IDs in one member lookup.
MEMBER_LOOKUP_SIZE: Final[int] = 100
# /compare has to answer within Discord's 3 seconds.
COMPARE_LOOKUP_SECONDS: Final[float] = 1.5
# How long after a mogi ends that typing a fix for one of its races gets a reply saying how to make it.
FIX_FINISHED_MOGI_TIME: Final[timedelta] = timedelta(minutes=10)
# The most races auto mode posts for one user in an hour. Real mogis are far below it, even after an outage. Races above it are
# still saved.
MAX_AUTO_POSTS_PER_HOUR: Final[int] = 40
# How long posting a race waits for the bot to connect to Discord, as the web server starts first.
AUTO_POST_READY_SECONDS: Final[float] = 20
# Stored as the mogi's guild_id when it is started from a DM; stats are per user, not per guild.
DM_GUILD_ID: Final[int] = 0
# Typed messages in command_usage. Slash commands are stored by their own name, which never has a ":".
TYPED_RACE: Final[str] = "typed:race"
TYPED_EDIT_RACE: Final[str] = "typed:edit race"
TYPED_DELETE_RACE: Final[str] = "typed:delete race"
# How long button views stay usable. The /mogi_stop Undo button also enforces it after a restart.
BUTTON_TIMEOUT_SECONDS: Final[int] = 300
# Longer than any track or route name.
MAX_SHOWN_COURSE_LENGTH: Final[int] = 100
ERROR_NOTICE: Final[str] = "Something went wrong running that. Please try again."
TYPED_ERROR_NOTICE: Final[str] = "Something went wrong, so nothing was saved or changed. Please type it again."
NOT_YOUR_BUTTONS_MESSAGE: Final[str] = "Only the user who ran this command can use these buttons."
NO_ACTIVE_MOGI_MESSAGE: Final[str] = "You have no active mogi. Start one with `/mogi_start`."
# How often the custom status counts are recounted. The presence is only resent when the text
# changes, so this stays well inside Discord's gateway rate limits.
STATUS_REFRESH_MINUTES: Final[int] = 1
# Temporary: tells users whose overlay link predates the move to overlay.mogitracker.com about the
# customise page, once, on their first /mogi_start from OVERLAY_NOTICE_SINCE. Once this has run its
# course, remove these constants, `overlay_customise_notice` and its use in /mogi_start, the two Database methods it uses
# (`had_overlay_link_before`, `count_mogis_started_since`), and tests/test_overlay_notices.py.
OVERLAY_MOVED_AT: Final[str] = "2026-12-08T12:46:35+00:00"
OVERLAY_NOTICE_SINCE: Final[str] = "2026-12-08T13:30:00+00:00"
OVERLAY_CUSTOMISE_NOTICE: Final[str] = (
    "**New:** you can now customise your stream overlay! Run `/overlay` to change how it looks and get your new link."
)
# Temporary (added 2026-12-22): tells everyone about the web dashboard once, on a /mogi_start. Once it has run its
# course, remove this, `dashboard_notice` and its use in /mogi_start.
DASHBOARD_NOTICE: Final[str] = (
    "**New:** see all your stats on the [web dashboard](<{url}>)! Log in with Discord for your scores, best and "
    "worst tracks, and to fix or delete old mogis."
)
# Notices shown once per person, as stored in seen_notices.
SEEN_DASHBOARD: Final[str] = "dashboard"
SEEN_LEADERBOARD: Final[str] = "leaderboard"
# A new name, so people who were sent the first version (as "auto mode") get this one too.
SEEN_AUTO_MODE: Final[str] = "auto mode 2"

# Auto mode. All of this only shows once it's public (`auto_mode_on`).
AUTO_MODE_GUIDE_URL: Final[str] = "https://mogitracker.com/docs/#auto-mode"
AUTO_MODE_MESSAGE: Final[str] = (
    "**Auto mode adds your races for you.** It watches your game through OBS and reads the track and your place.\n\n"
    "You need OBS showing your game in English, and Chrome, Edge or Firefox on the same PC."
)
AUTO_MODE_OVERLAY_LINE: Final[str] = (
    "**Auto mode** tracks your races automatically through OBS, and can show live team scores on your overlay. "
    "Set it up with `/auto_mode`."
)
# Sent once per person, after a mogi's last race.
AUTO_MODE_NOTICE: Final[str] = (
    "> **New: Auto mode.** Tracks your races automatically through OBS. In team mogis, it can show live team scores "
    "on your stream overlay too! Use `/auto_mode` to set it up."
)

T = TypeVar("T")


@dataclass(frozen=True)
class HelpCommandInfo:
    """One entry in /help."""

    name: str
    usage: str
    use_case: str


HELP_COMMANDS: list[HelpCommandInfo] = [
    HelpCommandInfo(
        name="mogi_start",
        usage="/mogi_start gamemode:<12|24>",
        use_case="Starts tracking a new mogi. Works in servers and in DMs with the bot.",
    ),
    HelpCommandInfo(
        name="mogi_stop",
        usage="/mogi_stop",
        use_case="Ends your mogi. Under 12 races, it only counts toward your track stats. Buttons let you undo or delete it.",
    ),
    HelpCommandInfo(
        name="race",
        usage="/race track:<track|route> placement:<p>",
        use_case="Adds a race to your current mogi. Use it wherever typing a race gets no reply.",
    ),
    HelpCommandInfo(
        name="delete_race",
        usage="/delete_race race_number:<n>",
        use_case="Removes a race from your current mogi. Later races move up a number.",
    ),
    HelpCommandInfo(
        name="edit_race",
        usage="/edit_race race_number:<n> placement:<p> [track:<track|route>] [mogi_id:<id>]",
        use_case="Fixes a race's placement, and its track if you give one. To fix an earlier mogi, pick it in mogi_id.",
    ),
    HelpCommandInfo(
        name="delete_mogi",
        usage="/delete_mogi mogi:<pick from list>",
        use_case="Deletes one of your finished mogis.",
    ),
    HelpCommandInfo(
        name="delete_all_mogis",
        usage="/delete_all_mogis",
        use_case="Permanently deletes ALL your mogis and races, after asking you to confirm. To end your current mogi, use /mogi_stop instead.",
    ),
    HelpCommandInfo(
        name="view_mogi",
        usage="/view_mogi [mogi_id:<id>]",
        use_case="Pick one of your mogis from a list to see its races, points, and best and worst finish. Completed ones have a Recap card button.",
    ),
    HelpCommandInfo(
        name="track_stats",
        usage="/track_stats gamemode:<12|24>",
        use_case="Your average, best and worst placement on each track, by month or all time. Buttons switch between tracks and routes.",
    ),
    HelpCommandInfo(
        name="track_history",
        usage="/track_history track:<track|route> gamemode:<12|24>",
        use_case="A graph of your placements on one track or route over time.",
    ),
    HelpCommandInfo(
        name="mogi_stats",
        usage="/mogi_stats gamemode:<12|24>",
        use_case="Your points and placements in each completed mogi, starting with the latest.",
    ),
    HelpCommandInfo(
        name="mogi_history",
        usage="/mogi_history gamemode:<12|24>",
        use_case="A graph of your points per mogi over time.",
    ),
    HelpCommandInfo(
        name="profile",
        usage="/profile gamemode:<12|24>",
        use_case="A summary of your completed mogis: average points, best mogi, recent results, and your best and worst tracks.",
    ),
    HelpCommandInfo(
        name="practice",
        usage="/practice gamemode:<12|24>",
        use_case="The tracks costing you the most points over the last 60 days, based on how often you race them and how far below your average you score.",
    ),
    HelpCommandInfo(
        name="leaderboard",
        usage="/leaderboard gamemode:<12|24>",
        use_case="The best average scores over the last 30 days, in this server, or globally in DMs. Press Join to be on it. You need 5 completed mogis in that time to be ranked.",
    ),
    HelpCommandInfo(
        name="compare",
        usage="/compare player:<pick from list> gamemode:<12|24>",
        use_case="Your stats side by side with someone else's. You both need to have joined the /leaderboard where you use it.",
    ),
    HelpCommandInfo(
        name="overlay",
        usage="/overlay [new_link:<true|false>]",
        use_case="Your private link to a live OBS overlay of your current mogi, plus a page to change how it looks.",
    ),
    HelpCommandInfo(
        name="timezone",
        usage="/timezone [zone:<name>]",
        use_case="Sets your timezone, so /track_stats months start at your midnight. Leave it out to see your current one (UTC by default).",
    ),
    HelpCommandInfo(
        name="race entry",
        usage="<track> <placement>  e.g.  rMC 3",
        use_case="Type this in chat to add a race to your current mogi. Works in servers with the bot and in DMs; elsewhere, use /race.",
    ),
    HelpCommandInfo(
        name="route entry",
        usage="<start> -> <end> <placement>  e.g.  WS -> rKTB 3",
        use_case="Adds a route (connector) race. 'to', '>' or '→' also work, e.g. Whistlestop Summit to Koopa Troopa Beach 3.",
    ),
    HelpCommandInfo(
        name="delete race",
        usage="delete race <number>  e.g.  delete race 5",
        use_case="Type this in chat to remove a race from your current mogi.",
    ),
    HelpCommandInfo(
        name="edit race",
        usage="edit <race> <placement>  e.g.  edit 5 3  or  edit 5 FO 3",
        use_case="Type this in chat to fix a race in your current mogi. Name a track to change it too.",
    ),
]

AUTO_MODE_HELP: Final[HelpCommandInfo] = HelpCommandInfo(
    name="auto_mode",
    usage="/auto_mode",
    use_case="Adds your races for you by watching your game through OBS. "
    "Needs Chrome, Edge or Firefox, and the game in English.",
)


# --- Buttons and menus ---

class AuthorOnlyView(discord.ui.View):
    """Buttons only the command's author can use, greyed out once the view times out."""

    def __init__(self, author_id: int) -> None:
        super().__init__(timeout=BUTTON_TIMEOUT_SECONDS)
        self.author_id = author_id
        # The latest interaction on this message. Its token lets on_timeout edit the message even
        # where the bot can't see the channel (user installs) or the reply is ephemeral.
        self.last_interaction: discord.Interaction | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        """Discord calls this before every click. Returning False ignores it."""
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(NOT_YOUR_BUTTONS_MESSAGE, ephemeral=True)
            return False
        self.last_interaction = interaction
        return True

    async def on_timeout(self) -> None:
        """Grey out the buttons once nobody has used them for BUTTON_TIMEOUT_SECONDS."""
        for item in self.children:
            if isinstance(item, discord.ui.DynamicItem):
                item = item.item
            if isinstance(item, (discord.ui.Button, discord.ui.Select)):
                item.disabled = True
        if self.last_interaction is None:
            return
        try:
            await self.last_interaction.edit_original_response(view=self)
        except discord.HTTPException:
            # The message was deleted, or the interaction token expired.
            pass

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        item: discord.ui.Item,
    ) -> None:
        logging.error("Button %s failed in %s", item, type(self).__name__, exc_info=error)
        label = getattr(item, "label", None) or "menu"
        save_error(interaction.client.db, f"button: {label} ({type(self).__name__})", error, interaction.user.id)
        await send_error_notice(interaction)


class DeleteAllMogisView(AuthorOnlyView):
    """/delete_all_mogis: nothing is deleted until the user clicks "Delete everything"."""

    def __init__(self, db: Database, author_id: int) -> None:
        super().__init__(author_id)
        self.db = db

    @discord.ui.button(label="Delete everything", style=discord.ButtonStyle.danger)
    async def delete_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        result = self.db.reset_user_data(self.author_id)
        self.stop()
        await interaction.response.edit_message(
            content=format_delete_all_confirmation(result), view=None
        )

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        self.stop()
        await interaction.response.edit_message(
            content="Cancelled. Nothing was deleted.", view=None
        )


class UndoMogiStopButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"undo-stop:(?P<user_id>[0-9]+):(?P<mogi_id>[0-9]+)",
):
    """/mogi_stop's Undo button. The user and mogi are in its custom_id and the bot registers this
    class at startup, so a click still works after a restart (an ordinary view is lost)."""

    def __init__(self, user_id: int, mogi_id: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="Undo",
                style=discord.ButtonStyle.primary,
                custom_id=f"undo-stop:{user_id}:{mogi_id}",
            )
        )
        self.user_id = user_id
        self.mogi_id = mogi_id

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ) -> UndoMogiStopButton:
        return cls(int(match["user_id"]), int(match["mogi_id"]))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(NOT_YOUR_BUTTONS_MESSAGE, ephemeral=True)
            return False
        return True

    async def callback(self, interaction: discord.Interaction) -> None:
        # discord.py only logs errors from these buttons, so reply here like the other views do.
        try:
            await interaction.client.undo_mogi_stop(interaction, self.user_id, self.mogi_id)
        except Exception as error:
            logging.exception("Undo failed for mogi #%s", self.mogi_id)
            interaction.client.button_failed("undo stop", error, interaction.user.id)
            await send_error_notice(interaction)


class DeleteStoppedMogiButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"delete-stopped:(?P<user_id>[0-9]+):(?P<mogi_id>[0-9]+)",
):
    """/mogi_stop's Delete button, for leaving a mogi stopped early out of track stats too. Works
    after a restart, like UndoMogiStopButton."""

    def __init__(self, user_id: int, mogi_id: int) -> None:
        super().__init__(
            discord.ui.Button(
                label="Delete",
                style=discord.ButtonStyle.danger,
                custom_id=f"delete-stopped:{user_id}:{mogi_id}",
            )
        )
        self.user_id = user_id
        self.mogi_id = mogi_id

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ) -> DeleteStoppedMogiButton:
        return cls(int(match["user_id"]), int(match["mogi_id"]))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(NOT_YOUR_BUTTONS_MESSAGE, ephemeral=True)
            return False
        return True

    async def callback(self, interaction: discord.Interaction) -> None:
        try:
            await interaction.client.delete_stopped_mogi(interaction, self.user_id, self.mogi_id)
        except Exception as error:
            logging.exception("Delete failed for stopped mogi #%s", self.mogi_id)
            interaction.client.button_failed("delete stopped", error, interaction.user.id)
            await send_error_notice(interaction)


class MogiStopView(AuthorOnlyView):
    """Holds /mogi_stop's Undo button, and Delete if the mogi has races, so they grey out after
    BUTTON_TIMEOUT_SECONDS. The buttons handle their own clicks, which also works once a restart
    has lost this view."""

    def __init__(
        self, author_id: int, mogi_id: int, views: dict[int, MogiStopView], can_delete: bool
    ) -> None:
        super().__init__(author_id)
        self.mogi_id = mogi_id
        # The bot's open views by mogi ID, so a successful click can stop this one: otherwise its
        # timeout would put greyed buttons back on the "resumed" or "deleted" message.
        self.views = views
        views[mogi_id] = self
        self.add_item(UndoMogiStopButton(author_id, mogi_id))
        if can_delete:
            self.add_item(DeleteStoppedMogiButton(author_id, mogi_id))

    async def on_timeout(self) -> None:
        self.views.pop(self.mogi_id, None)
        await super().on_timeout()


class LeaderboardView(discord.ui.View):
    """/leaderboard's Join and Leave buttons. Unlike other views, anyone can use them, and they never time
    out: setup_hook registers one view per gamemode, which also handles messages from before a restart.

    With `joined`, only the button that person needs is shown. That's for DMs with the bot; elsewhere other
    people can see the message too."""

    def __init__(self, gamemode: int, joined: bool | None = None) -> None:
        super().__init__(timeout=None)
        self.gamemode = gamemode
        join = discord.ui.Button(
            label="Join", style=discord.ButtonStyle.blurple, custom_id=f"leaderboard-join:{gamemode}"
        )
        join.callback = self.on_join
        leave = discord.ui.Button(
            label="Leave", style=discord.ButtonStyle.secondary, custom_id=f"leaderboard-leave:{gamemode}"
        )
        leave.callback = self.on_leave
        if joined is not True:
            self.add_item(join)
        if joined is not False:
            self.add_item(leave)

    async def on_join(self, interaction: discord.Interaction) -> None:
        await interaction.client.change_leaderboard_membership(interaction, self.gamemode, joining=True)

    async def on_leave(self, interaction: discord.Interaction) -> None:
        await interaction.client.change_leaderboard_membership(interaction, self.gamemode, joining=False)

    async def on_error(
        self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item
    ) -> None:
        logging.error("Leaderboard button %s failed", item, exc_info=error)
        interaction.client.button_failed(f"{item.label.lower()} leaderboard", error, interaction.user.id)
        await send_error_notice(interaction)


class LeaderboardPromptView(discord.ui.View):
    """The Join button under someone's "mogi saved" message, shown once per person. Works for anyone, and after
    a restart, like LeaderboardView."""

    def __init__(self, gamemode: int) -> None:
        super().__init__(timeout=None)
        self.gamemode = gamemode
        join = discord.ui.Button(
            label="Join leaderboard", style=discord.ButtonStyle.blurple, custom_id=f"leaderboard-prompt:{gamemode}"
        )
        join.callback = self.on_join
        self.add_item(join)

    async def on_join(self, interaction: discord.Interaction) -> None:
        await interaction.client.join_from_prompt(interaction, self.gamemode)

    async def on_error(
        self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item
    ) -> None:
        logging.error("Leaderboard prompt button failed", exc_info=error)
        interaction.client.button_failed("join leaderboard", error, interaction.user.id)
        await send_error_notice(interaction)


class EmbedPaginationView(AuthorOnlyView):
    """First, previous, next and last buttons for a list of ready-made pages, used by /help and /mogi_stats."""

    def __init__(
        self,
        pages: list[discord.Embed],
        author_id: int,
        start_index: int = 0,
    ) -> None:
        super().__init__(author_id)
        self.pages = pages
        self.page_index = start_index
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

    async def _show_page(self, interaction: discord.Interaction, index: int) -> None:
        self.page_index = max(0, min(len(self.pages) - 1, index))
        self._update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.page_index], view=self)

    @discord.ui.button(label="<<", style=discord.ButtonStyle.blurple)
    async def first_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        await self._show_page(interaction, 0)

    @discord.ui.button(label="<", style=discord.ButtonStyle.secondary)
    async def prev_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        await self._show_page(interaction, self.page_index - 1)

    @discord.ui.button(label="1/1", style=discord.ButtonStyle.secondary, disabled=True)
    async def page_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        await interaction.response.defer()

    @discord.ui.button(label=">", style=discord.ButtonStyle.secondary)
    async def next_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        await self._show_page(interaction, self.page_index + 1)

    @discord.ui.button(label=">>", style=discord.ButtonStyle.blurple)
    async def last_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        await self._show_page(interaction, len(self.pages) - 1)


class MogiPickerView(AuthorOnlyView):
    """/view_mogi: a select menu of the user's mogis, 25 per page, that opens one mogi's summary.

    The summary has a "Back to list" button, so the same message switches between the two screens.
    """

    def __init__(
        self,
        db: Database,
        author_id: int,
        mogis: list[MogiSummary],
        tz: tzinfo = timezone.utc,
    ) -> None:
        super().__init__(author_id)
        self.db = db
        self.tz = tz
        self.page_index = 0
        self.selected: MogiSummary | None = None
        self.set_mogis(mogis)

        self.select = discord.ui.Select(placeholder="Choose a mogi…")
        self.select.callback = self.on_select
        self.newer_button = discord.ui.Button(label="◀ Newer", style=discord.ButtonStyle.secondary)
        self.newer_button.callback = self.on_newer
        self.older_button = discord.ui.Button(label="Older ▶", style=discord.ButtonStyle.secondary)
        self.older_button.callback = self.on_older
        self.back_button = discord.ui.Button(label="◀ Back to list", style=discord.ButtonStyle.secondary)
        self.back_button.callback = self.on_back
        self.recap_button = discord.ui.Button(label="Recap card", style=discord.ButtonStyle.blurple)
        self.recap_button.callback = self.on_recap
        self.show_list()

    def set_mogis(self, mogis: list[MogiSummary]) -> None:
        self.mogis = mogis
        self.pages = chunk_items(mogis, MOGI_PICKER_PAGE_SIZE)
        self.page_index = min(self.page_index, max(0, len(self.pages) - 1))

    def reload(self) -> None:
        """Re-read the user's mogis, so races edited or mogis deleted while the menu is open show up."""
        self.set_mogis(self.db.list_mogi_summaries_for_user(self.author_id))

    def show_list(self) -> None:
        """Switch to the list. Only changes the buttons and menu: `build_embed` makes the text."""
        self.selected = None
        self.clear_items()
        if not self.mogis:
            return
        self.select.options = [
            discord.SelectOption(
                label=format_mogi_option_label(mogi),
                description=format_mogi_option_description(mogi, self.tz),
                value=str(mogi.mogi_id),
            )
            for mogi in self.pages[self.page_index]
        ]
        self.add_item(self.select)
        if len(self.pages) > 1:
            self.newer_button.disabled = self.page_index == 0
            self.older_button.disabled = self.page_index == len(self.pages) - 1
            self.add_item(self.newer_button)
            self.add_item(self.older_button)

    def show_mogi(self, mogi: MogiSummary) -> None:
        """Switch to one mogi, with its Back button."""
        self.selected = mogi
        # "Back to list" returns to the page this mogi is on, also when it was opened by mogi_id.
        self.page_index = self.mogis.index(mogi) // MOGI_PICKER_PAGE_SIZE
        self.clear_items()
        self.add_item(self.back_button)
        if mogi.status == STATUS_COMPLETED:
            self.add_item(self.recap_button)

    def build_embed(self) -> discord.Embed:
        """The text for whichever screen is showing."""
        if self.selected is not None:
            return build_mogi_summary_embed(self.selected, self.db.list_entries(self.selected.mogi_id))
        total = len(self.mogis)
        if total == 0:
            return discord.Embed(
                title="No mogis left to view",
                description="Start one with `/mogi_start`.",
                color=discord.Color.blurple(),
            )
        description = f"{plural(total, 'mogi')} tracked."
        if len(self.pages) > 1:
            first = self.page_index * MOGI_PICKER_PAGE_SIZE + 1
            last = first + len(self.pages[self.page_index]) - 1
            description = f"{plural(total, 'mogi')} tracked · showing {first}–{last}, newest first."
        return discord.Embed(
            title="Pick a mogi to view",
            description=description,
            color=discord.Color.blurple(),
        )

    async def _redraw(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def on_select(self, interaction: discord.Interaction) -> None:
        mogi_id = int(self.select.values[0])
        self.reload()
        mogi = next((item for item in self.mogis if item.mogi_id == mogi_id), None)
        if mogi is None:
            self.show_list()
            await self._redraw(interaction)
            await interaction.followup.send(
                f"Mogi #{mogi_id} has been deleted, so it's no longer in the list.", ephemeral=True
            )
            return
        self.show_mogi(mogi)
        await self._redraw(interaction)

    async def on_newer(self, interaction: discord.Interaction) -> None:
        self.reload()
        self.page_index = max(0, self.page_index - 1)
        self.show_list()
        await self._redraw(interaction)

    async def on_older(self, interaction: discord.Interaction) -> None:
        self.reload()
        self.page_index = min(len(self.pages) - 1, self.page_index + 1)
        self.show_list()
        await self._redraw(interaction)

    async def on_back(self, interaction: discord.Interaction) -> None:
        self.reload()
        self.show_list()
        await self._redraw(interaction)

    async def on_recap(self, interaction: discord.Interaction) -> None:
        mogi_id = self.selected.mogi_id
        await interaction.response.defer()
        card = await recap_file(self.db, interaction.user, mogi_id, self.tz)
        if card is None:
            await interaction.followup.send(f"I couldn't make a recap card for mogi #{mogi_id}.", ephemeral=True)
            return
        await interaction.followup.send(file=card)


# --- Helpers: pictures, dates and timezones ---

async def recap_file(
    db: Database, user: discord.User | discord.Member, mogi_id: int, tz: tzinfo
) -> discord.File | None:
    """The recap card for one of the user's completed mogis. None if it isn't one, or drawing it failed."""
    try:
        recap = build_recap(db, user.id, mogi_id, tz)
        if recap is None:
            return None
        png = await asyncio.to_thread(render_recap_card, recap, [user.display_name, user.name])
    except Exception as error:
        logging.exception("Could not make the recap card for mogi %s", mogi_id)
        save_error(db, "recap card", error, user.id)
        return None
    return discord.File(io.BytesIO(png), filename=f"mogi_{mogi_id}.png")


async def send_error_notice(interaction: discord.Interaction) -> None:
    try:
        if interaction.response.is_done():
            await interaction.followup.send(ERROR_NOTICE, ephemeral=True)
        else:
            await interaction.response.send_message(ERROR_NOTICE, ephemeral=True)
    except discord.HTTPException:
        logging.exception("Could not tell the user their interaction failed")


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def current_month_key(tz: tzinfo = timezone.utc) -> str:
    return datetime.now(tz).strftime("%Y-%m")


@lru_cache(maxsize=1)
def timezone_names() -> tuple[str, ...]:
    return tuple(sorted(available_timezones()))


def find_timezone(name: str) -> str | None:
    """The canonical IANA name matching name (ignoring case, spaces for underscores), if any."""
    wanted = name.strip().replace(" ", "_").lower()
    return next((zone for zone in timezone_names() if zone.lower() == wanted), None)


def match_timezones(query: str, limit: int = AUTOCOMPLETE_LIMIT) -> list[str]:
    needle = query.strip().replace(" ", "_").lower()
    matches = [zone for zone in timezone_names() if needle in zone.lower()]
    # Prefer zones whose city (the last part) starts with the query, e.g. "lon" -> Europe/London.
    matches.sort(key=lambda zone: not zone.lower().rsplit("/", 1)[-1].startswith(needle))
    return matches[:limit]


async def timezone_autocomplete(
    interaction: discord.Interaction,
    current: str,
) -> list[app_commands.Choice[str]]:
    return [app_commands.Choice(name=zone, value=zone) for zone in match_timezones(current)]


def format_month_label(month: str) -> str:
    return datetime.strptime(month, "%Y-%m").strftime("%B %Y")


def resolve_default_month_index(months: list[str], current_month: str) -> int:
    if current_month in months:
        return months.index(current_month)
    return len(months) - 1


# --- Reading a track or route ---

class CourseError(ValueError):
    """A track or route that can't be used. The message is what the user sees."""

    pass


class UnknownCourseError(CourseError):
    """Nothing in the text names a known track, so a typed message is probably just chat."""

    def __init__(self, raw: str) -> None:
        self.raw = raw.strip()
        super().__init__(unknown_track_message(self.raw))


def format_track_option(abbr: str) -> str:
    return f"**{abbr}** ({TRACK_NAMES[abbr]})"


def unknown_track_message(raw: str) -> str:
    """Says the track is unknown, with the closest matches if there are any."""
    raw = raw.strip()
    # Repeating very long text would go over Discord's 2,000 character limit, so the reply would fail.
    if len(raw) > MAX_SHOWN_COURSE_LENGTH:
        raw = raw[:MAX_SHOWN_COURSE_LENGTH] + "…"
    suggestions = suggest_tracks(raw)
    if suggestions:
        options = [format_track_option(abbr) for abbr in suggestions]
        if len(options) > 1:
            options = [", ".join(options[:-1]) + " or " + options[-1]]
        return f"Unknown track '{raw}'. Did you mean {options[0]}?"
    return (
        f"Unknown track '{raw}'. Use an abbreviation (e.g. rWS), a full name "
        "(e.g. Wario Stadium), or a route (e.g. WS -> rKTB)."
    )


def typed_unknown_track_reply(error: UnknownCourseError, raw_course: str, placement: int) -> str | None:
    """Reply to a typed entry that names no track, or None to stay quiet: only a close match is
    worth answering, since the text is usually just chat."""
    suggestions = suggest_tracks(error.raw, strong_only=True)
    if not suggestions:
        return None
    abbr = suggestions[0]
    reply = f"Unknown track '{error.raw}'. Did you mean {format_track_option(abbr)}?"
    # Only a single track can be resent as-is; for a route, the other side is unknown too.
    if split_route(raw_course) is None:
        reply += f" Send `{abbr} {placement}`."
    return reply


def resolve_single_track(db: Database, raw: str) -> tuple[str, str]:
    """A track's abbreviation and full name. Raises UnknownCourseError if there's no such track."""
    resolved = db.resolve_track(raw)
    if resolved is None:
        raise UnknownCourseError(raw)
    return resolved


def resolve_course(db: Database, raw: str) -> tuple[str, str]:
    """What the user typed as an (abbreviation, full name), for a track or a route like "WS -> rKTB".
    Raises CourseError, with a message for the user, if there's no such track or route."""
    # Long runs of spaces make split_route's pattern slow.
    raw = " ".join(raw.split())
    route = split_route(raw)
    if route is None:
        return resolve_single_track(db, raw)

    origin_match = db.resolve_track(route[0])
    destination_match = db.resolve_track(route[1])
    if origin_match is None and destination_match is None:
        raise UnknownCourseError(route[0])
    # One side is a real track, so this was meant as a route: report the typo.
    if origin_match is None:
        raise CourseError(unknown_track_message(route[0]))
    if destination_match is None:
        raise CourseError(unknown_track_message(route[1]))

    origin, destination = origin_match[0], destination_match[0]
    if not is_valid_route(origin, destination):
        options = destinations_from(origin)
        if not options:
            raise CourseError(f"{origin} has no routes leading out of it.")
        raise CourseError(
            f"{origin} → {destination} isn't a route in Mario Kart World. "
            f"From {origin} you can go to: {', '.join(options)}."
        )
    return route_abbr(origin, destination), route_full_name(origin, destination)


class TrackStatsView(AuthorOnlyView):
    """/track_stats, with buttons to change the month, show all time, switch between tracks and routes, and turn pages."""

    def __init__(
        self,
        db: Database,
        author_id: int,
        guild_id: int,
        gamemode: int,
        months: list[str],
        initial_month: str,
        tz: tzinfo = timezone.utc,
    ) -> None:
        super().__init__(author_id)
        self.tz = tz
        self.db = db
        self.guild_id = guild_id
        self.gamemode = gamemode
        self.months = months
        self.month_index = resolve_default_month_index(months, initial_month)
        self.showing_all_time = False
        self.kind = TRACK_KIND
        self.pages: list[list[TrackStatsRow]] = [[]]
        self.page_index = 0
        self.refresh()

    def refresh(self) -> None:
        """Reload the stats for the shown period and kind, starting again from the first page."""
        stats = self.db.get_track_stats_for_user(
            self.guild_id,
            self.author_id,
            self.gamemode,
            self.kind,
            month=None if self.showing_all_time else self.months[self.month_index],
            tz=self.tz,
        )
        self.pages = chunk_items(stats, TRACK_STATS_PAGE_SIZE) or [[]]
        self.page_index = 0
        self._update_buttons()

    def _update_buttons(self) -> None:
        """Match the buttons to what's showing: labels, colours, and which can be pressed."""
        self.prev_button.disabled = self.showing_all_time or self.month_index <= 0
        self.next_button.disabled = (
            self.showing_all_time or self.month_index >= len(self.months) - 1
        )
        self.all_time_button.style = (
            discord.ButtonStyle.green if self.showing_all_time else discord.ButtonStyle.blurple
        )
        self.kind_button.label = "Tracks" if self.kind == ROUTE_KIND else "Routes"

        # The page buttons only show up when the list is too long for one embed.
        paged = len(self.pages) > 1
        for button in (self.page_prev_button, self.page_next_button):
            if paged and button not in self.children:
                self.add_item(button)
            elif not paged and button in self.children:
                self.remove_item(button)
        self.page_prev_button.disabled = self.page_index <= 0
        self.page_next_button.disabled = self.page_index >= len(self.pages) - 1

    def build_embed(self) -> discord.Embed:
        stats = self.pages[self.page_index]
        label = "Route" if self.kind == ROUTE_KIND else "Track"
        if not stats:
            body = f"No {label.lower()} races recorded for this period."
        else:
            body = "```text\n" + "\n".join(format_track_stats_lines(stats, label)) + "\n```"

        if self.showing_all_time:
            footer = "All Time"
        else:
            footer = format_month_label(self.months[self.month_index])
        if len(self.pages) > 1:
            footer += f" · Page {self.page_index + 1}/{len(self.pages)}"

        embed = discord.Embed(
            title=f"{label} Stats ({self.gamemode}p)",
            description=body,
            color=discord.Color.blurple(),
        )
        embed.set_footer(text=footer)
        return embed

    async def _redraw(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    @discord.ui.button(label="◀ Prev", style=discord.ButtonStyle.secondary)
    async def prev_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        self.month_index = max(0, self.month_index - 1)
        self.refresh()
        await self._redraw(interaction)

    @discord.ui.button(label="All Time", style=discord.ButtonStyle.blurple)
    async def all_time_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        self.showing_all_time = not self.showing_all_time
        self.refresh()
        await self._redraw(interaction)

    @discord.ui.button(label="Next ▶", style=discord.ButtonStyle.secondary)
    async def next_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        self.month_index = min(len(self.months) - 1, self.month_index + 1)
        self.refresh()
        await self._redraw(interaction)

    @discord.ui.button(label="Routes", style=discord.ButtonStyle.secondary)
    async def kind_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        self.kind = TRACK_KIND if self.kind == ROUTE_KIND else ROUTE_KIND
        self.refresh()
        await self._redraw(interaction)

    @discord.ui.button(label="◀ Page", style=discord.ButtonStyle.secondary, row=1)
    async def page_prev_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        self.page_index = max(0, self.page_index - 1)
        self._update_buttons()
        await self._redraw(interaction)

    @discord.ui.button(label="Page ▶", style=discord.ButtonStyle.secondary, row=1)
    async def page_next_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:
        self.page_index = min(len(self.pages) - 1, self.page_index + 1)
        self._update_buttons()
        await self._redraw(interaction)


# --- The bot ---

class MogiTrackerBot(discord.Client):
    """The bot's connection to Discord. discord.py calls the `on_...` methods when something happens."""

    def __init__(
        self,
        db: Database,
        guild_id: int | None,
        overlay: OverlaySettings | None = None,
    ) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        # Replies can repeat what a user typed ("Unknown track '@everyone'"), so text in them never pings
        # anyone. Replying to a message still notifies its author.
        mentions = discord.AllowedMentions(everyone=False, users=False, roles=False)
        super().__init__(intents=intents, allowed_mentions=mentions)
        if guild_id is None:
            self.tree = app_commands.CommandTree(
                self,
                allowed_contexts=app_commands.AppCommandContext(
                    guild=True,
                    dm_channel=True,
                    private_channel=True,
                ),
                allowed_installs=app_commands.AppInstallationType(guild=True, user=True),
            )
        else:
            # Discord rejects contexts/install types on guild-scoped commands.
            self.tree = app_commands.CommandTree(self)
        self.tree.error(self.on_app_command_error)
        self.db = db
        self.guild_id = guild_id
        self.overlay = overlay
        self.overlay_runner: web.AppRunner | None = None
        self.status_text: str | None = None
        self.stop_views: dict[int, MogiStopView] = {}
        self.add_dynamic_items(UndoMogiStopButton, DeleteStoppedMogiButton)

    async def setup_hook(self) -> None:
        """Runs once, before the bot connects: sets up the commands and starts the web server."""
        self.register_commands()
        for gamemode in (12, 24):
            self.add_view(LeaderboardView(gamemode))
            self.add_view(LeaderboardPromptView(gamemode))
        self.status_loop.start()
        if self.overlay is not None:
            self.overlay_runner = await start_overlay_server(
                self.db, self.overlay, self.admin_source(), self.add_auto_race, self.post_place
            )
            if self.overlay_runner is None:
                # The server couldn't listen (already logged), so /overlay links wouldn't load.
                self.overlay = None
        if self.guild_id is not None:
            guild = discord.Object(id=self.guild_id)
            logging.info("Sync mode: guild-only command sync for guild_id=%s", self.guild_id)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            logging.info("Sync mode: global command sync")
            await self.tree.sync()

    def admin_source(self) -> AdminSource:
        """What the web dashboard's admin page needs from Discord."""

        async def fetch_name(user_id: int) -> UserName:
            user = await self.fetch_user(user_id)
            return UserName(user.global_name or user.name, user.name)

        async def fetch_servers() -> list[dict[str, object]]:
            # Fetched, because member counts in self.guilds go stale without the members intent.
            return [
                {"id": str(guild.id), "name": guild.name, "members": guild.approximate_member_count}
                async for guild in self.fetch_guilds(limit=None)
            ]

        return AdminSource(fetch_name, fetch_servers, lambda: [command.name for command in self.tree.get_commands()])

    # --- Slash commands ---

    def register_commands(self) -> None:
        """Define every slash command.

        Each one is a function inside this one, under `@self.tree.command`, with the name and description Discord shows.
        They check the input, ask the database, and reply. Work shared with typed messages is in methods further down, like
        `record_race_entry`."""

        @self.tree.command(name="help", description="Show command help and usage examples.")
        async def help_command(interaction: discord.Interaction) -> None:
            pages = build_help_embeds(self.auto_mode_on)
            view = EmbedPaginationView(pages, interaction.user.id)
            await interaction.response.send_message(
                embed=pages[0],
                view=view,
                ephemeral=True,
            )
            view.last_interaction = interaction

        @self.tree.command(name="mogi_start", description="Start tracking a new mogi.")
        @app_commands.describe(
            gamemode="Pick either 12 or 24 players",
        )
        async def mogi_start(
            interaction: discord.Interaction,
            gamemode: Gamemode,
        ) -> None:
            mogi_id, created = self.db.create_mogi_or_get_active(
                guild_id=guild_or_dm(interaction),
                user_id=interaction.user.id,
                gamemode=gamemode,
                channel_id=interaction.channel_id,
            )
            if not created:
                await interaction.response.send_message(
                    f"You already have an active mogi (ID: {mogi_id}). Use `/mogi_stop` first.",
                    ephemeral=True,
                )
                return

            lines = [
                f"**Started mogi #{mogi_id} ({gamemode} players)**",
                "",
                "**Add a race:** `FO 3` or `Faraway Oasis 3`",
                "**Fix a race:** `edit race 5 3` changes race 5's placement to 3",
                "**Remove a race:** `delete race 5`",
                "",
                f"Your mogi saves automatically after race {MAX_MOGI_RACES}. To end it early, use `/mogi_stop`.",
                "*Bot not replying? Use `/race`, `/edit_race` and `/delete_race` instead.*",
            ]
            notice = overlay_customise_notice(self.db, interaction.user.id)
            dashboard_notice = None
            if self.overlay is None or notice is None:
                notice = dashboard_notice = self.dashboard_notice(interaction.user.id)
            if notice is not None:
                lines.extend(["", notice])
            await interaction.response.send_message("\n".join(lines))
            if dashboard_notice is not None:
                self.db.mark_notice_seen(interaction.user.id, SEEN_DASHBOARD)

        @self.tree.command(
            name="mogi_stop",
            description="End your mogi now. Under 12 races, only its track placements count toward stats.",
        )
        async def mogi_stop(interaction: discord.Interaction) -> None:
            active = await self.active_mogi_or_reply(interaction, "You have no active mogi to stop.")
            if active is None:
                return

            result = self.db.stop_mogi(active.mogi_id)
            if result is None:
                await interaction.response.send_message(
                    "Could not close your active mogi. Please try again.",
                    ephemeral=True,
                )
                return

            if result.status == STATUS_COMPLETED:
                await interaction.response.send_message(
                    f"**Mogi #{active.mogi_id} completed ({result.race_count}/{MAX_MOGI_RACES} races).** "
                    f"See it in `/mogi_stats gamemode:{active.gamemode}`."
                )
                return

            view = MogiStopView(
                interaction.user.id,
                active.mogi_id,
                self.stop_views,
                can_delete=result.status == STATUS_PARTIAL,
            )
            await interaction.response.send_message(
                format_mogi_stopped_message(active.mogi_id, result.race_count), view=view
            )
            view.last_interaction = interaction

        @self.tree.command(name="race", description="Record a race in your active mogi.")
        @app_commands.describe(
            track="Track or route, e.g. rMC or WS -> rKTB",
            placement="Your finishing position",
        )
        @app_commands.autocomplete(track=course_autocomplete)
        async def race(
            interaction: discord.Interaction,
            track: str,
            placement: Placement,
        ) -> None:
            active = await self.active_mogi_or_reply(interaction)
            if active is None:
                return

            replies = self.record_race_entry(active, track, placement)
            await interaction.response.send_message(replies[0])
            for extra in replies[1:]:
                await self.send_mogi_saved(
                    interaction.followup.send, extra, interaction.user, active, guild_or_dm(interaction)
                )

        @self.tree.command(
            name="delete_race",
            description="Delete a race from your active mogi and renumber the races after it.",
        )
        @app_commands.describe(race_number="The race number to delete")
        async def delete_race(interaction: discord.Interaction, race_number: RaceNumber) -> None:
            active = await self.active_mogi_or_reply(interaction)
            if active is None:
                return

            await interaction.response.send_message(self.remove_race_entry(active, race_number))

        def mogi_choices(
            interaction: discord.Interaction, current: str, include_active: bool = True
        ) -> list[app_commands.Choice[int]]:
            """The user's mogis as autocomplete choices (date, score, average), matched by ID."""
            tz = self.user_timezone(interaction.user.id)
            needle = current.strip().lstrip("#")
            return [
                app_commands.Choice(
                    name=f"{format_mogi_option_label(mogi)} · {format_mogi_option_description(mogi, tz)}"[:100],
                    value=mogi.mogi_id,
                )
                for mogi in self.db.list_mogi_summaries_for_user(interaction.user.id)
                if needle in str(mogi.mogi_id) and (include_active or mogi.status != STATUS_ACTIVE)
            ][:AUTOCOMPLETE_LIMIT]

        async def mogi_id_autocomplete(
            interaction: discord.Interaction,
            current: str,
        ) -> list[app_commands.Choice[int]]:
            return mogi_choices(interaction, current)

        async def finished_mogi_autocomplete(
            interaction: discord.Interaction,
            current: str,
        ) -> list[app_commands.Choice[int]]:
            return mogi_choices(interaction, current, include_active=False)

        @self.tree.command(name="delete_mogi", description="Delete one of your finished mogis.")
        @app_commands.describe(mogi="Pick the mogi to delete (date, score and average are shown)")
        @app_commands.autocomplete(mogi=finished_mogi_autocomplete)
        async def delete_mogi(interaction: discord.Interaction, mogi: int) -> None:
            mogi_id = mogi
            record = self.db.get_mogi_for_user(
                guild_id=guild_or_dm(interaction),
                user_id=interaction.user.id,
                mogi_id=mogi_id,
            )
            if record is None:
                await interaction.response.send_message(
                    f"I could not find mogi #{mogi_id} for your account.",
                    ephemeral=True,
                )
                return

            if record.status == STATUS_DELETED:
                await interaction.response.send_message(
                    f"Mogi #{mogi_id} is already deleted.",
                    ephemeral=True,
                )
                return

            if record.status == STATUS_ACTIVE:
                await interaction.response.send_message(
                    f"Mogi #{mogi_id} is still in progress. Run `/mogi_stop` to end it instead.",
                    ephemeral=True,
                )
                return

            deleted = self.db.soft_delete_mogi_for_user(
                guild_id=guild_or_dm(interaction),
                user_id=interaction.user.id,
                mogi_id=mogi_id,
            )
            if not deleted:
                await interaction.response.send_message(
                    f"Could not delete mogi #{mogi_id}. Please try again.",
                    ephemeral=True,
                )
                return

            await interaction.response.send_message(f"Deleted mogi #{mogi_id}.")

        @self.tree.command(
            name="delete_all_mogis",
            description="Permanently delete ALL of your mogis and race history.",
        )
        async def delete_all_mogis(interaction: discord.Interaction) -> None:
            mogis, races = self.db.count_user_data(interaction.user.id)
            if mogis == 0:
                await interaction.response.send_message(
                    "You have no mogis to delete.", ephemeral=True
                )
                return

            view = DeleteAllMogisView(self.db, interaction.user.id)
            await interaction.response.send_message(
                format_delete_all_warning(mogis, races), view=view, ephemeral=True
            )
            view.last_interaction = interaction

        @self.tree.command(
            name="edit_race",
            description="Fix a race's placement or track, in your current mogi or an earlier one.",
        )
        @app_commands.describe(
            race_number="The race number to change",
            placement="The corrected finishing position",
            track="Optional corrected track or route, e.g. rMC or WS -> rKTB",
            mogi_id="Optional: an earlier mogi to fix. Leave it out for your current one.",
        )
        @app_commands.autocomplete(track=course_autocomplete, mogi_id=mogi_id_autocomplete)
        async def edit_race(
            interaction: discord.Interaction,
            race_number: RaceNumber,
            placement: Placement,
            track: Optional[str] = None,
            mogi_id: Optional[int] = None,
        ) -> None:
            if mogi_id is None:
                mogi = await self.active_mogi_or_reply(
                    interaction,
                    "You have no active mogi. To fix an earlier one, pick it in the `mogi_id` option.",
                )
                if mogi is None:
                    return
            else:
                mogi = self.db.get_mogi_for_user(
                    guild_id=guild_or_dm(interaction),
                    user_id=interaction.user.id,
                    mogi_id=mogi_id,
                )
                if mogi is None or mogi.status == STATUS_DELETED:
                    await interaction.response.send_message(
                        f"I could not find mogi #{mogi_id} for your account.",
                        ephemeral=True,
                    )
                    return

            edited, reply = self.edit_race_entry(
                mogi.mogi_id, mogi.gamemode, race_number, placement, track
            )
            await interaction.response.send_message(reply, ephemeral=not edited)

        @self.tree.command(name="view_mogi", description="Pick one of your mogis and see its races and score.")
        @app_commands.describe(mogi_id="Optional: jump straight to this mogi ID")
        @app_commands.autocomplete(mogi_id=mogi_id_autocomplete)
        async def view_mogi(interaction: discord.Interaction, mogi_id: Optional[int] = None) -> None:
            mogis = self.db.list_mogi_summaries_for_user(interaction.user.id)
            if not mogis:
                await interaction.response.send_message(
                    "You have no mogis to view yet. Start one with `/mogi_start`.",
                    ephemeral=True,
                )
                return

            view = MogiPickerView(
                db=self.db,
                author_id=interaction.user.id,
                mogis=mogis,
                tz=self.user_timezone(interaction.user.id),
            )
            if mogi_id is not None:
                mogi = next((item for item in mogis if item.mogi_id == mogi_id), None)
                if mogi is None:
                    record = self.db.get_mogi_for_user(
                        guild_or_dm(interaction), interaction.user.id, mogi_id
                    )
                    reason = (
                        f"Mogi #{mogi_id} was cancelled, so it isn't shown."
                        if record is not None and record.status == STATUS_CANCELLED
                        else f"I could not find mogi #{mogi_id} for your account."
                    )
                    await interaction.response.send_message(reason, ephemeral=True)
                    return
                view.show_mogi(mogi)

            await interaction.response.send_message(embed=view.build_embed(), view=view)
            view.last_interaction = interaction

        @self.tree.command(name="track_stats", description="Show your average, best and worst placement by track.")
        @app_commands.describe(
            gamemode="Choose 12 or 24 player mogi stats",
        )
        async def track_stats(
            interaction: discord.Interaction,
            gamemode: Gamemode,
        ) -> None:
            tz = self.user_timezone(interaction.user.id)
            months = self.db.get_track_stats_months_for_user(
                guild_or_dm(interaction),
                interaction.user.id,
                gamemode,
                tz=tz,
            )
            if not months:
                await interaction.response.send_message(
                    f"No races from finished {gamemode}p mogis yet.",
                    ephemeral=True,
                )
                return

            view = TrackStatsView(
                db=self.db,
                author_id=interaction.user.id,
                guild_id=guild_or_dm(interaction),
                gamemode=gamemode,
                months=months,
                initial_month=current_month_key(tz),
                tz=tz,
            )
            await interaction.response.send_message(embed=view.build_embed(), view=view)
            view.last_interaction = interaction

        @self.tree.command(name="mogi_stats", description="Show your performance summary for each completed mogi.")
        @app_commands.describe(
            gamemode="Choose 12 or 24 player mogi stats",
        )
        async def mogi_stats(
            interaction: discord.Interaction,
            gamemode: Gamemode,
        ) -> None:
            stats = self.db.get_mogi_stats_for_user(
                guild_or_dm(interaction),
                interaction.user.id,
                gamemode,
            )
            if not stats:
                await interaction.response.send_message(
                    no_completed_mogis_message(gamemode),
                    ephemeral=True,
                )
                return

            pages = build_mogi_stats_embeds(stats, gamemode)
            view = EmbedPaginationView(
                pages,
                interaction.user.id,
                start_index=len(pages) - 1,
            )
            await interaction.response.send_message(embed=pages[-1], view=view)
            view.last_interaction = interaction

        @self.tree.command(
            name="track_history",
            description="Graph your placements on one track over time.",
        )
        @app_commands.describe(
            track="Track or route, e.g. rMC or WS -> rKTB",
            gamemode="Choose 12 or 24 player mogi stats",
        )
        @app_commands.autocomplete(track=course_autocomplete)
        async def track_history(
            interaction: discord.Interaction,
            track: str,
            gamemode: Gamemode,
        ) -> None:
            try:
                track_abbr, track_name = resolve_course(self.db, track)
            except CourseError as error:
                await interaction.response.send_message(str(error), ephemeral=True)
                return

            points = self.db.get_track_history_for_user(
                guild_or_dm(interaction),
                interaction.user.id,
                gamemode,
                track_abbr,
            )
            if not points:
                await interaction.response.send_message(
                    f"No completed {gamemode}p races on {track_abbr} yet.",
                    ephemeral=True,
                )
                return

            await interaction.response.defer()
            png = await asyncio.to_thread(
                render_track_history_chart,
                [point.placement for point in points],
                f"{track_abbr} — {track_name} ({gamemode}p)",
                gamemode,
            )
            chart = discord.File(io.BytesIO(png), filename="track_history.png")
            embed = discord.Embed(
                title=f"Track History: {track_name} ({gamemode}p)",
                description=format_track_history_summary(points),
                color=discord.Color.blurple(),
            )
            embed.set_image(url="attachment://track_history.png")
            await interaction.followup.send(embed=embed, file=chart)

        @self.tree.command(
            name="mogi_history",
            description="Graph your mogi points over time.",
        )
        @app_commands.describe(gamemode="Choose 12 or 24 player mogi stats")
        async def mogi_history(
            interaction: discord.Interaction,
            gamemode: Gamemode,
        ) -> None:
            stats = self.db.get_mogi_stats_for_user(
                guild_or_dm(interaction),
                interaction.user.id,
                gamemode,
            )
            if not stats:
                await interaction.response.send_message(
                    no_completed_mogis_message(gamemode),
                    ephemeral=True,
                )
                return

            await interaction.response.defer()
            png = await asyncio.to_thread(
                render_mogi_history_chart,
                [item.total_points for item in stats],
                f"Mogi History ({gamemode}p)",
                gamemode,
            )
            chart = discord.File(io.BytesIO(png), filename="mogi_history.png")
            embed = discord.Embed(
                title=f"Mogi History ({gamemode}p)",
                description=format_mogi_history_summary(stats),
                color=discord.Color.blurple(),
            )
            embed.set_image(url="attachment://mogi_history.png")
            await interaction.followup.send(embed=embed, file=chart)

        @self.tree.command(
            name="profile",
            description="Your mogi summary: points, best mogi, recent form, best and worst tracks.",
        )
        @app_commands.describe(gamemode="Choose 12 or 24 player mogi stats")
        async def profile(
            interaction: discord.Interaction,
            gamemode: Gamemode,
        ) -> None:
            guild_id = guild_or_dm(interaction)
            mogis = self.db.get_mogi_stats_for_user(guild_id, interaction.user.id, gamemode)
            if not mogis:
                await interaction.response.send_message(
                    no_completed_mogis_message(gamemode),
                    ephemeral=True,
                )
                return

            tracks = self.db.get_track_stats_for_user(guild_id, interaction.user.id, gamemode)
            await interaction.response.send_message(
                embed=build_profile_embed(
                    interaction.user.display_name,
                    gamemode,
                    mogis,
                    tracks,
                    interaction.user.display_avatar.url,
                )
            )

        @self.tree.command(name="practice", description="Show the tracks costing you the most points.")
        @app_commands.describe(gamemode="Choose 12 or 24 player mogi stats")
        async def practice(interaction: discord.Interaction, gamemode: Gamemode) -> None:
            races = self.db.get_track_placements_for_user(
                interaction.user.id, gamemode, since_utc=practice_since()
            )
            found = find_practice_tracks(races, gamemode, PRACTICE_TRACKS_SHOWN)
            if not found.tracks:
                await interaction.response.send_message(
                    f"No {gamemode}p tracks to practise yet. A track needs at least {MIN_PRACTICE_RACES} races "
                    f"in the last {PRACTICE_DAYS} days.",
                    ephemeral=True,
                )
                return
            await interaction.response.send_message(embed=build_practice_embed(found, gamemode))

        @self.tree.command(name="leaderboard", description="The best average scores over the last 30 days.")
        @app_commands.describe(gamemode="Choose 12 or 24 player mogis")
        async def leaderboard(interaction: discord.Interaction, gamemode: Gamemode) -> None:
            await interaction.response.defer()
            board_id = guild_or_dm(interaction)
            self.db.refresh_leaderboard_name(board_id, interaction.user.id, interaction.user.display_name)
            embed = await self.leaderboard_embed(board_id, gamemode, interaction.user.id)
            joined = self.db.is_on_leaderboard(board_id, interaction.user.id) if is_bot_dm(interaction) else None
            await interaction.followup.send(embed=embed, view=LeaderboardView(gamemode, joined))

        async def compare_autocomplete(
            interaction: discord.Interaction, current: str
        ) -> list[app_commands.Choice[str]]:
            """The other players on this leaderboard, for someone who is on it too."""
            names = self.db.get_leaderboard_names(guild_or_dm(interaction))
            if names.pop(interaction.user.id, None) is None:
                return []
            needle = current.strip().casefold()
            found = sorted(
                (name.casefold(), name, user_id) for user_id, name in names.items() if needle in name.casefold()
            )
            return [
                app_commands.Choice(name=name[:100], value=str(user_id))
                for _, name, user_id in found[:AUTOCOMPLETE_LIMIT]
            ]

        @self.tree.command(name="compare", description="Compare your stats with another player's.")
        @app_commands.describe(
            player="Pick someone who has joined the leaderboard here",
            gamemode="Choose 12 or 24 player mogis",
        )
        @app_commands.autocomplete(player=compare_autocomplete)
        async def compare(interaction: discord.Interaction, player: str, gamemode: Gamemode) -> None:
            result = await self.compare_players(guild_or_dm(interaction), interaction.user, player, gamemode)
            if isinstance(result, str):
                await interaction.response.send_message(result, ephemeral=True)
                return
            await interaction.response.send_message(embed=result)

        @self.tree.command(
            name="timezone",
            description="Set the timezone your stats use to group mogis by month.",
        )
        @app_commands.describe(zone="Your timezone, e.g. Europe/London (leave out to see your current one)")
        @app_commands.autocomplete(zone=timezone_autocomplete)
        async def timezone_command(
            interaction: discord.Interaction,
            zone: Optional[str] = None,
        ) -> None:
            await interaction.response.send_message(
                self.timezone_message(interaction.user.id, zone),
                ephemeral=True,
            )

        @self.tree.command(
            name="overlay",
            description="Get your private link for the live mogi OBS overlay.",
        )
        @app_commands.describe(new_link="Replace your link with a new one (the old link in OBS stops working)")
        async def overlay(interaction: discord.Interaction, new_link: bool = False) -> None:
            await interaction.response.send_message(
                self.overlay_link_message(interaction.user.id, new_link),
                ephemeral=True,
            )

        if self.auto_mode_on:

            @self.tree.command(
                name="auto_mode",
                description="Add your races automatically by watching your game through OBS.",
            )
            async def auto_mode(interaction: discord.Interaction) -> None:
                if not self.auto_mode_on:  # the web server didn't start
                    await interaction.response.send_message("Auto mode isn't available right now.", ephemeral=True)
                    return
                view = discord.ui.View()
                view.add_item(discord.ui.Button(label="Set up auto mode", url=self.dashboard_url + "#auto"))
                view.add_item(discord.ui.Button(label="Guide", url=AUTO_MODE_GUIDE_URL))
                await interaction.response.send_message(AUTO_MODE_MESSAGE, view=view, ephemeral=True)

    # --- What commands and buttons do ---

    def user_timezone(self, user_id: int) -> tzinfo:
        """The timezone the user picked with /timezone, or UTC."""
        name = self.db.get_user_timezone(user_id)
        if name is None:
            return timezone.utc
        try:
            return ZoneInfo(name)
        except ZoneInfoNotFoundError:
            logging.warning("Stored timezone %r is no longer known; using UTC", name)
            return timezone.utc

    def timezone_message(self, user_id: int, zone: str | None) -> str:
        """Set the user's timezone, or show the current one if `zone` is empty. Returns the reply."""
        if zone is None or not zone.strip():
            current = self.db.get_user_timezone(user_id) or "UTC"
            return (
                f"Your stats use {current}. "
                "Set yours with `/timezone zone:<name>`, e.g. Europe/London or America/New_York."
            )

        name = find_timezone(zone)
        if name is None:
            return (
                f"Unknown timezone '{zone}'. Pick one from the list, e.g. Europe/London, "
                "America/New_York or Asia/Tokyo."
            )

        self.db.set_user_timezone(user_id, name)
        return f"Your timezone is now {name}."

    async def undo_mogi_stop(self, interaction: discord.Interaction, user_id: int, mogi_id: int) -> None:
        """The Undo button under a stopped mogi: carry on with it."""
        message = interaction.message
        if message is not None and discord.utils.utcnow() - message.created_at > timedelta(
            seconds=BUTTON_TIMEOUT_SECONDS
        ):
            await interaction.response.send_message(
                f"It's too late to undo: mogi #{mogi_id} was stopped more than "
                f"{BUTTON_TIMEOUT_SECONDS // 60} minutes ago. Start a new one with `/mogi_start`.",
                ephemeral=True,
            )
            return

        if not self.db.reopen_stopped_mogi(user_id, mogi_id):
            await interaction.response.send_message(
                f"Mogi #{mogi_id} can't be resumed: you've started another mogi since, "
                "or it was deleted.",
                ephemeral=True,
            )
            return

        view = self.stop_views.pop(mogi_id, None)
        if view is not None:
            view.stop()
        race_count = len(self.db.list_entries(mogi_id))
        await interaction.response.edit_message(
            content=format_mogi_resumed_message(mogi_id, race_count), view=None
        )
        self.count_command_use("button:undo stop", user_id)

    async def delete_stopped_mogi(
        self, interaction: discord.Interaction, user_id: int, mogi_id: int
    ) -> None:
        """The Delete button under a mogi that was stopped early."""
        mogi = self.db.get_mogi_for_user(guild_or_dm(interaction), user_id, mogi_id)
        # Only a mogi that is still stopped early: a stale button must not delete one resumed since.
        if (
            mogi is None
            or mogi.status != STATUS_PARTIAL
            or not self.db.soft_delete_mogi_for_user(guild_or_dm(interaction), user_id, mogi_id)
        ):
            await interaction.response.send_message(
                f"Mogi #{mogi_id} can't be deleted here: it was resumed or already deleted.",
                ephemeral=True,
            )
            return

        view = self.stop_views.pop(mogi_id, None)
        if view is not None:
            view.stop()
        await interaction.response.edit_message(
            content=f"**Mogi #{mogi_id} deleted.** It doesn't count toward any of your stats.", view=None
        )
        self.count_command_use("button:delete stopped", user_id)

    async def leaderboard_embed(self, board_id: int, gamemode: int, viewer_id: int) -> discord.Embed:
        """The top players, plus the viewer's own place if it's further down. `board_id` is a server's ID,
        or DM_GUILD_ID for the global leaderboard."""
        scores = self.leaderboard_scores(board_id, gamemode)
        guild = self.get_guild(board_id)
        # Discord only says who is in a server when the bot is too. Elsewhere, use the names saved on Join.
        if guild is not None:
            names = await find_member_names(guild, enough_mogis(scores))
        else:
            names = self.db.get_leaderboard_names(board_id)
        return build_leaderboard_embed(
            rank_players(scores, names), names, gamemode, viewer_id, is_global=board_id == DM_GUILD_ID
        )

    def leaderboard_scores(self, board_id: int, gamemode: int) -> dict[int, list[int]]:
        """Everyone's recent scores on a leaderboard, by user ID."""
        since = datetime.now(timezone.utc) - timedelta(days=LEADERBOARD_DAYS)
        return self.db.get_leaderboard_scores(board_id, gamemode, since.isoformat())

    async def change_leaderboard_membership(
        self, interaction: discord.Interaction, gamemode: int, joining: bool
    ) -> None:
        """The leaderboard's Join and Leave buttons. Also updates the leaderboard message."""
        # Deferring a button click makes edit_original_response mean the leaderboard message itself.
        await interaction.response.defer()
        board_id = guild_or_dm(interaction)
        user_id = interaction.user.id
        if joining:
            text = self.join_leaderboard(board_id, interaction.user, gamemode)
        elif self.db.leave_leaderboard(board_id, user_id):
            text = f"You've left {leaderboard_name(board_id)}. People on it can no longer compare with you."
        else:
            text = f"You're not on {leaderboard_name(board_id)}."
        await interaction.followup.send(text, ephemeral=True)
        self.count_command_use(f"button:{'join' if joining else 'leave'} leaderboard", user_id)

        # The message keeps showing the place of whoever ran the command.
        metadata = interaction.message.interaction_metadata if interaction.message is not None else None
        viewer_id = metadata.user.id if metadata is not None else user_id
        try:
            embed = await self.leaderboard_embed(board_id, gamemode, viewer_id)
            view = LeaderboardView(gamemode, joining if is_bot_dm(interaction) else None)
            await interaction.edit_original_response(embed=embed, view=view)
        except (discord.HTTPException, asyncio.TimeoutError):
            logging.warning("Could not refresh a leaderboard message", exc_info=True)

    def join_leaderboard(self, board_id: int, user: discord.User | discord.Member, gamemode: int) -> str:
        """Put someone on a leaderboard. Returns the reply to their click."""
        already_on = self.db.is_on_leaderboard(board_id, user.id)
        self.db.join_leaderboard(board_id, user.id, user.display_name)
        mogis = len(self.leaderboard_scores(board_id, gamemode).get(user.id, []))
        return format_leaderboard_joined(board_id, gamemode, mogis, already_on)

    async def join_from_prompt(self, interaction: discord.Interaction, gamemode: int) -> None:
        """The Join button under the first mogi someone finishes."""
        await interaction.response.defer()
        text = self.join_leaderboard(guild_or_dm(interaction), interaction.user, gamemode)
        await interaction.followup.send(text, ephemeral=True)
        self.count_command_use("button:join leaderboard", interaction.user.id)
        # In servers the button stays, for anyone else who wants to join.
        if is_bot_dm(interaction):
            try:
                await interaction.edit_original_response(view=None)
            except discord.HTTPException:
                logging.warning("Could not remove a used Join leaderboard button", exc_info=True)

    def dashboard_notice(self, user_id: int) -> str | None:
        """The web dashboard announcement, if it's on and this user hasn't had it yet."""
        if self.overlay is None or not self.overlay.dashboard_enabled:
            return None
        if self.db.has_seen_notice(user_id, SEEN_DASHBOARD):
            return None
        return DASHBOARD_NOTICE.format(url=self.dashboard_url)

    @property
    def dashboard_url(self) -> str:
        return self.overlay.public_url.rstrip("/") + "/dashboard"

    @property
    def auto_mode_on(self) -> bool:
        """Whether auto mode is open to everyone, so people should be told about it."""
        return self.overlay is not None and self.overlay.dashboard_enabled and self.overlay.auto_mode_public

    async def compare_players(
        self, board_id: int, author: discord.User | discord.Member, player: str, gamemode: int
    ) -> discord.Embed | str:
        """/compare's embed, or why the two can't be compared. `player` is a user ID from the list, or
        whatever was typed instead of picking one."""
        board = leaderboard_name(board_id)
        if not self.db.is_on_leaderboard(board_id, author.id):
            return (
                f"You need to join {board} before you can compare. Run `/leaderboard` here and press **Join**."
            )
        self.db.refresh_leaderboard_name(board_id, author.id, author.display_name)
        names = self.db.get_leaderboard_names(board_id)
        other_id = find_player(names, player)
        if other_id == author.id:
            return "Pick someone else to compare with. `/profile` shows your own stats."
        if other_id is not None and not await self.still_in_server(board_id, other_id):
            other_id = None
        if other_id is None:
            return (
                f"I couldn't find that player on {board}. Pick someone from the list. "
                "If they aren't there, they need to run `/leaderboard` here and press **Join**."
            )
        mine = self.db.get_mogi_stats_for_user(board_id, author.id, gamemode)
        if not mine:
            return no_completed_mogis_message(gamemode)
        theirs = self.db.get_mogi_stats_for_user(board_id, other_id, gamemode)
        if not theirs:
            return f"{discord.utils.escape_markdown(names[other_id])} hasn't completed any {gamemode}p mogis yet."
        return build_compare_embed(
            (author.display_name, names[other_id]),
            (summarise_player(mine, COMPARE_RECENT_MOGIS), summarise_player(theirs, COMPARE_RECENT_MOGIS)),
            compare_tracks(
                self.db.get_track_stats_for_user(board_id, author.id, gamemode),
                self.db.get_track_stats_for_user(board_id, other_id, gamemode),
                COMPARE_TRACKS_SHOWN,
            ),
            gamemode,
        )

    async def still_in_server(self, board_id: int, user_id: int) -> bool:
        """Whether someone who joined a leaderboard is still in its server. True when Discord can't say."""
        guild = self.get_guild(board_id)
        if guild is None:
            return True
        try:
            return bool(await asyncio.wait_for(find_member_names(guild, [user_id]), COMPARE_LOOKUP_SECONDS))
        except asyncio.TimeoutError:
            return True

    # --- Usage counts and errors ---

    def count_command_use(self, command: str, user_id: int, ok: bool = True) -> None:
        """Record a use for the dashboard. Never lets a failed write break the command itself."""
        try:
            self.db.record_command_use(command, user_id, ok)
        except Exception:
            logging.exception("Could not record a use of %s", command)

    def button_failed(self, name: str, error: Exception, user_id: int) -> None:
        """Count and save a failure of a button that has its own row on the admin page."""
        self.count_command_use(f"button:{name}", user_id, ok=False)
        save_error(self.db, f"button: {name}", error, user_id)

    async def on_error(self, event_method: str, *args: object, **kwargs: object) -> None:
        """Errors in event handlers, which includes typed races (on_message)."""
        error = sys.exc_info()[1]
        logging.exception("Error in %s", event_method)
        if error is not None:
            author = getattr(args[0], "author", None) if args else None
            source = "typed entry" if event_method == "on_message" else event_method
            save_error(self.db, source, error, getattr(author, "id", None))

    async def on_app_command_completion(
        self,
        interaction: discord.Interaction,
        command: app_commands.Command | app_commands.ContextMenu,
    ) -> None:
        """discord.py calls this after a slash command works."""
        self.count_command_use(command.qualified_name, interaction.user.id)

    async def on_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        """discord.py calls this when a slash command fails."""
        name = interaction.command.qualified_name if interaction.command is not None else "?"
        logging.error("/%s failed", name, exc_info=error)
        if interaction.command is not None:
            self.count_command_use(name, interaction.user.id, ok=False)
        save_error(self.db, f"/{name}", error, interaction.user.id)
        await send_error_notice(interaction)

    # --- Status, start and stop ---

    async def refresh_status(self) -> None:
        mogis, users = self.db.get_status_counts()
        text = format_status(mogis, len(self.guilds), users)
        if text == self.status_text:
            return
        activity = discord.CustomActivity(name=text)
        # Also kept on the client: change_presence alone is lost when the bot opens a new
        # gateway session, while this is sent with every new login.
        self.activity = activity
        await self.change_presence(activity=activity)
        self.status_text = text

    @tasks.loop(minutes=STATUS_REFRESH_MINUTES)
    async def status_loop(self) -> None:
        try:
            await self.refresh_status()
        except Exception:
            # Keep the loop alive; the next tick tries again.
            logging.exception("Could not update the bot's status")

    @status_loop.before_loop
    async def before_status_loop(self) -> None:
        await self.wait_until_ready()

    async def close(self) -> None:
        self.status_loop.cancel()
        if self.overlay_runner is not None:
            await self.overlay_runner.cleanup()
        await super().close()

    def overlay_link_message(self, user_id: int, reset: bool) -> str:
        """The /overlay reply. It has the user's secret link, so only they may see it."""
        if self.overlay is None:
            return "The stream overlay isn't turned on for this bot."
        token = self.db.get_overlay_token(user_id, rotate=reset)
        link = overlay_url(self.overlay, token)
        lines = [
            "Your new overlay link (the old one no longer works):" if reset else "Your overlay link:",
            f"<{link}>",
            "",
            "Keep both links private: anyone with them can see your current mogi and change how your overlay looks.",
            "",
            "**Setup:** in OBS, add a Browser Source with this URL and place it at the bottom of your scene. "
            "Size it to your OBS canvas (Settings → Video → Base Resolution), width × height:",
            "• 1080p: 1920 × 280",
            "• 1440p: 2560 × 374",
            "• 4K: 3840 × 560",
            "",
            "**Customise:** change the style, opacity and points here:",
            f"<{customise_url(self.overlay, token)}>",
            "",
            "Use `/overlay new_link:true` to get a new link if this one leaks.",
            *(["", AUTO_MODE_OVERLAY_LINE] if self.auto_mode_on else []),
        ]
        return "\n".join(lines)

    async def on_ready(self) -> None:
        logging.info("Logged in as %s (%s)", self.user, self.user.id if self.user else "-")

    # --- Typed messages, and adding races ---

    async def on_message(self, message: discord.Message) -> None:
        """Discord calls this for every message the bot can see. Adds, edits or deletes a race if that's what it says,
        and ignores everything else."""
        if message.author.bot:
            return

        # Match the text first so ordinary chat never reaches the database.
        content = message.content.strip()
        delete_match = DELETE_RACE_PATTERN.match(content)
        edit_match = EDIT_RACE_PATTERN.match(content)
        match = ENTRY_PATTERN.match(content)
        if delete_match is None and edit_match is None and match is None:
            return

        guild_id = message.guild.id if message.guild is not None else DM_GUILD_ID
        active = self.db.get_active_mogi(guild_id, message.author.id)
        if active is None:
            reply = self.finished_mogi_reply(message.author.id, delete_match, edit_match, match)
            if reply is not None:
                await self.answer_typed(message, reply)
            return

        try:
            if delete_match is not None:
                command = TYPED_DELETE_RACE
                replies = [self.remove_race_entry(active, int(delete_match.group(1)))]
            elif edit_match is not None:  # before ENTRY_PATTERN, which "edit 5 3" would also match
                command = TYPED_EDIT_RACE
                race_text, raw_course, placement_text = edit_match.groups()
                _, reply = self.edit_race_entry(
                    active.mogi_id, active.gamemode, int(race_text), int(placement_text), raw_course
                )
                replies = [reply]
            else:
                command = TYPED_RACE
                raw_course, placement_text = match.groups()
                replies = self.record_race_entry(active, raw_course, int(placement_text), ignore_unknown=True)
        except Exception as error:
            logging.exception("Could not save a typed entry")
            # Told first, because saving the error can be slow when the database is the problem.
            await self.answer_typed(message, TYPED_ERROR_NOTICE)
            save_error(self.db, "typed entry", error, message.author.id)
            return

        if not replies:
            return
        send = await self.answer_typed(message, replies[0])
        for extra in replies[1:]:
            await self.send_mogi_saved(send, extra, message.author, active, guild_id)
        self.count_command_use(command, message.author.id)

    async def answer_typed(self, message: discord.Message, text: str) -> Callable[..., Awaitable[object]]:
        """Reply to a typed message. If that fails (their message was deleted, or the bot isn't allowed to), it writes in
        the channel, then in their DMs, so they always know whether it was saved. Returns how to send them anything else."""
        try:
            await message.reply(text)
            return message.channel.send
        except Exception as error:
            logging.warning("Could not reply to a typed message", exc_info=True)
            failed = error
        for send in (message.channel.send, message.author.send):
            try:
                await send(f"<@{message.author.id}> {text}")
                return send
            except Exception as error:
                logging.warning("Could not send the answer to a typed message", exc_info=True)
                failed = error
        save_error(self.db, "typed entry: reply", failed, message.author.id)
        return message.channel.send

    def finished_mogi_reply(
        self,
        user_id: int,
        delete_match: re.Match[str] | None,
        edit_match: re.Match[str] | None,
        entry_match: re.Match[str] | None,
    ) -> str | None:
        """What to say to someone without an active mogi who typed a fix for the one that just ended. None if it could be
        chat: a fix has to name a race in that mogi, with a real track and placement."""
        mogi = self.db.get_overlay_mogi(user_id)
        if mogi is None or mogi.stopped_at is None:
            return None
        if datetime.now(timezone.utc) - datetime.fromisoformat(mogi.stopped_at) > FIX_FINISHED_MOGI_TIME:
            return None

        races = {entry.race_number for entry in self.db.list_entries(mogi.mogi_id)}
        ended = f"Mogi #{mogi.mogi_id} has already ended"
        if delete_match is not None:
            number = int(delete_match.group(1))
            if number not in races:
                return None
            return (
                f"{ended}, so its races can't be deleted. You can still change race {number} with "
                f"`/edit_race race_number:{number} mogi_id:{mogi.mogi_id}`."
            )

        if edit_match is not None:
            race_text, raw_course, placement_text = edit_match.groups()
        else:
            race_text, (raw_course, placement_text) = None, entry_match.groups()
        placement = int(placement_text)
        if not 1 <= placement <= mogi.gamemode:
            return None
        track_abbr = None
        if raw_course is not None:
            try:
                track_abbr, _ = resolve_course(self.db, raw_course)
            except CourseError:
                return None

        if race_text is not None:
            number = int(race_text)
            if number not in races:
                return None
        else:
            # Typing a track only means a race in this mogi if auto mode has just added it.
            added = self.db.find_auto_race_to_replace(mogi.mogi_id, track_abbr)
            if added is None:
                return None
            number, track_abbr = added.race_number, None
            if added.placement == placement:
                return f"Auto mode already added this as race {number}, so nothing changed."
        track = "" if track_abbr is None else f" track:{track_abbr}"
        return (
            f"{ended}. To change race {number}, use "
            f"`/edit_race race_number:{number} placement:{placement}{track} mogi_id:{mogi.mogi_id}`."
        )

    async def send_mogi_saved(
        self,
        send: Callable[..., Awaitable[object]],
        text: str,
        user: discord.User | discord.Member,
        mogi: ActiveMogi,
        board_id: int,
    ) -> None:
        """Send the "mogi saved" message with its recap card, or with the races as text if the card can't be
        made or sent (the bot may not be allowed to attach files in this channel). The first time, it also
        invites the user to the leaderboard there, unless they're on it. The next time, it tells them about auto mode."""
        mogi_id = mogi.mogi_id
        invite = notice = ""
        extras: dict[str, discord.ui.View] = {}
        if not self.db.has_seen_notice(user.id, SEEN_LEADERBOARD) and not self.db.is_on_leaderboard(
            board_id, user.id
        ):
            invite = "\n\n" + format_leaderboard_invite(board_id)
            notice = SEEN_LEADERBOARD
            extras["view"] = LeaderboardPromptView(mogi.gamemode)
        elif (
            self.auto_mode_on
            and not self.db.has_seen_notice(user.id, SEEN_AUTO_MODE)
            and not self.db.has_used_auto_mode(user.id)
        ):
            invite = "\n\n" + AUTO_MODE_NOTICE
            notice = SEEN_AUTO_MODE
        card = await recap_file(self.db, user, mogi_id, self.user_timezone(user.id))
        if card is not None:
            try:
                await send(text + invite, file=card, **extras)
            except discord.HTTPException:
                logging.warning("Could not send the recap card for mogi %s", mogi_id, exc_info=True)
                card = None
        if card is None:
            races = format_race_lines(self.db.list_entries(mogi_id))
            await send("\n".join([text, "", "Races", *races]) + invite, **extras)
        if invite:
            self.db.mark_notice_seen(user.id, notice)

    async def active_mogi_or_reply(
        self, interaction: discord.Interaction, no_mogi_message: str = NO_ACTIVE_MOGI_MESSAGE
    ) -> ActiveMogi | None:
        """The user's active mogi. When there is none, replies with no_mogi_message and returns None."""
        active = self.db.get_active_mogi(guild_or_dm(interaction), interaction.user.id)
        if active is None:
            await interaction.response.send_message(no_mogi_message, ephemeral=True)
        return active

    def record_race_entry(
        self,
        active: ActiveMogi,
        raw_course: str,
        placement: int,
        ignore_unknown: bool = False,
    ) -> list[str]:
        """Record a race and return the replies: a confirmation, then after the last race the "mogi saved"
        message (sent with `send_mogi_saved`, whose recap card lists the races). With ignore_unknown (typed messages), text that
        names no known track returns no replies, so chat like "gg 2" isn't answered."""
        try:
            track_abbr, _ = resolve_course(self.db, raw_course)
        except UnknownCourseError as error:
            if not ignore_unknown:
                return [str(error)]
            reply = typed_unknown_track_reply(error, raw_course, placement)
            return [reply] if reply is not None else []
        except CourseError as error:
            return [str(error)]

        if placement < 1 or placement > active.gamemode:
            return [
                f"Invalid placement {placement}. For this mogi, use a value from 1 to {active.gamemode}."
            ]

        added = self.db.find_auto_race_to_replace(active.mogi_id, track_abbr)
        if added is not None:
            if added.placement == placement:
                return [f"Auto mode already added this as race {added.race_number}, so nothing changed."]
            entry = self.db.update_race_entry(active.mogi_id, added.race_number, placement)
            entries = self.db.list_entries(active.mogi_id)
            confirmation = format_entry_confirmation(entry, entries, active.gamemode)
            return [f"Changed the race auto mode added, from {ordinal(added.placement)}.\n\n{confirmation}"]

        add_result = self.db.add_race_entry(active.mogi_id, track_abbr, placement)
        if add_result.entry is None:
            if add_result.reason == "limit":
                return [
                    f"This mogi already has {MAX_MOGI_RACES} races recorded. "
                    "No additional races can be added."
                ]
            if add_result.reason == "closed":
                return ["This mogi is already closed. Start a new one with `/mogi_start`."]
            return ["Could not record this race. Please try again."]

        try:
            return self.race_added(active, add_result.entry)
        except Exception as error:  # the race is saved, so they mustn't add it again
            logging.exception("Could not finish adding a race")
            save_error(self.db, "race: after saving", error)
            number = add_result.entry.race_number
            if number == MAX_MOGI_RACES:
                return [f"Race {number} was saved, but the mogi couldn't be finished. Use `/mogi_stop` to save it."]
            return [f"Race {number} was saved, but something went wrong after that. Don't add it again."]

    def race_added(self, active: ActiveMogi, entry: RaceEntry) -> list[str]:
        """The replies for a race that was just added (see `record_race_entry`). Ends the mogi after the last one."""
        entries = self.db.list_entries(active.mogi_id)
        finished = entry.race_number == MAX_MOGI_RACES
        replies = [format_entry_confirmation(entry, entries, active.gamemode, show_races=not finished)]
        if finished:
            total = total_points(active.gamemode, [item.placement for item in entries])
            self.db.stop_mogi(active.mogi_id)
            replies.append(
                "\n".join(
                    [
                        f"**Mogi #{active.mogi_id} has been saved successfully. Total: {total} pts**",
                        "",
                        f"**View your mogi history:** `/mogi_stats gamemode:{active.gamemode}`",
                        f"**Fix a race in this mogi:** `/edit_race mogi_id:{active.mogi_id}`",
                    ]
                )
            )
        return replies

    async def add_auto_race(self, user_id: int, race: AutoRace) -> dict[str, object]:
        """Save a race sent by auto mode and post it where the mogi was started. Returns the answer its page
        shows."""
        result = self.db.add_auto_race(
            user_id, race.gamemode, race.race_id, race.track_abbr, race.placement, race.started_ago, race.finished_ago
        )
        if result.status != "saved":
            return {"status": result.status, "message": auto_race_message(result, race)}

        replies = self.race_added(result.mogi, result.entry)
        self.count_command_use(AUTO_RACE, user_id)
        message = auto_race_message(result, race)
        if not await self.post_auto_race(user_id, result.mogi, replies):
            message += " It couldn't post in the channel where you started the mogi, though."
        return {"status": result.status, "message": message}

    def post_place(self, user_id: int) -> str | None:
        """Where races get posted if this user starts a mogi on the Auto mode page: the same place as their last one.
        None if the bot can't post there."""
        guild_id, channel_id = self.db.get_last_mogi_place(user_id)
        if channel_id is None:
            return None
        if guild_id == DM_GUILD_ID:
            return "your DMs with the bot"
        guild = self.get_guild(guild_id)
        if guild is None:  # a server where only the user added the bot
            return None
        channel = guild.get_channel_or_thread(channel_id)
        return f"#{channel.name}" if channel is not None else "the same channel as last time"

    async def may_post_for(self, user_id: int, guild_id: int, channel_id: int) -> bool:
        """Whether the user can still write in the server channel where they started their mogi. If they've left or been
        banned, auto mode mustn't keep posting there for them."""
        # A race can come in before the bot has connected, when it doesn't know its servers yet.
        await asyncio.wait_for(self.wait_until_ready(), AUTO_POST_READY_SECONDS)
        guild = self.get_guild(guild_id)
        if guild is None:  # a server where only the user added the bot
            return False
        channel = guild.get_channel_or_thread(channel_id) or await self.fetch_channel(channel_id)
        # Asks Discord, because the bot isn't told when members leave.
        allowed = channel.permissions_for(await guild.fetch_member(user_id))
        can_send = allowed.send_messages_in_threads if isinstance(channel, discord.Thread) else allowed.send_messages
        return allowed.view_channel and can_send

    async def post_auto_race(self, user_id: int, mogi: ActiveMogi, replies: list[str]) -> bool:
        """Returns whether it could post. It can't in servers it isn't in, without permission to, where the user can't
        write any more, or once they've had MAX_AUTO_POSTS_PER_HOUR."""
        board_id, channel_id = self.db.get_mogi_place(mogi.mogi_id)
        if channel_id is None:
            return False
        channel = self.get_partial_messageable(channel_id)
        try:
            # This race has been counted already. Counting uses means deleting races doesn't make room for more.
            hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
            if self.db.count_command_uses_since(AUTO_RACE, user_id, hour_ago) > MAX_AUTO_POSTS_PER_HOUR:
                return False
            if board_id != DM_GUILD_ID and not await self.may_post_for(user_id, board_id, channel_id):
                return False
            await channel.send(f"**Auto mode** · <@{user_id}>\n{replies[0]}")
            if len(replies) > 1:
                user = await self.fetch_user(user_id)
                for extra in replies[1:]:
                    await self.send_mogi_saved(channel.send, extra, user, mogi, board_id)
        except (discord.Forbidden, discord.NotFound):
            return False
        except Exception as error:  # the race is saved either way
            logging.exception("Could not post a race from auto mode")
            save_error(self.db, "auto mode: post", error, user_id)
            return False
        return True

    def edit_race_entry(
        self,
        mogi_id: int,
        gamemode: int,
        race_number: int,
        placement: int,
        raw_course: str | None = None,
    ) -> tuple[bool, str]:
        """Change a race's placement (and course, if given). Returns whether it was saved, and the
        reply: the confirmation, or what was wrong."""
        if placement < 1 or placement > gamemode:
            return False, f"Placement must be between 1 and {gamemode} for mogi #{mogi_id}."

        new_track_abbr: str | None = None
        if raw_course is not None and raw_course.strip():
            try:
                new_track_abbr, _ = resolve_course(self.db, raw_course)
            except CourseError as error:
                return False, str(error)

        edited = self.db.update_race_entry(
            mogi_id=mogi_id,
            race_number=race_number,
            placement=placement,
            track_abbr=new_track_abbr,
        )
        if edited is None:
            return False, f"Race {race_number} was not found in mogi #{mogi_id}."
        return True, format_race_edit_confirmation(mogi_id, edited)

    def remove_race_entry(self, active: ActiveMogi, race_number: int) -> str:
        """Delete a race from the active mogi. Returns the reply."""
        if not self.db.delete_race_entry(active.mogi_id, race_number):
            return f"Race {race_number} was not found in your active mogi."

        try:
            entries = self.db.list_entries(active.mogi_id)
        except Exception as error:  # deleting it again would delete the race after it
            logging.exception("Could not list the races after deleting one")
            save_error(self.db, "race: after deleting", error)
            return f"Deleted race {race_number}. The races after it have moved up a number."
        if not entries:
            return f"Deleted race {race_number}. No races are currently recorded."

        return "\n".join(
            [
                f"Deleted race {race_number}.",
                "Updated race order:",
                format_mogi_race_history(active.mogi_id, entries),
            ]
        )


# --- Text and embeds for replies ---

def auto_race_message(result: AutoRaceResult, race: AutoRace) -> str:
    """What auto mode shows in its window about a race it sent."""
    if result.status == "no_mogi":
        return "Not added: you have no mogi running. Run /mogi_start in Discord, then type this race there."
    if result.status == "wrong_gamemode":
        return f"Not added: your current mogi is {result.mogi.gamemode}p, and this race was {race.gamemode}p."
    if result.status == "too_old":
        return "Not added: this race finished before you started your current mogi."
    if result.status == "full":
        return f"Not added: your current mogi already has {MAX_MOGI_RACES} races. Run /mogi_stop in Discord to save it."
    number, saved = result.entry.race_number, result.entry.placement
    if result.status == "typed":
        if saved == race.placement:
            return f"You already typed this as race {number}."
        return f"You already typed this as race {number}, in {ordinal(saved)}, so that was kept."
    return f"Added to your mogi as race {number}."


def format_entry_confirmation(
    entry: RaceEntry, entries: list[RaceEntry], gamemode: int, show_races: bool = True
) -> str:
    """The reply after a race is added: its points, the total, and the races so far."""
    points = placement_points(gamemode, entry.placement)
    total = total_points(gamemode, [item.placement for item in entries])
    lines = [
        f"Race {entry.race_number}",
        entry.track_name,
        f"Placement : {entry.placement}",
        f"Points : +{points} (Total: {total})",
    ]
    if show_races:
        lines.extend(["", "Races", *format_race_lines(entries)])
    return "\n".join(lines)


def format_race_lines(entries: list[RaceEntry]) -> list[str]:
    """One "3: 1st (rMC1)" line per race."""
    return [f"{item.race_number}: {ordinal(item.placement)} ({item.track_abbr})" for item in entries]


def overlay_customise_notice(db: Database, user_id: int) -> str | None:
    """The customise page announcement, if the mogi just started is an older overlay user's first since the cutoff."""
    if not db.had_overlay_link_before(user_id, OVERLAY_MOVED_AT):
        return None
    if db.count_mogis_started_since(user_id, OVERLAY_NOTICE_SINCE) != 1:
        return None
    return OVERLAY_CUSTOMISE_NOTICE


def format_mogi_race_history(mogi_id: int, entries: list[RaceEntry]) -> str:
    lines = [f"Mogi #{mogi_id}", "Races"]
    lines.extend(format_race_lines(entries))
    return "\n".join(lines)


def format_local_datetime(timestamp: str, tz: tzinfo) -> str:
    """A stored UTC timestamp in the user's timezone, for places Discord date tags don't render
    (select menu options)."""
    try:
        return datetime.fromisoformat(timestamp).astimezone(tz).strftime("%d %b %Y, %H:%M")
    except ValueError:
        return timestamp[:10]


def format_mogi_option_label(mogi: MogiSummary) -> str:
    score = f"{mogi.total_points} pts" if mogi.races else "no races"
    return f"#{mogi.mogi_id} · {mogi.gamemode}p · {score}"


def format_mogi_option_description(mogi: MogiSummary, tz: tzinfo) -> str:
    parts = [format_local_datetime(mogi.created_at, tz)]
    if mogi.races < MAX_MOGI_RACES:
        parts.append(f"{mogi.races}/{MAX_MOGI_RACES} races")
    if mogi.average_placement is not None:
        parts.append(f"avg {mogi.average_placement:.1f}")
    parts.append(MOGI_STATUS_LABELS.get(mogi.status, mogi.status.title()).lower())
    return " · ".join(parts)[:100]


def format_placement_with_count(placement: int, placements: tuple[int, ...]) -> str:
    count = placements.count(placement)
    return ordinal(placement) if count == 1 else f"{ordinal(placement)} ×{count}"


def format_mogi_race_table(entries: list[RaceEntry], gamemode: int) -> str:
    width = max([len("Track")] + [len(item.track_abbr) for item in entries])
    lines = [f" #  {'Track':<{width}}  Place  Pts"]
    lines.extend(
        f"{item.race_number:>2}  {item.track_abbr:<{width}}  {ordinal(item.placement):>5}  "
        f"{placement_points(gamemode, item.placement):>3}"
        for item in entries
    )
    return "```\n" + "\n".join(lines) + "\n```"


def build_mogi_summary_embed(mogi: MogiSummary, entries: list[RaceEntry]) -> discord.Embed:
    """One mogi's score and races, for /view_mogi."""
    status = MOGI_STATUS_LABELS.get(mogi.status, mogi.status.title())
    lines = [f"{discord_date(mogi.created_at, 'f')} · {status}"]
    if not entries:
        lines.append("No races recorded yet.")

    embed = discord.Embed(
        title=f"Mogi #{mogi.mogi_id} · {mogi.gamemode}p",
        description="\n".join(lines),
        color=discord.Color.blurple(),
    )
    if mogi.placements:
        score = f"{mogi.total_points} pts"
        if mogi.races < MAX_MOGI_RACES:
            score += f" ({mogi.races}/{MAX_MOGI_RACES} races)"
        embed.add_field(name="Score", value=score, inline=True)
        embed.add_field(name="Avg place", value=f"{mogi.average_placement:.2f}", inline=True)
        embed.add_field(
            name="Best / worst",
            value=(
                f"{format_placement_with_count(min(mogi.placements), mogi.placements)} / "
                f"{format_placement_with_count(max(mogi.placements), mogi.placements)}"
            ),
            inline=True,
        )
    if entries:
        # A field rather than the description, so the race table sits below the stats above.
        embed.add_field(
            name="Races", value=format_mogi_race_table(entries, mogi.gamemode), inline=False
        )
    return embed


def format_race_edit_confirmation(mogi_id: int, result: RaceEntry) -> str:
    return "\n".join(
        [
            f"Updated mogi #{mogi_id} race {result.race_number}.",
            result.track_name,
            f"Placement : {result.placement}",
            f"Stored as: {result.track_abbr}",
        ]
    )


def guild_or_dm(interaction: discord.Interaction) -> int:
    """The guild ID the database methods take: the interaction's server, or DM_GUILD_ID in DMs."""
    return interaction.guild_id or DM_GUILD_ID


def is_bot_dm(interaction: discord.Interaction) -> bool:
    """Whether this is a DM with the bot itself, where only the user can see the messages."""
    return interaction.guild_id is None and interaction.context.dm_channel is True


def plural(count: int, noun: str) -> str:
    """A count with its noun, e.g. "1 race" or "1,234 mogis"."""
    return f"{count:,} {noun}" if count == 1 else f"{count:,} {noun}s"


def no_completed_mogis_message(gamemode: int) -> str:
    """The reply for a stats command when the user has no completed mogis in that gamemode."""
    return f"No completed {gamemode}p mogis yet."


def format_mogi_and_race_counts(mogis: int, races: int) -> str:
    return f"{plural(mogis, 'mogi')} and {plural(races, 'race')}"


def format_mogi_stopped_message(mogi_id: int, race_count: int) -> str:
    """The /mogi_stop reply for a mogi with fewer than 12 races."""
    if race_count == 0:
        return (
            f"**Mogi #{mogi_id} cancelled.** It had no races.\n"
            "Stopped it by mistake? Click **Undo** to carry on."
        )
    return "\n".join(
        [
            f"**Mogi #{mogi_id} stopped after {plural(race_count, 'race')}.** "
            f"With fewer than {MAX_MOGI_RACES}, it only counts toward your track stats.",
            "Stopped it by mistake? Click **Undo** to carry on.",
            "Don't want its races in your stats? Click **Delete**, or use `/delete_mogi` later.",
        ]
    )


def format_mogi_resumed_message(mogi_id: int, race_count: int) -> str:
    return f"**Mogi #{mogi_id} resumed.** Carry on from race {race_count + 1}."


def format_delete_all_warning(mogis: int, races: int) -> str:
    return "\n".join(
        [
            "⚠️ This permanently deletes **everything you've tracked, not just your current mogi**: "
            f"{format_mogi_and_race_counts(mogis, races)}. It can't be undone.",
            "To end your current mogi, use `/mogi_stop` instead.",
        ]
    )


def format_delete_all_confirmation(result: ResetUserDataResult) -> str:
    return f"Deleted {format_mogi_and_race_counts(result.mogis_deleted, result.races_deleted)}."


def format_track_stats_lines(stats: list[TrackStatsRow], label: str = "Track") -> list[str]:
    """The /track_stats table. Columns are padded to line up in Discord's code font."""
    if not stats:
        return []

    track_width = max(len(label), max(len(item.track_abbr) for item in stats))
    avg_width = 5  # fits "12.00"
    count_width = max(len("Count"), max(len(str(item.races)) for item in stats))
    best_width = max(len("Best"), max(len(str(item.best_placement)) for item in stats))
    worst_width = max(len("Worst"), max(len(str(item.worst_placement)) for item in stats))

    header = (
        f"{label:<{track_width}} | {'Avg':>{avg_width}} | {'Count':>{count_width}} | "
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


def format_mogi_stats_lines(stats: list[MogiStatsRow]) -> list[str]:
    """The /mogi_stats table. Columns are padded to line up in Discord's code font."""
    if not stats:
        return []

    mogi_width = max(len("Mogi"), max(len(str(item.mogi_id)) for item in stats))
    avg_width = 5  # fits "12.00"
    best_width = max(len("Best"), max(len(str(item.best_placement)) for item in stats))
    worst_width = max(len("Worst"), max(len(str(item.worst_placement)) for item in stats))
    points_width = max(len("Pts"), max(len(str(item.total_points)) for item in stats))

    header = (
        f"{'Mogi':>{mogi_width}} | {'Avg':>{avg_width}} | "
        f"{'Best':>{best_width}} | {'Worst':>{worst_width}} | {'Pts':>{points_width}}"
    )
    lines: list[str] = [header, "-" * len(header)]

    for item in stats:
        lines.append(
            f"{item.mogi_id:>{mogi_width}} | {item.average_placement:>{avg_width}.2f} | "
            f"{item.best_placement:>{best_width}} | {item.worst_placement:>{worst_width}} | "
            f"{item.total_points:>{points_width}}"
        )

    return lines


def build_mogi_stats_embeds(
    stats: list[MogiStatsRow],
    gamemode: int,
) -> list[discord.Embed]:
    """The /mogi_stats pages, with MOGI_STATS_PAGE_SIZE mogis on each."""
    pages = chunk_items(stats, MOGI_STATS_PAGE_SIZE)
    embeds: list[discord.Embed] = []

    for index, page in enumerate(pages):
        body = "```text\n" + "\n".join(format_mogi_stats_lines(page)) + "\n```"

        first = index * MOGI_STATS_PAGE_SIZE + 1
        last = first + len(page) - 1
        embed = discord.Embed(
            title=f"Mogi Stats ({gamemode}p)",
            description=body,
            color=discord.Color.blurple(),
        )
        embed.set_footer(text=f"Mogis {first}–{last} of {len(stats)} (oldest → newest)")
        embeds.append(embed)

    return embeds


def format_track_history_summary(points: list[TrackHistoryPoint]) -> str:
    """The text next to the /track_history chart. `points` go from oldest to newest."""
    placements = [point.placement for point in points]
    overall = sum(placements) / len(placements)
    lines = [
        f"Races: {len(placements)}",
        f"Average: {overall:.2f}",
        f"Best: {ordinal(min(placements))} · Worst: {ordinal(max(placements))}",
    ]

    if len(placements) > RECENT_RACES_WINDOW:
        recent = placements[-RECENT_RACES_WINDOW:]
        recent_avg = sum(recent) / len(recent)
        # A lower placement is better.
        trend = format_trend(overall - recent_avg, decimals=2)
        lines.append(f"Last {RECENT_RACES_WINDOW} average: {recent_avg:.2f} ({trend})")

    lines.append(f"Played: {points[0].played_at[:10]} → {points[-1].played_at[:10]}")
    return "\n".join(lines)


def format_mogi_history_summary(stats: list[MogiStatsRow]) -> str:
    """The text next to the /mogi_history chart. `stats` go from oldest to newest."""
    points = [item.total_points for item in stats]
    overall_points = sum(points) / len(points)
    best = max(stats, key=lambda item: item.total_points)
    worst = min(stats, key=lambda item: item.total_points)
    lines = [
        f"Mogis: {len(stats)}",
        f"Average: {overall_points:.1f} pts",
        f"Best: {best.total_points} pts (#{best.mogi_id}) · Worst: {worst.total_points} pts (#{worst.mogi_id})",
    ]

    recent_line = format_recent_points_trend(points)
    if recent_line is not None:
        lines.append(recent_line)

    first_played = stats[0].created_at[:10]
    last_played = (stats[-1].stopped_at or stats[-1].created_at)[:10]
    lines.append(f"Played: {first_played} → {last_played}")
    return "\n".join(lines)


def format_recent_points_trend(points: list[int]) -> str | None:
    """How the last RECENT_MOGIS_WINDOW mogis compare with the overall average, once there are
    more mogis than that."""
    if len(points) <= RECENT_MOGIS_WINDOW:
        return None
    overall = sum(points) / len(points)
    recent = points[-RECENT_MOGIS_WINDOW:]
    recent_avg = sum(recent) / len(recent)
    # Unlike placements, more points is better.
    trend = format_trend(recent_avg - overall, decimals=1)
    return f"Last {RECENT_MOGIS_WINDOW} average: {recent_avg:.1f} pts ({trend})"


def format_trend(improvement: float, decimals: int) -> str:
    """How a recent average compares with the overall one. A positive improvement is better."""
    delta = round(improvement, decimals)
    if delta > 0:
        return f"{delta:.{decimals}f} better than overall"
    if delta < 0:
        return f"{-delta:.{decimals}f} worse than overall"
    return "same as overall"


def discord_date(timestamp: str, style: str = "d") -> str:
    """A stored UTC timestamp as a Discord date tag, which each viewer sees in their own timezone.
    Style "d" is the date alone, "f" the date and time."""
    try:
        return f"<t:{int(datetime.fromisoformat(timestamp).timestamp())}:{style}>"
    except ValueError:
        return timestamp[:10]


def build_profile_embed(
    name: str,
    gamemode: int,
    mogis: list[MogiStatsRow],
    tracks: list[TrackStatsRow],
    avatar_url: str | None = None,
) -> discord.Embed:
    """The /profile summary. `mogis` is oldest first; `tracks` is best average placement first."""
    points = [item.total_points for item in mogis]
    races = sum(item.races for item in mogis)
    average_placement = sum(item.average_placement * item.races for item in mogis) / races
    best = max(mogis, key=lambda item: item.total_points)
    recent = points[-PROFILE_RECENT_MOGIS:]
    lines = [
        f"Mogis: {len(mogis)} · Races: {races}",
        f"Average: {sum(points) / len(points):.1f} pts · {average_placement:.2f} placement",
        f"Best mogi: {best.total_points} pts (#{best.mogi_id}, {discord_date(best.created_at)})",
        f"Last {len(recent)}: " + " · ".join(str(value) for value in recent) + " pts (oldest → newest)",
    ]
    recent_line = format_recent_points_trend(points)
    if recent_line is not None:
        lines.append(recent_line)

    embed = discord.Embed(
        title=f"{name}'s Profile ({gamemode}p)",
        description="\n".join(lines),
        color=discord.Color.blurple(),
    )
    if avatar_url is not None:
        embed.set_thumbnail(url=avatar_url)

    # A track raced once or twice says little, so only tracks with a few races are ranked.
    ranked = [item for item in tracks if item.races >= PROFILE_MIN_TRACK_RACES]
    if not ranked:
        embed.add_field(
            name="Tracks",
            value=f"Race a track {PROFILE_MIN_TRACK_RACES} times to see it ranked here.",
            inline=False,
        )
        return embed

    best_tracks = ranked[:PROFILE_TRACKS_SHOWN]
    # Worst first, and never repeating a track already listed as best.
    worst_tracks = ranked[PROFILE_TRACKS_SHOWN:][-PROFILE_TRACKS_SHOWN:][::-1]
    embed.add_field(name="Best tracks", value=format_profile_tracks(best_tracks), inline=True)
    if worst_tracks:
        embed.add_field(name="Worst tracks", value=format_profile_tracks(worst_tracks), inline=True)
    embed.set_footer(
        text=f"Tracks need {PROFILE_MIN_TRACK_RACES}+ races to be ranked. Routes aren't included."
    )
    return embed


def build_practice_embed(practice: Practice, gamemode: int) -> discord.Embed:
    """The /practice reply."""
    blocks = [
        f"**{number}. {track.track_name}** · {plural(round(track.points_lost), 'pt')} lost\n"
        f"{track.average_placement:.1f} avg place · {track.races} races"
        for number, track in enumerate(practice.tracks, start=1)
    ]
    embed = discord.Embed(
        title=f"Tracks to practise ({gamemode}p)",
        description="\n\n".join(blocks),
        color=discord.Color.blurple(),
    )
    embed.set_footer(
        text=f"Last {PRACTICE_DAYS} days · points lost compared with your average of "
        f"{practice.average_points:.1f} per race"
    )
    return embed


async def find_member_names(guild: discord.Guild, user_ids: list[int]) -> dict[int, str]:
    """The server display names of these users. Anyone no longer in the server is left out."""
    names: dict[int, str] = {}
    # Looking members up by ID works without the members intent.
    for ids in chunk_items(user_ids, MEMBER_LOOKUP_SIZE):
        members = await guild.query_members(user_ids=ids, limit=MEMBER_LOOKUP_SIZE, cache=False)
        names.update((member.id, member.display_name) for member in members)
    return names


def leaderboard_name(board_id: int) -> str:
    return "the global leaderboard" if board_id == DM_GUILD_ID else "this server's leaderboard"


def find_player(names: dict[int, str], text: str) -> int | None:
    """The player on a leaderboard with this user ID or name. None if there isn't exactly one."""
    text = text.strip()
    by_id = [user_id for user_id in names if str(user_id) == text]
    found = by_id or [user_id for user_id, name in names.items() if name.casefold() == text.casefold()]
    return found[0] if len(found) == 1 else None


def build_leaderboard_embed(
    standings: list[Standing], names: dict[int, str], gamemode: int, viewer_id: int, is_global: bool = False
) -> discord.Embed:
    """The top LEADERBOARD_SHOWN players, plus the viewer's own line if they're further down."""
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}

    def line(item: Standing) -> str:
        name = discord.utils.escape_markdown(names[item.user_id])
        place = medals.get(item.rank, f"**{item.rank}.**")
        return f"{place} **{name}** · {item.average_points:.1f} avg · {plural(item.mogis, 'mogi')}"

    lines = [line(item) for item in standings[:LEADERBOARD_SHOWN]]
    lines += ["\n" + line(item) for item in standings[LEADERBOARD_SHOWN:] if item.user_id == viewer_id]
    embed = discord.Embed(
        title=f"{'Global mogi' if is_global else 'Mogi'} leaderboard ({gamemode}p)",
        description="\n".join(lines) or "Nobody is ranked yet. Press **Join** to be on it.",
        color=discord.Color.blurple(),
    )
    embed.set_footer(
        text=f"{plural(len(standings), 'player')} · average score over the last {LEADERBOARD_DAYS} days · "
        f"at least {MIN_LEADERBOARD_MOGIS} mogis"
    )
    return embed


def format_leaderboard_invite(board_id: int) -> str:
    """Goes with the Join button on a "mogi saved" message, so it has to say who will see what."""
    viewers = "Anyone who uses Mogi Tracker" if board_id == DM_GUILD_ID else "People here"
    return (
        f"**New:** want to be on {leaderboard_name(board_id)}? {viewers} will be able to see your name and "
        "averages. See it first with `/leaderboard`."
    )


def format_leaderboard_joined(board_id: int, gamemode: int, mogis: int, already_on: bool = False) -> str:
    """The reply to Join. `mogis` is how many of the user's recent mogis count."""
    if already_on:
        text = f"You're already on {leaderboard_name(board_id)}."
    elif board_id == DM_GUILD_ID:
        text = (
            "You're on the global leaderboard. **Anyone who uses Mogi Tracker** can see your name and averages, "
            "and others on it can compare with you using `/compare` in DMs."
        )
    else:
        text = (
            "You're on this server's leaderboard. People here can see your averages, and others on it can "
            "compare with you using `/compare`."
        )
    if not already_on:
        text += " To come off it, use `/leaderboard` and press **Leave**."
    missing = MIN_LEADERBOARD_MOGIS - mogis
    if missing > 0:
        text += (
            f"\n\nYou'll be ranked once you've completed {MIN_LEADERBOARD_MOGIS} {gamemode}p mogis in "
            f"{LEADERBOARD_DAYS} days: {missing} more to go."
        )
    return text


def build_compare_embed(
    names: tuple[str, str],
    summaries: tuple[PlayerSummary, PlayerSummary],
    tracks: tuple[list[TrackGap], list[TrackGap]],
    gamemode: int,
) -> discord.Embed:
    """`tracks` is where the first player is ahead, then where the second is."""
    first, second = summaries
    columns = [compare_column_name(name) for name in names]
    bold = [f"**{discord.utils.escape_markdown(name)}**" for name in names]
    blocks = [
        compare_table(
            ["", *columns],
            [
                ["Avg score", f"{first.average_points:.1f}", f"{second.average_points:.1f}"],
                ["Avg place", f"{first.average_placement:.2f}", f"{second.average_placement:.2f}"],
                ["Best score", str(first.best_points), str(second.best_points)],
                ["Mogis", str(first.mogis), str(second.mogis)],
            ],
        ),
        f"**Last {COMPARE_RECENT_MOGIS} mogis** (oldest → newest)",
        *(
            f"{name}: " + " · ".join(str(points) for points in summary.recent_points)
            for name, summary in zip(bold, summaries)
        ),
        "",
    ]
    for name, gaps in zip(bold, tracks):
        if gaps:
            rows = [[gap.track_abbr, f"{gap.first_average:.2f}", f"{gap.second_average:.2f}"] for gap in gaps]
            blocks += [f"{name} is ahead on", compare_table(["Track", *columns], rows)]
    shared = any(tracks)
    if not shared:
        blocks.append(f"No tracks to compare yet: you both need {MIN_COMPARE_RACES} races on one.")
    embed = discord.Embed(
        title=" vs ".join(discord.utils.escape_markdown(name) for name in names) + f" ({gamemode}p)",
        description="\n".join(blocks),
        color=discord.Color.blurple(),
    )
    embed.set_footer(
        text=f"All time · tracks show average place, where you've both raced at least {MIN_COMPARE_RACES} times"
        if shared
        else "All time"
    )
    return embed


def compare_column_name(name: str) -> str:
    """A name short enough for a table column, and unable to close the code block it's in."""
    name = name.replace("`", "'")
    return name if len(name) <= COMPARE_NAME_LENGTH else name[: COMPARE_NAME_LENGTH - 1] + "…"


def compare_table(header: list[str], rows: list[list[str]]) -> str:
    lines = [
        f"{label:<10} {first:>{COMPARE_NAME_LENGTH}} {second:>{COMPARE_NAME_LENGTH}}"
        for label, first, second in [header, *rows]
    ]
    return "```\n" + "\n".join(lines) + "\n```"


def format_profile_tracks(tracks: list[TrackStatsRow]) -> str:
    return "\n".join(
        f"**{item.track_abbr}** {item.average_placement:.2f} avg · {item.races} races"
        for item in tracks
    )


# --- Suggestions while typing a track ---

def _matches_track(needle: str, abbr: str) -> bool:
    return needle in abbr.lower() or needle in TRACK_NAMES[abbr].lower()


def _starts_with_track(needle: str, abbr: str) -> bool:
    return abbr.lower().startswith(needle) or TRACK_NAMES[abbr].lower().startswith(needle)


def match_course_choices(query: str, limit: int = AUTOCOMPLETE_LIMIT) -> list[tuple[str, str]]:
    """Tracks and routes that match what's been typed so far, as (abbreviation, name). The best matches come first."""
    parts = ROUTE_SEPARATOR.split(query.lstrip(), maxsplit=1)
    if len(parts) == 2:
        start, end = parts[0].strip().lower(), parts[1].strip().lower()
        routes = [
            (origin, destination)
            for origin, destination in ROUTES
            if _matches_track(start, origin) and _matches_track(end, destination)
        ]
        routes.sort(key=lambda route: not _starts_with_track(start, route[0]))
        return [
            (route_abbr(origin, destination), route_full_name(origin, destination))
            for origin, destination in routes[:limit]
        ]

    needle = query.strip().lower()
    matches = [
        (abbr, name)
        for abbr, name in ALL_COURSES
        if needle in abbr.lower() or needle in name.lower()
    ]
    matches.sort(
        key=lambda item: not (
            item[0].lower().startswith(needle) or item[1].lower().startswith(needle)
        )
    )
    return matches[:limit]


async def course_autocomplete(
    interaction: discord.Interaction,
    current: str,
) -> list[app_commands.Choice[str]]:
    """The list Discord shows while someone types a track in a slash command."""
    return [
        app_commands.Choice(name=f"{abbr} — {name}"[:100], value=abbr)
        for abbr, name in match_course_choices(current)
    ]


# --- Help, and the rest ---

def build_help_embeds(auto_mode: bool = False) -> list[discord.Embed]:
    """The /help pages, made from HELP_COMMANDS."""
    commands = list(HELP_COMMANDS)
    if auto_mode:
        overlay = next(index for index, item in enumerate(commands) if item.name == "overlay")
        commands.insert(overlay + 1, AUTO_MODE_HELP)
    pages = chunk_items(commands, HELP_PAGE_SIZE)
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


def format_status(mogis: int, servers: int, users: int) -> str:
    """The bot's custom status, e.g. "Tracked 1,234 mogis · 12 servers · 40 users"."""
    return f"Tracked {plural(mogis, 'mogi')} · {plural(servers, 'server')} · {plural(users, 'user')}"


def chunk_items(items: list[T], page_size: int) -> list[list[T]]:
    """Split a list into pages."""
    if page_size <= 0:
        raise ValueError("page_size must be greater than 0")
    return [items[i : i + page_size] for i in range(0, len(items), page_size)]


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

    bot = MogiTrackerBot(database, settings.command_guild_id, settings.overlay)
    bot.run(settings.token)

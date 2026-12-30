"""The admin page's data (/dashboard/admin): every user's activity, for the Discord accounts in ADMIN_USER_IDS.
dashboard.py serves it and checks who's asking. The page itself is in admin_page.py."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from mogi_tracker.database import Database

NAME_CACHE_SECONDS = 24 * 3600
NAME_LOOKUPS_AT_ONCE = 5
# Names not found by then show as unknown, and the next refresh carries on from there.
NAME_LOOKUP_SECONDS = 20


@dataclass(frozen=True)
class UserName:
    """A Discord user's display name and username."""

    name: str
    username: str


@dataclass(frozen=True)
class AdminSource:
    """What the admin page needs from Discord. The bot provides it; tests and the preview use made-up ones."""

    fetch_name: Callable[[int], Awaitable[UserName]]
    # [{"id", "name", "members"}]
    fetch_servers: Callable[[], Awaitable["list[dict[str, Any]]"]]
    command_names: Callable[[], "list[str]"]


class AdminData:
    """Collects everything for the admin page. Names are remembered for a while, since asking Discord is slow."""

    def __init__(self, db: Database, source: AdminSource) -> None:
        self.db = db
        self.source = source
        self._names: dict[int, tuple[float, UserName]] = {}

    async def load(self) -> dict[str, Any]:
        """All the page's data, with names for everyone in it."""
        # In a thread, because these read every user's races and the bot has to keep answering meanwhile.
        data = await asyncio.to_thread(self._read_database)
        user_ids = [int(user["id"]) for user in data["users"]]
        # Someone can use a command or hit an error before tracking their first mogi.
        user_ids += [int(error["user"]) for error in data["errors"] if error["user"] is not None]
        user_ids += [int(report["user"]) for report in data["reports"]]
        user_ids += [int(user) for _, _, user, *_ in data["usage"]]
        names, servers = await asyncio.gather(self._find_names(list(dict.fromkeys(user_ids))), self._servers())
        for user in data["users"]:
            found = names.get(int(user["id"]))
            user["name"] = found.name if found else None
            user["username"] = found.username if found else None
        for error in data["errors"]:
            found = names.get(int(error["user"])) if error["user"] is not None else None
            error["name"] = found.name if found else None
        for report in data["reports"]:
            found = names.get(int(report["user"]))
            report["name"] = found.name if found else None
        # The usage rows are short lists, so their names come separately: {user: [name, username]}.
        data["names"] = {
            user: [names[int(user)].name, names[int(user)].username]
            for user in {row[2] for row in data["usage"]} if int(user) in names
        }
        return {**data, "servers": servers, "commands": sorted(self.source.command_names())}

    def _read_database(self) -> dict[str, Any]:
        return {
            "users": self.db.get_all_users(),
            "mogis": self.db.get_all_mogi_starts(),
            "usage": self.db.get_command_usage(),
            "tracks": self.db.get_all_track_totals(),
            "errors": self.db.get_all_errors(),
            "reports": self.db.get_all_auto_reports(),
        }

    async def _servers(self) -> list[dict[str, Any]]:
        try:
            return await self.source.fetch_servers()
        except Exception:
            logging.exception("Could not list the servers for the admin page")
            return []

    async def _find_names(self, user_ids: list[int]) -> dict[int, UserName]:
        """Each user's name. Anyone who can't be looked up is left out."""
        now = time.monotonic()
        self._names = {
            user_id: entry for user_id, entry in self._names.items() if now - entry[0] < NAME_CACHE_SECONDS
        }
        slots = asyncio.Semaphore(NAME_LOOKUPS_AT_ONCE)

        async def look_up(user_id: int) -> None:
            async with slots:
                try:
                    self._names[user_id] = (time.monotonic(), await self.source.fetch_name(user_id))
                except Exception as error:  # one failed lookup shouldn't hide everyone else
                    logging.warning("Could not look up user %s for the admin page: %s", user_id, error)

        tasks = [asyncio.ensure_future(look_up(user_id)) for user_id in user_ids if user_id not in self._names]
        if tasks:
            try:
                await asyncio.wait(tasks, timeout=NAME_LOOKUP_SECONDS)
            finally:
                for task in tasks:
                    task.cancel()
        return {user_id: entry[1] for user_id, entry in self._names.items()}

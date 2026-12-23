"""Sends races to the bot, one at a time and in order. Runs in its own thread, so a slow connection never holds up
the watching, and keeps trying until the bot answers."""

from __future__ import annotations

import json
import queue
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any, Callable

DEFAULT_URL = "https://overlay.mogitracker.com"
# Cloudflare blocks Python's default name.
USER_AGENT = "MogiTracker-AutoMode"
TIMEOUT_SECONDS = 30
FIRST_WAIT, LONGEST_WAIT = 3.0, 30.0
INDENT = " " * 9


class Refused(Exception):
    """The bot answered, but won't take this however often it's sent."""


@dataclass(frozen=True)
class SentRace:
    race_id: str
    track: str
    place: int
    started: float
    finished: float


class Sender:
    def __init__(
        self,
        url: str,
        key: str,
        show: Callable[[str], None],
        clock: Callable[[], float] = time.monotonic,
        first_wait: float = FIRST_WAIT,
    ) -> None:
        self._url = url.rstrip("/")
        self._key = key
        self._show = show
        # The clock that `started` and `finished` were read from.
        self._clock = clock
        self._first_wait = first_wait
        self._races: queue.Queue[SentRace] = queue.Queue()
        self._key_refused = False

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def send(self, track: str, place: int, started: float, finished: float) -> None:
        # The ID stays the same on every try, so the bot can tell a repeat from a new race.
        self._races.put(SentRace(uuid.uuid4().hex, track, place, started, finished))

    @property
    def unsent(self) -> int:
        return self._races.unfinished_tasks

    def _run(self) -> None:
        self._try(self._check)
        while True:
            race = self._races.get()
            self._try(lambda: self._send(race))
            self._races.task_done()

    def _try(self, action: Callable[[], None]) -> None:
        """Runs `action` until the bot has answered."""
        wait = self._first_wait
        while True:
            try:
                action()
                return
            except Refused as error:
                self._show(f"{INDENT}{error}")
                return
            except (OSError, ValueError):  # no connection, a server error, or an answer that isn't the bot's
                if wait == self._first_wait:
                    self._show(f"{INDENT}Can't reach the bot. Trying again until it answers...")
                time.sleep(wait)
                wait = min(wait * 2, LONGEST_WAIT)

    def _check(self) -> None:
        mogi = self._request("/auto/check")["mogi"]
        if mogi is None:
            self._show("Connected to the bot. Run /mogi_start in Discord before race 1.")
        elif mogi["gamemode"] != 12:
            self._show("Connected to the bot, but your current mogi is 24p. Auto mode only works in 12p.")
        else:
            self._show(f"Connected to the bot. Your mogi has {mogi['races']} of 12 races.")

    def _send(self, race: SentRace) -> None:
        if self._key_refused:
            raise Refused("Not sent, because the bot didn't accept BOT_KEY. Type this race in Discord.")
        now = self._clock()
        body = {
            "id": race.race_id,
            "track": race.track,
            "placement": race.place,
            "started_ago": max(0.0, now - race.started),
            "finished_ago": max(0.0, now - race.finished),
        }
        self._show(f"{INDENT}{self._request('/auto/race', body)['message']}")

    def _request(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        request = urllib.request.Request(
            self._url + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self._key}",
                "User-Agent": USER_AGENT,
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                answer = json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 401:
                self._key_refused = True
                raise Refused(
                    "The bot didn't accept BOT_KEY. Make a new key on the dashboard, put it in settings.env, "
                    "then restart this window."
                )
            if error.code == 429 or error.code >= 500:
                raise
            raise Refused(f"The bot refused this (error {error.code}). Type this race in Discord.")
        if not isinstance(answer, dict):
            raise ValueError("not the bot's answer")
        return answer

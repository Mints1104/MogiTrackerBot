"""Races sent from auto mode to the bot, over a real local connection."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterator
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient

import bot as bot_module
from auto_mode.sender import Sender
from bot import MogiTrackerBot
from mogi_tracker.auto_races import parse_auto_race
from mogi_tracker.database import MAX_MOGI_RACES, ActiveMogi, Database
from mogi_tracker.overlay import create_overlay_app
from tests.test_admin import run_as
from tests.test_dashboard import USER, log_in

SERVER, CHANNEL = 500, 600
PAGE = {"Origin": "http://127.0.0.1"}


class Setup:
    """The bot with a server for auto mode, a fake Discord channel, and auto mode's sender."""

    def __init__(self, folder: Path) -> None:
        self.db = Database(str(folder / "auto.db"))
        self.db.initialize()
        self.bot = MogiTrackerBot(self.db, None)
        self.channel = SimpleNamespace(send=AsyncMock())
        self.bot.get_partial_messageable = MagicMock(return_value=self.channel)
        self.bot.fetch_user = AsyncMock(return_value=SimpleNamespace(id=USER, display_name="Me", name="me"))
        # Statuses to answer the next requests with, after the bot has handled them.
        self.failures: list[int] = []
        self.lines: list[str] = []
        self.now = 1000.0
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self.url = asyncio.run_coroutine_threadsafe(self._serve(), self._loop).result(10)
        self.sender = self.make_sender(self.db.create_auto_key(USER))

    async def _serve(self) -> str:
        app = create_overlay_app(self.db, "", on_auto_race=self.bot.add_auto_race)

        @web.middleware
        async def fail(request: web.Request, handler: Any) -> web.StreamResponse:
            response = await handler(request)
            return web.Response(status=self.failures.pop(0)) if self.failures else response

        app.middlewares.append(fail)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        return f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"

    def close(self) -> None:
        asyncio.run_coroutine_threadsafe(self.runner.cleanup(), self._loop).result(10)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(10)
        self._loop.close()

    def make_sender(self, key: str) -> Sender:
        sender = Sender(self.url, key, self.lines.append, clock=lambda: self.now, first_wait=0.01)
        sender.start()
        self.wait(lambda: self.lines)
        return sender

    def wait(self, done: Callable[[], Any]) -> None:
        deadline = time.monotonic() + 20
        while not done():
            assert time.monotonic() < deadline, self.lines
            time.sleep(0.005)

    def start_mogi(self, gamemode: int = 12) -> int:
        mogi_id, _ = self.db.create_mogi_or_get_active(SERVER, USER, gamemode, CHANNEL)
        with sqlite3.connect(self.db.db_path) as conn:  # so races that took minutes fit inside it
            conn.execute("UPDATE mogis SET created_at = '2026-01-01T00:00:00+00:00' WHERE id = ?", (mogi_id,))
        return mogi_id

    def send(self, track: str, place: int) -> str:
        """Sends a race that has just finished, and returns what the window then says."""
        self.lines.clear()
        self.sender.send(track, place, self.now - 150, self.now)
        self.wait(lambda: not self.sender.unsent)
        return self.lines[-1].strip()

    def races(self, mogi_id: int) -> list[tuple[str, int]]:
        return [(entry.track_abbr, entry.placement) for entry in self.db.list_entries(mogi_id)]

    def posts(self) -> list[str]:
        return [call.args[0] for call in self.channel.send.await_args_list]


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Setup]:
    monkeypatch.setattr(bot_module, "render_recap_card", lambda recap, names: b"png")
    made = Setup(tmp_path)
    yield made
    made.close()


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
        setup.send("Faraway Oasis", 1)

    assert setup.db.get_mogi_for_user(0, USER, mogi_id).status == "COMPLETED"
    assert len(setup.posts()) == MAX_MOGI_RACES + 1
    assert "has been saved successfully. Total: 180 pts" in setup.posts()[-1]
    assert isinstance(setup.channel.send.await_args.kwargs["file"], discord.File)


@pytest.mark.parametrize("races_before", [0, MAX_MOGI_RACES - 1])
def test_a_lost_answer_never_adds_a_race_twice(setup: Setup, races_before: int) -> None:
    mogi_id = setup.start_mogi()
    for _ in range(races_before):
        setup.db.add_race_entry(mogi_id, "BC", 5)
    setup.failures = [502, 503]

    assert setup.send("Faraway Oasis", 3) == f"Added to your mogi as race {races_before + 1}."

    assert setup.lines[0].strip().startswith("Can't reach the bot.") and len(setup.lines) == 2
    assert setup.races(mogi_id) == [("BC", 5)] * races_before + [("FO", 3)]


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
    setup.send("Faraway Oasis", 2)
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
    setup.lines.clear()
    setup.sender.send("Faraway Oasis", 3, setup.now - 400, setup.now - 250)
    setup.wait(lambda: not setup.sender.unsent)
    assert "finished before you started" in setup.lines[-1]
    assert setup.races(fresh) == [] and setup.posts() == []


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


def test_a_replaced_key_stops_working(setup: Setup) -> None:
    mogi_id = setup.start_mogi()
    new_key = setup.db.create_auto_key(USER)

    assert setup.send("Faraway Oasis", 3).startswith("The bot didn't accept BOT_KEY.")
    assert setup.send("Bowser's Castle", 3).startswith("Not sent, because the bot didn't accept BOT_KEY.")
    assert setup.races(mogi_id) == []

    setup.lines.clear()
    setup.sender = setup.make_sender(new_key)
    assert setup.lines == ["Connected to the bot. Your mogi has 0 of 12 races."]
    assert setup.send("Faraway Oasis", 3) == "Added to your mogi as race 1."
    with sqlite3.connect(setup.db.db_path) as conn:
        assert new_key not in str(conn.execute("SELECT * FROM auto_keys").fetchall())


def test_a_key_only_reaches_its_own_users_mogi(setup: Setup) -> None:
    others, _ = setup.db.create_mogi_or_get_active(SERVER, USER + 1, 12, CHANNEL)

    assert setup.send("Faraway Oasis", 3).startswith("Not added: you have no mogi running.")
    assert setup.races(others) == []


GOOD = {"id": "a" * 32, "track": "Faraway Oasis", "placement": 3, "started_ago": 150.5, "finished_ago": 0}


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
    race = {**GOOD, "gamemode": 24, "track": "Boo Cinema → Acorn Heights", "placement": 21}

    assert setup.sender._request("/auto/race", race) == {"status": "saved", "message": "Added to your mogi as race 1."}
    assert setup.races(mogi_id) == [("BCi→AH", 21)]
    [post] = setup.posts()
    assert "Boo Cinema → Acorn Heights\nPlacement : 21\nPoints : +3" in post

    [reply] = setup.bot.record_race_entry(ActiveMogi(mogi_id, 24), "bci > ah", 20)
    assert reply.startswith("Changed the race auto mode added, from 21st.")
    assert setup.races(mogi_id) == [("BCi→AH", 20)]


def test_a_24p_race_is_not_added_to_a_12p_mogi(setup: Setup) -> None:
    mogi_id = setup.start_mogi()
    answer = setup.sender._request("/auto/race", {**GOOD, "gamemode": 24})
    assert answer["message"] == "Not added: your current mogi is 12p, and this race was 24p."
    assert setup.races(mogi_id) == []


def test_the_owner_can_make_replace_and_delete_a_key(tmp_path: Path) -> None:
    db = Database(str(tmp_path / "keys.db"))
    db.initialize()

    async def scenario(client: TestClient) -> None:
        path = "/dashboard/api/auto_key"
        page = {"Origin": str(client.make_url("/")).rstrip("/")}
        assert (await client.get(path)).status == 401
        await log_in(client)
        assert (await (await client.get(path)).json()) == {"created": None}
        assert (await client.post(path, headers={"Origin": "https://evil.example"})).status == 403
        first = (await (await client.post(path, headers=page)).json())["key"]
        second = (await (await client.post(path, headers=page)).json())["key"]
        assert db.get_auto_key_user(first) is None and db.get_auto_key_user(second) == USER
        assert set(await (await client.get(path)).json()) == {"created"}
        await client.delete(path, headers=page)
        assert db.get_auto_key_user(second) is None

    run_as(db, scenario, frozenset({USER}))


def test_other_users_cannot_make_a_key(tmp_path: Path) -> None:
    db = Database(str(tmp_path / "keys.db"))
    db.initialize()

    async def scenario(client: TestClient) -> None:
        await log_in(client)
        page = {"Origin": str(client.make_url("/")).rstrip("/")}
        for method in ("get", "post", "delete"):
            assert (await getattr(client, method)("/dashboard/api/auto_key", headers=page)).status == 404
        assert db.get_auto_key_created(USER) is None

    run_as(db, scenario, frozenset({USER + 1}))


def test_older_databases_get_the_new_columns(tmp_path: Path) -> None:
    db = Database(str(tmp_path / "old.db"))
    db.initialize()
    with sqlite3.connect(db.db_path) as conn:
        conn.execute("DROP INDEX idx_race_entries_auto_id")
        conn.execute("ALTER TABLE race_entries DROP COLUMN auto_id")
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


def test_the_recorded_2v2_ends_up_in_the_bot(setup: Setup) -> None:
    from tests.test_auto_mode import SAMPLES, sample_frame

    if not (SAMPLES / "pairs_races.json").exists():
        pytest.skip("needs the recorded pictures")
    from auto_mode import watch

    mogi_id = setup.start_mogi()
    setup.lines.clear()
    with watch.TextReader() as reader:
        watcher = watch.Watcher(reader.read, setup.lines.append, setup.sender.send)
        watcher.teams.team_size = 2
        for number in range(1, 13):
            for step, path in enumerate(sorted(SAMPLES.glob(f"pairs{number:02d}_map_*"))):
                setup.now = number * 200 + step / 4
                watcher.look(sample_frame(path, 840, 205), setup.now)
            for step, path in enumerate(sorted(SAMPLES.glob(f"pairs{number:02d}_result_*"))):
                setup.now = number * 200 + 150 + step / 4
                watcher.look(sample_frame(path, 840, 20), setup.now)
            setup.wait(lambda: not setup.sender.unsent)
    names = {row.track_name: row.placement for row in setup.db.list_entries(mogi_id)}
    assert list(names.items()) == [tuple(race) for race in json.loads((SAMPLES / "pairs_races.json").read_text())]
    assert setup.db.get_mogi_for_user(0, USER, mogi_id).status == "COMPLETED"
    assert "Total: 98 pts" in setup.posts()[-1]

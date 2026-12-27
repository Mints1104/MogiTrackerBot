from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from bot import MogiTrackerBot
from mogi_tracker.config import OverlaySettings, load_overlay_settings
from mogi_tracker.database import MAX_MOGI_RACES, Database, OverlayLook
from mogi_tracker.overlay import OVERLAY_VERSION, build_overlay_state, create_overlay_app, overlay_url

USER = 77
DEFAULT_LOOK = {"style": "classic", "opacity": None, "show_points": True, "teams": "off"}
PNG = b"\x89PNG\r\n\x1a\nfake"


def build_db(tmp_path: Path) -> Database:
    db = Database(str(tmp_path / "overlay.db"))
    db.initialize()
    return db


def complete_mogi(db: Database, placement: int = 1) -> int:
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    for _ in range(MAX_MOGI_RACES):
        db.add_race_entry(mogi_id, "FO", placement)
    db.stop_mogi(mogi_id)
    return mogi_id


def test_overlay_token_is_stable_until_rotated(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    token = db.get_overlay_token(USER)

    assert db.get_overlay_token(USER) == token
    assert db.get_overlay_user(token) == USER
    rotated = db.get_overlay_token(USER, rotate=True)
    assert rotated != token
    assert db.get_overlay_user(token) is None
    assert db.get_overlay_user(rotated) == USER


def test_overlay_look_is_saved_per_user_and_survives_a_token_reset(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    assert db.get_overlay_look(USER) == OverlayLook("classic", None, True)

    look = OverlayLook("hud", 0, False)
    db.set_overlay_look(USER, look)
    db.get_overlay_token(USER, rotate=True)
    db.initialize()

    assert db.get_overlay_look(USER) == look
    assert db.get_overlay_look(USER + 1) == OverlayLook()
    db.set_overlay_look(USER, OverlayLook())
    assert db.get_overlay_look(USER) == OverlayLook()


def test_overlay_state_is_empty_without_mogis(tmp_path: Path) -> None:
    assert build_overlay_state(build_db(tmp_path), USER) == {"mogi": None, "settings": DEFAULT_LOOK}


def test_overlay_state_shows_active_mogi_with_routes_and_points(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    complete_mogi(db)
    active_id, _ = db.create_mogi_or_get_active(0, USER, 24)
    db.add_race_entry(active_id, "CC", 1)
    db.add_race_entry(active_id, "WS→rKTB", 5)

    mogi = build_overlay_state(db, USER)["mogi"]

    assert mogi["id"] == active_id
    assert mogi["active"] is True
    assert mogi["gamemode"] == 24
    assert mogi["max_races"] == 12
    assert mogi["total_points"] == 15 + 9
    assert mogi["races"] == [
        {"number": 1, "name": "Crown City", "tracks": ["CC"], "route": False, "placement": 1, "points": 15},
        {
            "number": 2,
            "name": "Whistlestop Summit → Koopa Troopa Beach",
            "tracks": ["WS", "rKTB"],
            "route": True,
            "placement": 5,
            "points": 9,
        },
    ]


def test_overlay_state_falls_back_to_the_latest_finished_or_stopped_mogi(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    complete_mogi(db, placement=3)
    completed_id = complete_mogi(db, placement=2)
    stopped_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    db.add_race_entry(stopped_id, "FO", 1)
    db.stop_mogi(stopped_id)
    # Stopped with no races, so there's nothing to show.
    empty_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    db.stop_mogi(empty_id)

    mogi = build_overlay_state(db, USER)["mogi"]
    assert mogi["id"] == stopped_id
    assert mogi["active"] is False
    assert mogi["total_points"] == 15

    db.soft_delete_mogi_for_user(0, USER, stopped_id)
    mogi = build_overlay_state(db, USER)["mogi"]
    assert mogi["id"] == completed_id
    assert mogi["active"] is False
    assert mogi["total_points"] == 12 * 12


def run_client(db: Database, icons_dir: Path, scenario) -> None:
    async def main() -> None:
        client = TestClient(TestServer(create_overlay_app(db, str(icons_dir))))
        await client.start_server()
        try:
            await scenario(client)
        finally:
            await client.close()

    asyncio.run(main())


def test_overlay_routes_require_a_valid_token(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    token = db.get_overlay_token(USER)

    async def scenario(client: TestClient) -> None:
        page = await client.get(f"/overlay/{token}")
        assert page.status == 200
        assert "text/html" in page.headers["Content-Type"]
        html = await page.text()
        assert "state.json" in html
        # The page reloads itself when the version in state.json isn't its own.
        assert f'VERSION = "{OVERLAY_VERSION}"' in html

        state = await client.get(f"/overlay/{token}/state.json")
        assert state.status == 200
        assert state.headers["Cache-Control"] == "no-store"
        assert await state.json() == {"mogi": None, "settings": DEFAULT_LOOK, "can_show_teams": False, "new_team_styles": False, "version": OVERLAY_VERSION}

        assert (await client.get("/overlay/not-a-token")).status == 404
        assert (await client.get("/overlay/not-a-token/state.json")).status == 404

    run_client(db, tmp_path, scenario)


def test_overlay_settings_can_be_saved(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    token = db.get_overlay_token(USER)
    look = {"style": "hud", "opacity": 0, "show_points": False, "teams": "compact"}
    bad = [
        [], {}, {**look, "style": "neon"}, {**look, "style": []}, {**look, "opacity": 101}, {**look, "opacity": -1},
        {**look, "opacity": True}, {**look, "opacity": "50"}, {**look, "show_points": 1},
        {**look, "teams": "huge"}, {**look, "teams": []},
    ]

    async def scenario(client: TestClient) -> None:
        url = f"/overlay/{token}/settings"
        saved = await client.put(url, json=look)
        assert saved.status == 200
        assert await saved.json() == look
        for teams in ("off", "row", "full", "full_compact", "compact"):
            assert (await (await client.put(url, json={**look, "teams": teams})).json())["teams"] == teams
        for data in bad:
            assert (await client.put(url, json=data)).status == 400, data
        assert (await client.put(url, data="not json")).status == 400
        assert (await client.put(url, data=bytes([255]))).status == 400
        assert (await client.put(url, data="[" * 100_000)).status == 400
        bad_charset = {"Content-Type": "application/json; charset=nonsense"}
        assert (await client.put(url, data="{}", headers=bad_charset)).status == 400
        state = await (await client.get(f"/overlay/{token}/state.json")).json()
        assert state["settings"] == look
        assert (await client.put("/overlay/not-a-token/settings", json=look)).status == 404

    run_client(db, tmp_path, scenario)


def test_team_scores_show_while_auto_mode_follows_the_mogi(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    teams = [{"tag": "D", "points": 20, "own": False}, {"tag": "M", "points": 14, "own": True}]
    shown = lambda: build_overlay_state(db, USER)["mogi"]["teams"]  # noqa: E731
    assert shown() is None

    db.add_race_entry(mogi_id, "FO", 1)
    assert not db.set_team_scores(USER + 1, mogi_id, 1, teams)
    assert db.set_team_scores(USER, mogi_id, 1, teams)
    assert shown() == {"races": 1, "teams": teams}
    db.add_race_entry(mogi_id, "FO", 1)  # its team scores come a moment later
    assert shown() == {"races": 1, "teams": teams}
    db.add_race_entry(mogi_id, "FO", 1)
    assert shown() is None

    db.set_team_scores(USER, mogi_id, 3, teams)
    assert shown()["races"] == 3
    db.set_team_scores(USER, mogi_id, 3, None)
    assert shown() is None


def test_overlay_settings_saved_before_team_scores_still_work(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    with sqlite3.connect(db.db_path) as conn:
        conn.execute("ALTER TABLE overlay_settings DROP COLUMN teams")
        conn.execute("INSERT INTO overlay_settings VALUES (?, 'hud', 50, 0)", (str(USER),))
    db.initialize()
    assert db.get_overlay_look(USER) == OverlayLook("hud", 50, False, "off")


def test_customise_page_requires_a_valid_token(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    token = db.get_overlay_token(USER)

    async def scenario(client: TestClient) -> None:
        page = await client.get(f"/overlay/{token}/customise")
        assert page.status == 200
        assert page.headers["Cache-Control"] == "no-store"
        assert page.headers["Referrer-Policy"] == "no-referrer"
        html = await page.text()
        assert token not in html
        assert 'id="copy" aria-label="Copy race bar link"' in html and 'id="copy-teams"' in html
        assert (await client.get("/overlay/not-a-token/customise")).status == 404

    run_client(db, tmp_path, scenario)


def test_overlay_serves_only_known_track_icons(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    icons = tmp_path / "icons"
    icons.mkdir()
    (icons / "FO.png").write_bytes(PNG)
    (icons / "secret.png").write_bytes(PNG)

    async def scenario(client: TestClient) -> None:
        icon = await client.get("/icons/FO.png?v=2")
        assert icon.status == 200
        assert await icon.read() == PNG
        assert icon.headers["Cache-Control"] == "no-cache"
        revalidated = await client.get("/icons/FO.png", headers={"If-None-Match": icon.headers["ETag"]})
        assert revalidated.status == 304
        assert (await client.get("/icons/CC.png")).status == 404
        assert (await client.get("/icons/secret.png")).status == 404
        assert (await client.get("/icons/..%2Foverlay.png")).status == 404

    run_client(db, icons, scenario)


def test_overlay_settings_from_env(monkeypatch) -> None:
    monkeypatch.setenv("OVERLAY_PORT", "9000")
    monkeypatch.setenv("OVERLAY_PUBLIC_URL", "http://203.0.113.5:9000/")
    settings = load_overlay_settings()

    assert settings == OverlaySettings("0.0.0.0", 9000, "http://203.0.113.5:9000/", "overlay_icons")
    assert overlay_url(settings, "abc") == "http://203.0.113.5:9000/overlay/abc"

    monkeypatch.setenv("OVERLAY_PORT", "0")
    assert load_overlay_settings() is None


def test_overlay_link_message(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    settings = OverlaySettings("0.0.0.0", 8080, "http://203.0.113.5:8080", "overlay_icons")

    assert MogiTrackerBot(db, None).overlay_link_message(USER, reset=False) == (
        "The stream overlay isn't turned on for this bot."
    )

    bot = MogiTrackerBot(db, None, settings)
    message = bot.overlay_link_message(USER, reset=False)
    token = db.get_overlay_token(USER)
    assert f"<http://203.0.113.5:8080/overlay/{token}>" in message
    assert f"<http://203.0.113.5:8080/overlay/{token}/customise>" in message
    assert "?opacity" not in message
    assert len(message) <= 2000

    reset_message = bot.overlay_link_message(USER, reset=True)
    assert reset_message.startswith("Your new overlay link")
    assert db.get_overlay_token(USER) != token

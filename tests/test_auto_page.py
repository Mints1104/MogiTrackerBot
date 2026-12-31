"""The dashboard's Auto mode page: its web requests, and the lists its scripts copy from the Python code."""
from __future__ import annotations

import asyncio
import base64
import json
import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

from mogi_tracker.auto_races import REPORT_PROBLEMS, AutoRace
from mogi_tracker.dashboard import AUTO_JS, DiscordUser, add_dashboard_routes
from mogi_tracker.database import MAX_AUTO_REPORTS, MAX_DAILY_REPORTS, MAX_DAILY_UNCLEAR_ROUTES, TRACK_SEED, Database
from mogi_tracker.overlay import create_overlay_app
from mogi_tracker.routes import ROUTES_BY_DESTINATION
from tests.test_admin import make_source
from tests.test_dashboard import OTHER, SETTINGS, USER, build_db, log_in

RACE = {"id": "a" * 32, "gamemode": 24, "track": "Boo Cinema → Acorn Heights", "placement": 21, "started_ago": 150, "finished_ago": 1}
NAMES = dict(TRACK_SEED)


def run(db: Database, scenario: Any, admin: int = USER, testers: frozenset[int] = frozenset(), public: bool = False) -> AsyncMock:
    async def save(user_id: int, race: AutoRace) -> dict[str, Any]:
        db.add_auto_race(user_id, race.gamemode, race.race_id, race.track_abbr, race.placement, race.started_ago, race.finished_ago)
        return {"status": "saved", "message": "Added."}

    async def fetch_user(code: str) -> DiscordUser:
        return DiscordUser(USER, "Racer", None)

    on_race = AsyncMock(side_effect=save)

    async def main() -> None:
        app = create_overlay_app(db, "")
        settings = replace(SETTINGS, admin_user_ids=frozenset({admin}), auto_tester_ids=testers, auto_mode_public=public)
        add_dashboard_routes(app, db, settings, fetch_user, make_source(), on_race)
        async with TestClient(TestServer(app)) as client:
            await scenario(client, {"Origin": str(client.make_url("/")).rstrip("/")})

    asyncio.run(main())
    return on_race


def test_the_page_adds_races_to_its_own_users_mogi(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 24)
    others, _ = db.create_mogi_or_get_active(0, OTHER, 24)
    db.add_race_entry(mogi_id, "FO", 5)

    async def scenario(client: TestClient, page: dict[str, str]) -> None:
        await log_in(client)
        # It finished after the mogi started, which was just now.
        answer = await client.post("/dashboard/api/auto/race", json={**RACE, "finished_ago": 0, "started_ago": 0}, headers=page)
        assert (await answer.json())["status"] == "saved"
        mogi = (await (await client.get("/dashboard/api/auto/mogi")).json())["mogi"]
        assert (mogi["id"], mogi["gamemode"], mogi["active"]) == (mogi_id, 24, True)
        assert [(race["abbr"], race["placement"], race["points"], race["auto"]) for race in mogi["races"]] == [
            ("FO", 5, 9, False),
            ("BCi→AH", 21, 3, True),
        ]
        db.stop_mogi(mogi_id)
        assert (await (await client.get("/dashboard/api/auto/mogi")).json())["mogi"]["active"] is False

    on_race = run(db, scenario)
    assert on_race.await_args.args[0] == USER
    assert db.list_entries(others) == []


def test_the_page_starts_and_cancels_only_its_own_users_mogi(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    last, _ = db.create_mogi_or_get_active(5, USER, 12, 77)
    db.stop_mogi(last)
    others, _ = db.create_mogi_or_get_active(5, OTHER, 12, 77)
    path = "/dashboard/api/auto/mogi"

    async def scenario(client: TestClient, page: dict[str, str]) -> None:
        assert (await client.post(path, json={"gamemode": 24}, headers=page)).status == 401
        await log_in(client)
        assert (await client.post(path, json={"gamemode": 24}, headers={"Origin": "https://evil.example"})).status == 403
        for wrong in ({"gamemode": 6}, {"gamemode": "24"}, {"gamemode": True}, {}, []):
            assert (await client.post(path, json=wrong, headers=page)).status == 400
        assert db.get_active_mogi(0, USER) is None

        assert (await client.post(path, json={"gamemode": 24}, headers=page)).status == 200
        mogi = db.get_active_mogi(0, USER)
        assert mogi.gamemode == 24
        assert db.get_mogi_place(mogi.mogi_id) == (5, 77)  # the same place as the last one
        # Pressing Start twice, or after /mogi_start, keeps the mogi that's running.
        assert (await client.post(path, json={"gamemode": 12}, headers=page)).status == 200
        assert db.get_active_mogi(0, USER) == mogi

        assert (await client.delete(f"{path}/{others}", headers=page)).status == 404
        assert (await client.delete(f"{path}/{mogi.mogi_id}", headers={"Origin": "https://evil.example"})).status == 403
        db.add_race_entry(mogi.mogi_id, "FO", 5)
        assert (await client.delete(f"{path}/{mogi.mogi_id}", headers=page)).status == 404
        assert db.get_active_mogi(0, USER) == mogi  # it has a race, so it can't be cancelled
        db.delete_active_race(USER, db.list_entries(mogi.mogi_id)[0].entry_id)
        assert (await client.delete(f"{path}/{mogi.mogi_id}", headers=page)).status == 200
        assert db.get_active_mogi(0, USER) is None

    run(db, scenario)
    assert db.get_active_mogi(0, OTHER).mogi_id == others


def test_only_auto_mode_users_can_start_a_mogi_on_the_page(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def scenario(client: TestClient, page: dict[str, str]) -> None:
        await log_in(client)
        assert (await client.post("/dashboard/api/auto/mogi", json={"gamemode": 12}, headers=page)).status == 404
        assert db.get_active_mogi(0, USER) is None

    run(db, scenario, admin=OTHER)


def test_a_race_needs_the_owners_login_and_page(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    path = "/dashboard/api/auto/race"

    async def owner(client: TestClient, page: dict[str, str]) -> None:
        assert (await client.post(path, json=RACE, headers=page)).status == 401
        assert (await client.get("/dashboard/api/auto/mogi")).status == 401
        await log_in(client)
        assert (await client.post(path, json=RACE)).status == 403
        assert (await client.post(path, json=RACE, headers={"Origin": "https://evil.example"})).status == 403
        assert (await client.post(path, json={**RACE, "placement": 25}, headers=page)).status == 400
        assert (await client.post(path, data="{", headers=page)).status == 400
        assert (await (await client.get("/dashboard/api/auto/mogi")).json()) == {"mogi": None, "posts_in": None}

    async def someone_else(client: TestClient, page: dict[str, str]) -> None:
        await log_in(client)
        assert (await client.post(path, json=RACE, headers=page)).status == 404
        assert (await client.get("/dashboard/api/auto/mogi")).status == 404

    run(db, owner).assert_not_awaited()
    run(db, someone_else, admin=OTHER).assert_not_awaited()


def test_testers_get_auto_mode_but_nothing_else_of_the_admins(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    db.create_mogi_or_get_active(0, USER, 24)

    async def scenario(client: TestClient, page: dict[str, str]) -> None:
        await log_in(client)
        me = await (await client.get("/dashboard/api/me")).json()
        assert (me["auto"], me["admin"]) == (True, False)
        assert (await client.get("/dashboard/api/auto/mogi")).status == 200
        race = {**RACE, "finished_ago": 0, "started_ago": 0}
        assert (await client.post("/dashboard/api/auto/race", json=race, headers=page)).status == 200
        for path in ("/dashboard/admin", "/dashboard/api/admin"):
            assert (await client.get(path)).status == 404

    async def not_on_the_list(client: TestClient, page: dict[str, str]) -> None:
        await log_in(client)
        me = await (await client.get("/dashboard/api/me")).json()
        assert (me["auto"], me["admin"]) == (False, False)

    run(db, scenario, admin=OTHER, testers=frozenset({USER}))
    run(db, not_on_the_list, admin=OTHER)


def test_going_public_opens_auto_mode_but_not_the_admin_pages(tmp_path: Path) -> None:
    db = build_db(tmp_path)

    async def scenario(client: TestClient, page: dict[str, str]) -> None:
        await log_in(client)
        me = await (await client.get("/dashboard/api/me")).json()
        assert (me["admin"], me["auto"], me["auto_public"]) == (False, True, True)
        assert (await client.get("/dashboard/api/auto/mogi")).status == 200
        for path in ("/dashboard/admin", "/dashboard/api/admin"):
            assert (await client.get(path)).status == 404

    run(db, scenario, admin=OTHER, public=True)


def test_the_customise_page_offers_team_scores_to_auto_mode_users(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    settings = replace(SETTINGS, admin_user_ids=frozenset({OTHER}), auto_tester_ids=frozenset({USER}))

    async def main() -> None:
        async with TestClient(TestServer(create_overlay_app(db, "", settings, make_source()))) as client:
            for user, offered in ((USER, True), (OTHER, True), (USER + 100, False)):
                state = await (await client.get(f"/overlay/{db.get_overlay_token(user)}/state.json")).json()
                assert state["can_show_teams"] is offered

    asyncio.run(main())


def test_team_scores_go_to_the_users_own_mogi(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 12)
    others, _ = db.create_mogi_or_get_active(0, OTHER, 12)
    path = "/dashboard/api/auto/teams"
    ours, theirs = {"tag": "M", "points": 14, "own": True}, {"tag": "D", "points": 20, "own": False}
    body = {"mogi": mogi_id, "races": 1, "teams": [ours, theirs]}
    bad = [
        [], {}, {**body, "mogi": True}, {**body, "races": 13}, {**body, "teams": [ours]}, {**body, "teams": [ours, ours]},
        {**body, "teams": [theirs, theirs]}, {**body, "teams": [ours, {**theirs, "tag": "x" * 9}]},
        {**body, "teams": [ours, {**theirs, "points": "20"}]}, {**body, "teams": [theirs] * 12 + [ours]},
    ]

    async def scenario(client: TestClient, page: dict[str, str]) -> None:
        assert (await client.post(path, json=body, headers=page)).status == 401
        await log_in(client)
        assert (await client.post(path, json=body)).status == 403
        for data in bad:
            assert (await client.post(path, json=data, headers=page)).status == 400, data
        assert (await client.post(path, json={**body, "mogi": others}, headers=page)).status == 404
        assert (await client.post(path, json=body, headers=page)).status == 200
        assert db.get_team_scores(mogi_id) == (1, [theirs, ours])
        assert (await client.post(path, json={**body, "teams": None}, headers=page)).status == 200
        assert db.get_team_scores(mogi_id) is None

    async def someone_else(client: TestClient, page: dict[str, str]) -> None:
        await log_in(client)
        assert (await client.post(path, json=body, headers=page)).status == 404

    run(db, scenario)
    run(db, someone_else, admin=OTHER)


def test_unclear_routes_are_kept_for_the_admin(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    path, body = "/dashboard/api/auto/unclear_route", {"finish": "Wario Shipyard", "x": 1016, "y": 539}
    bad = [[], {}, {**body, "finish": "Nowhere"}, {**body, "x": "1"}, {**body, "x": True}, {**body, "y": 9999}]

    async def scenario(client: TestClient, page: dict[str, str]) -> None:
        assert (await client.post(path, json=body, headers=page)).status == 401
        await log_in(client)
        assert (await client.post(path, json=body)).status == 403
        for data in bad:
            assert (await client.post(path, json=data, headers=page)).status == 400, data
        assert (await client.post(path, json=body, headers=page)).status == 200
        with db.connect() as conn:
            assert [row["message"] for row in conn.execute("SELECT message FROM error_log")] == ["Route to rWSh, name at 1016, 539"]

    run(db, scenario)


def test_unclear_routes_have_a_daily_limit_for_each_user(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    path = "/dashboard/api/auto/unclear_route"

    def saved(user: int) -> int:
        with db.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM error_log WHERE user_id = ?", (str(user),)).fetchone()[0]

    async def scenario(client: TestClient, page: dict[str, str]) -> None:
        await log_in(client)

        async def send(x: int) -> int:
            return (await client.post(path, json={"finish": "Wario Shipyard", "x": x, "y": 5}, headers=page)).status

        # Other errors, and the same spot again, don't use up any.
        db.record_error("/race", "ValueError: no", "", USER)
        for x in [0, 0, *range(1, MAX_DAILY_UNCLEAR_ROUTES)]:
            assert await send(x) == 200
        assert await send(500) == 429
        assert saved(USER) == MAX_DAILY_UNCLEAR_ROUTES + 1
        assert db.add_unclear_route(OTHER, "rWSh", 1, 1) and saved(OTHER) == 1

        with db.connect() as conn:
            conn.execute("UPDATE error_log SET last_at = ?", ((datetime.now(timezone.utc) - timedelta(hours=25)).isoformat(),))
        assert await send(500) == 200

    run(db, scenario)


JPEG = b"\xff\xd8\xff" + b"x" * 100
REPORT = {"problem": "track", "note": "It was DK Pass", "race": 3, "details": "{}", "map": base64.b64encode(JPEG).decode(), "result": None}


def test_reports_reach_only_the_admin(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    path = "/dashboard/api/auto/report"
    bad = [
        [], {}, {**REPORT, "problem": "nope"}, {**REPORT, "problem": []}, {**REPORT, "note": "x" * 501}, {**REPORT, "race": 13},
        {**REPORT, "race": True}, {**REPORT, "details": None}, {**REPORT, "map": "not base64!"},
        {**REPORT, "map": base64.b64encode(b"<script>").decode()}, {**REPORT, "map": "A" * 480_000},
    ]

    async def admin(client: TestClient, page: dict[str, str]) -> None:
        assert (await client.post(path, json=REPORT, headers=page)).status == 401
        assert (await client.get("/dashboard/api/admin/report/1/map.jpg")).status == 401
        await log_in(client)
        assert (await client.post(path, json=REPORT)).status == 403
        for data in bad:
            assert (await client.post(path, json=data, headers=page)).status == 400, str(data)[:80]
        assert (await client.post(path, json=REPORT, headers=page)).status == 200
        [report] = (await (await client.get("/dashboard/api/admin")).json())["reports"]
        assert (report["user"], report["problem"], report["note"], report["race"]) == (str(USER), "track", "It was DK Pass", 3)
        assert (report["map"], report["result"]) == (1, 0)
        picture = await client.get(f"/dashboard/api/admin/report/{report['id']}/map.jpg")
        assert picture.content_type == "image/jpeg" and await picture.read() == JPEG
        assert (await client.get(f"/dashboard/api/admin/report/{report['id']}/result.jpg")).status == 404

    async def tester(client: TestClient, page: dict[str, str]) -> None:
        await log_in(client)
        for _ in range(MAX_DAILY_REPORTS - 1):
            assert (await client.post(path, json=REPORT, headers=page)).status == 200
        assert (await client.post(path, json=REPORT, headers=page)).status == 429
        assert (await client.get("/dashboard/api/admin/report/1/map.jpg")).status == 404

    async def someone_else(client: TestClient, page: dict[str, str]) -> None:
        await log_in(client)
        assert (await client.post(path, json=REPORT, headers=page)).status == 404

    run(db, admin)
    run(db, tester, admin=OTHER, testers=frozenset({USER}))
    run(db, someone_else, admin=OTHER)


def test_old_reports_go(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    for user in range(MAX_AUTO_REPORTS + 1):
        assert db.add_auto_report(user, "other", "", None, "{}", None, None)
    assert [report["user"] for report in db.get_all_auto_reports()][-1] == "1"
    with db.connect() as conn:
        conn.execute("UPDATE auto_reports SET created_at = '2020-01-01T00:00:00+00:00'")
    db.initialize()
    assert db.get_all_auto_reports() == []


def test_the_page_and_the_bot_have_the_same_problems() -> None:
    script = (AUTO_JS / "report.js").read_text(encoding="utf-8")
    assert set(re.findall(r"(\w+): \"", re.search(r"PROBLEMS = {(.*)}", script)[1])) == REPORT_PROBLEMS


def test_scripts_are_served_as_javascript(tmp_path: Path) -> None:
    async def scenario(client: TestClient, page: dict[str, str]) -> None:
        for file in AUTO_JS.glob("*.js"):
            response = await client.get(f"/dashboard/auto/{file.name}")
            # Browsers refuse to run scripts sent as anything else.
            assert response.status == 200 and response.content_type == "text/javascript"
        assert (await client.get("/dashboard/auto/nothing.js")).headers["Cache-Control"] == "no-store"
        for missing in ("nothing.js", "..%2Fdashboard.py", "auto"):
            assert (await client.get(f"/dashboard/auto/{missing}")).status == 404

    run(build_db(tmp_path), scenario)


def js_value(file: str, name: str) -> Any:
    """A constant list or object from one of the scripts, which are written as JSON apart from trailing commas."""
    text = (AUTO_JS / file).read_text(encoding="utf-8")
    found = re.search(rf"const {name} = (.*?);\n", text, re.DOTALL).group(1)
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", found))


def test_the_scripts_know_every_track_and_route() -> None:
    assert set(js_value("tracks.js", "TRACK_NAMES")) == set(NAMES.values())
    assert set(js_value("tracks.js", "UK_NAMES").values()) <= set(NAMES.values())
    assert all(any(name.startswith(course) for name in NAMES.values()) for course in js_value("tracks.js", "SNES_COURSES"))
    routes = {NAMES[end]: {NAMES[start] for start in starts} for end, starts in ROUTES_BY_DESTINATION.items()}
    assert {end: set(starts) for end, starts in js_value("routes.js", "STARTS").items()} == routes
    assert set(js_value("routes.js", "SPOTS")) == {name for end, starts in routes.items() for name in {end, *starts}}


def test_everything_the_page_downloads_has_a_pinned_version_and_hash() -> None:
    worker = (AUTO_JS / "name_worker.js").read_text(encoding="utf-8")
    assert len(re.findall(r'^const [A-Z]+ = \[(?:RUNTIME|MODEL) \+ "[^"]+", "sha384-[A-Za-z0-9+/]{64}"\];$', worker, re.M)) == 5
    assert re.search(r"onnxruntime-web@\d+\.\d+\.\d+/", worker) and re.search(r"/resolve/[0-9a-f]{40}/", worker)


def test_the_page_can_delete_races_from_its_own_users_active_mogi(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    mogi_id, _ = db.create_mogi_or_get_active(0, USER, 24)
    others, _ = db.create_mogi_or_get_active(0, OTHER, 24)
    for mogi in (mogi_id, others):
        for placement in (23, 5, 9):
            db.add_race_entry(mogi, "FO", placement)
    db.set_team_scores(USER, mogi_id, 3, [{"tag": "A", "points": 432, "own": True}])
    db.set_team_scores(OTHER, others, 3, [{"tag": "A", "points": 432, "own": True}])
    path = "/dashboard/api/auto/race/"
    [first, second, _], [theirs, *_] = db.list_entries(mogi_id), db.list_entries(others)

    async def scenario(client: TestClient, page: dict[str, str]) -> None:
        assert (await client.delete(f"{path}{first.entry_id}", headers=page)).status == 401
        await log_in(client)
        assert (await client.delete(f"{path}{first.entry_id}")).status == 403
        assert (await client.delete(f"{path}{theirs.entry_id}", headers=page)).status == 404
        races = (await (await client.get("/dashboard/api/auto/mogi")).json())["mogi"]["races"]
        assert (await client.delete(f"{path}{races[0]['id']}", headers=page)).status == 200
        assert (await client.delete(f"{path}{races[0]['id']}", headers=page)).status == 404
        left = (await (await client.get("/dashboard/api/auto/mogi")).json())["mogi"]["races"]
        assert [(race["id"], race["number"], race["placement"]) for race in left] == [(races[1]["id"], 1, 5), (races[2]["id"], 2, 9)]
        db.stop_mogi(mogi_id)
        assert (await client.delete(f"{path}{second.entry_id}", headers=page)).status == 404

    async def someone_else(client: TestClient, page: dict[str, str]) -> None:
        await log_in(client)
        assert (await client.delete(f"{path}{second.entry_id}", headers=page)).status == 404

    run(db, scenario)
    run(db, someone_else, admin=OTHER)
    assert [entry.placement for entry in db.list_entries(mogi_id)] == [5, 9] and len(db.list_entries(others)) == 3
    # They still had the race's points, so the overlay shouldn't show them.
    assert db.get_team_scores(mogi_id) is None and db.get_team_scores(others) is not None

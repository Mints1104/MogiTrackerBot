# Overlay Customiser Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let streamers change their overlay's look from a web page with a live preview.

**Architecture:** Settings live in a new SQLite table. The aiohttp server gains a customise page and a save
endpoint, and `state.json` carries the settings to OBS. The page previews the real overlay in an iframe.

**Tech Stack:** Python 3.9, aiohttp, SQLite, plain HTML/CSS/JS, pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-overlay-customiser-design.md`

## Global Constraints

- Production runs Python 3.9: no `match`; keep `from __future__ import annotations`. No new dependencies.
- Never log or display the overlay token outside the ephemeral `/overlay` reply.
- Style values are exactly `"classic"` and `"hud"`. Default opacity: 82 classic, 68 hud.
- Existing overlay links must look the same as before for users with no saved settings.
- Work on branch `overlay-customiser`. Stage files by name; never stage `.pyc` files or the user's
  unrelated edits to `.gitignore`, `CLAUDE.md` and `DEPLOY_ORACLE.md`.
- Tests: `.venv/Scripts/python.exe -m pytest -q --basetemp=.pytest_tmp`, then `rm -rf .pytest_tmp`.

## Review Focus

1. A save between races, when the mogi hasn't changed: OBS must still update (Task 3).
2. `opacity: 0` is a real value, not "unset" (Tasks 1 and 3).
3. `opacity: true` in JSON is rejected, though Python treats `True` as an int (Task 2).
4. The token is reset while the page is open: Save says to get a new link and keeps the choices (Task 4).
5. On a phone the 1920-wide bar would be unreadably small: the preview scrolls sideways (Task 4).

---

### Task 1: Store the settings

**Files:** Modify `mogi_tracker/database.py`; test `tests/test_overlay.py`

**Produces:** frozen dataclass `OverlayLook(style: str = "classic", opacity: int | None = None, show_points: bool = True)`;
`Database.get_overlay_look(user_id: int) -> OverlayLook`; `Database.set_overlay_look(user_id: int, look: OverlayLook) -> None`.
(Named "look" because `config.OverlaySettings` already means the server's host and port.)

- [ ] **Step 1: Write the failing test**

```python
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
```

- [ ] **Step 2:** Run it. Expected: FAIL, cannot import `OverlayLook`.
- [ ] **Step 3:** Add `overlay_settings` (`user_id TEXT PRIMARY KEY`, `style TEXT NOT NULL`, `opacity INTEGER`,
  `show_points INTEGER NOT NULL`) beside `user_settings` in `initialize`, then the dataclass and methods.
  Save with an upsert, as `set_user_timezone` does.
- [ ] **Step 4:** Run all tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: store overlay look settings`

### Task 2: Save endpoint and `state.json`

**Files:** Modify `mogi_tracker/overlay.py`; test `tests/test_overlay.py`

**Consumes:** Task 1's names.
**Produces:** `parse_overlay_look(data: Any) -> OverlayLook` (raises `ValueError`);
`PUT /overlay/{token}/settings`, replying with the saved settings; `state.json` as
`{"mogi": ..., "settings": {"style": str, "opacity": int | None, "show_points": bool}}`.

- [ ] **Step 1: Write the failing tests.** Change the two existing `{"mogi": None}` assertions to
  `{"mogi": None, "settings": DEFAULT_LOOK}` and add:

```python
DEFAULT_LOOK = {"style": "classic", "opacity": None, "show_points": True}


def test_overlay_settings_can_be_saved(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    token = db.get_overlay_token(USER)
    look = {"style": "hud", "opacity": 0, "show_points": False}
    bad = [
        [], {}, {**look, "style": "neon"}, {**look, "opacity": 101}, {**look, "opacity": -1},
        {**look, "opacity": True}, {**look, "opacity": "50"}, {**look, "show_points": 1},
    ]

    async def scenario(client: TestClient) -> None:
        url = f"/overlay/{token}/settings"
        saved = await client.put(url, json=look)
        assert saved.status == 200
        assert await saved.json() == look
        for data in bad:
            assert (await client.put(url, json=data)).status == 400, data
        assert (await client.put(url, data="not json")).status == 400
        state = await (await client.get(f"/overlay/{token}/state.json")).json()
        assert state["settings"] == look
        assert (await client.put("/overlay/not-a-token/settings", json=look)).status == 404

    run_client(db, tmp_path, scenario)
```

- [ ] **Step 2:** Run them. Expected: FAIL, `settings` missing and 404 on PUT.
- [ ] **Step 3:** Implement. Check the token before reading the body. All three keys are required;
  `show_points` must be a `bool`; `opacity` is `None` or a non-bool `int` from 0 to 100.
- [ ] **Step 4:** Run all tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: save overlay settings and serve them to the overlay`

### Task 3: Overlay applies the settings

**Files:** Modify `OVERLAY_PAGE` in `mogi_tracker/overlay.py`

**Consumes:** `state.settings` from Task 2.
**Produces:** preview mode at `/overlay/{token}?preview`. It shows sample races and doesn't poll. On load it
posts `"overlay-ready"` to its parent; it applies any same-origin `message` whose data is a `settings` object.

- [ ] **Step 1:** Add JS `applyLook(settings)`, called on every poll **before** `render`'s unchanged-mogi check.
  URL parameters win over `settings`:

  | Parameter | Effect |
  |---|---|
  | `newui` missing | use saved style |
  | `newui=false` (any case) | Classic |
  | any other `newui`, including bare | HUD |
  | `points=off` / `points=on` | hide / show points; otherwise use saved |
  | numeric `opacity` | clamped to 0-100; otherwise use saved |

  A `null` opacity removes `--bg-alpha`, so the CSS default for the style applies. Test against `null`, not
  falsiness. Call `applyLook` with the defaults at startup so the bar is never unstyled, and keep `idle=hide` as is.
- [ ] **Step 2:** Add preview mode with a 12p sample of 7 races, including a route and 1st, 2nd and 3rd places.
  Ignore the other URL parameters in preview mode.
- [ ] **Step 3:** Check in the browser, using a scratch script that serves `create_overlay_app` on localhost with a
  temporary database. Confirm every table row, and that a PUT changes an open overlay within about 2 seconds
  without a new race, including `opacity: 0`.
- [ ] **Step 4:** Run all tests, then commit: `feat: apply saved settings in the overlay`

### Task 4: Customise page

**Files:** Create `mogi_tracker/customise.py` (holds `CUSTOMISE_PAGE`); modify `mogi_tracker/overlay.py`; test `tests/test_overlay.py`

**Consumes:** `state.json` and the PUT endpoint (Task 2); preview mode (Task 3).
**Produces:** `GET /overlay/{token}/customise`.

- [ ] **Step 1: Write the failing test**

```python
def test_customise_page_requires_a_valid_token(tmp_path: Path) -> None:
    db = build_db(tmp_path)
    token = db.get_overlay_token(USER)

    async def scenario(client: TestClient) -> None:
        page = await client.get(f"/overlay/{token}/customise")
        assert page.status == 200
        assert page.headers["Cache-Control"] == "no-store"
        assert page.headers["Referrer-Policy"] == "no-referrer"
        assert token not in await page.text()
        assert (await client.get("/overlay/not-a-token/customise")).status == 404

    run_client(db, tmp_path, scenario)
```

- [ ] **Step 2:** Run it. Expected: FAIL with 404.
- [ ] **Step 3:** Add the route and the page. It finds its token from `location.pathname`, loads saved settings from
  `state.json`, and posts the current settings to the preview iframe on `"overlay-ready"` and on every change.
  Layout as in the mockup: preview on top; Preview background (Grass `#5d9e58`, Snow `#dce9f2`, Night `#1b1d2b`),
  Style, Background opacity, Show points per race; then Save and Reset to defaults. Use labelled native controls.
  - Opacity stays `null`, showing 82 or 68 by style, until the slider moves. Reset makes it `null` again.
  - Keep controls disabled until settings load, so Save can't overwrite them with defaults. If loading fails:
    "Couldn't load your settings. Refresh to try again."
  - Any change: "Unsaved changes". Save: "Saved. OBS updates in a couple of seconds."
  - Save gets 404: "This link no longer works. Run /overlay in Discord for a new one." Any other failure:
    "Couldn't save. Try again." Both keep the choices.
  - Below 900px wide, the iframe stays 900px wide inside a sideways-scrolling box.
- [ ] **Step 4:** Run all tests. Expected: PASS.
- [ ] **Step 5:** Check in the browser at desktop and phone width: every control, save and reload, reset, and Save after
  rotating the token. Keep an overlay open in a second tab: it changes only after Save. No console errors.
- [ ] **Step 6:** Commit: `feat: add the overlay customise page`

### Task 5: `/overlay` reply and docs

**Files:** Modify `mogi_tracker/overlay.py`, `bot.py`, `README.md`, `CLAUDE.md`; test `tests/test_overlay.py`

**Produces:** `customise_url(settings: OverlaySettings, token: str) -> str`.

- [ ] **Step 1: Write the failing test.** In `test_overlay_link_message`, replace the `?opacity=70` assertion with:

```python
    assert f"<http://203.0.113.5:8080/overlay/{token}/customise>" in message
    assert "?opacity" not in message
    assert len(message) <= 2000
```

- [ ] **Step 2:** Run it. Expected: FAIL.
- [ ] **Step 3:** Replace the **Options** lines in `overlay_link_message` with
  `**Customise:** change the style, opacity and points here:` and the link. Change the privacy line to
  `Keep both links private: anyone with them can see your current mogi and change how your overlay looks.`
- [ ] **Step 4:** Update the `/overlay` entry in `HELP_COMMANDS`; the README (customise page first, then the URL
  overrides including `newui`, `points=on` and `idle=hide`); and `CLAUDE.md` (`customise.py`, the
  `overlay_settings` table, "URL parameters override saved settings").
- [ ] **Step 5:** Run all tests. Expected: PASS. Commit `feat: link to the customise page from /overlay`, staging only
  this task's part of `CLAUDE.md`.

## Rollout (only when the user asks)

Copy `bot.py` and `mogi_tracker/*.py` to the VM, restart `mogitracker`, check the log for `Logged in as` and no
tracebacks, then refresh the OBS browser source once.

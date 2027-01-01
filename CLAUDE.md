# MogiTrackerBot

Discord bot (discord.py 2.5) that tracks a user's Mario Kart World lounge mogis in SQLite:
race-by-race placements entered as chat messages, plus stats and charts via slash commands.

## Layout

`CODE_GUIDE.md` explains the code to a newcomer in plain English. Update it when a file or function it names changes.

- `bot.py` — Discord client. Slash commands live in `MogiTrackerBot.register_commands`; free-text
  race entry is parsed in `on_message` (`ENTRY_PATTERN`,
  `EDIT_RACE_PATTERN`, `DELETE_RACE_PATTERN`). Also holds the button
  views (`EmbedPaginationView`, `TrackStatsView`), `resolve_course` (track-or-route lookup), autocomplete,
  formatting helpers, and `HELP_COMMANDS` (the `/help` content).
- `mogi_tracker/database.py` — schema, startup migrations (`Database.initialize`), `TRACK_SEED`, all queries.
- `mogi_tracker/routes.py` — the 202 Mario Kart World routes (connectors), keyed by destination, plus
  route parsing (`split_route`).
- `mogi_tracker/points.py` — Mario Kart World points per placement (12p and 24p tables).
- `mogi_tracker/suggestions.py` — "Did you mean" track suggestions (`suggest_tracks`: missing `r` prefix,
  then one-letter typos in 3+ letter abbreviations, then `difflib` fuzzy matching over `TRACK_SEED`
  abbreviations and names; `difflib` is too generous on short text, so it only covers longer input
  for typed messages).
- `mogi_tracker/charts.py` — matplotlib rendering for `/track_history` and `/mogi_history`.
- `mogi_tracker/recap.py` — the recap card image, posted after race 12 (`send_mogi_saved`) and from `/view_mogi`.
- `mogi_tracker/practice.py` — ranks tracks by points lost, for `/practice` and the dashboard.
- `mogi_tracker/leaderboard.py` — rankings for `/leaderboard` and the side-by-side numbers for `/compare`.
- `mogi_tracker/overlay.py` — the live OBS overlay: an aiohttp web server started in `setup_hook`
  (`/overlay/<token>` page, `/overlay/<token>/state.json`, `/icons/<abbr>.png`) and the page's HTML/JS.
- `mogi_tracker/customise.py` — HTML/JS for `/overlay/<token>/customise`, where users change their overlay's look.
- `mogi_tracker/dashboard.py` — the web dashboard on the overlay server under `/dashboard`: Discord OAuth login
  (`identify` scope, sessions in `web_sessions`), and a JSON API (`/dashboard/api/*`) over the stats queries.
  `dashboard_page.py` holds its HTML/JS, and `overlay_tab.py` the Overlay tab's. On only when `DISCORD_CLIENT_ID` and `DISCORD_CLIENT_SECRET` are set.
- `mogi_tracker/auto_races.py` — checks what the Auto mode page sends. The bot saves and posts its races (`MogiTrackerBot.add_auto_race`).
- `mogi_tracker/auto_js/` — the dashboard's Auto mode page (`/dashboard#auto`): reads OBS's virtual camera in Chrome, Edge
  or Firefox (which needs a hidden video, see `sendPicture`). `worker.js` looks at the pictures, `race_reader.js` turns them into races, `team_scores.js` and `room_scores.js` work out team scores (12p and 24p), `missed_races.js` fills in 12p races the page missed,
  `report.js` and `lounge_table.js` are "Report a problem" and the Lounge table, `screenshots.js` keeps each race's screenshots,
  `camera.js` opens OBS's camera, and `auto.js` draws the page and sends everything.
- `mogi_tracker/errors.py` — `save_error`, which keeps errors in `error_log` for the admin page.
- `mogi_tracker/admin.py` — data for the owner's admin page (`/dashboard/admin`): everyone's activity, with names and
  servers from the bot (`AdminSource`). `admin_page.py` holds its HTML/JS; `dashboard.py` serves both. On only when
  `ADMIN_USER_IDS` is also set.
- `mogi_tracker/config.py` — settings from `.env` (`DISCORD_TOKEN`, `DATABASE_PATH`, `COMMAND_GUILD_ID`,
  `LOG_LEVEL`, `OVERLAY_PORT` / `OVERLAY_PUBLIC_URL` / `OVERLAY_ICONS_DIR`, and the dashboard's
  `DISCORD_CLIENT_ID` / `DISCORD_CLIENT_SECRET` / `ADMIN_USER_IDS` / `AUTO_TESTER_IDS` / `AUTO_MODE_PUBLIC`).
- `scripts/fetch_track_icons.py` — downloads the course icons from Super Mario Wiki into `overlay_icons/`.
- `scripts/backup_db.py` — consistent SQLite backup (backup API) with pruning; run daily by cron on the VM.
- `scripts/pull_backups.ps1` — downloads the VM's backups to the user's PC; run daily by Windows Task Scheduler.
- `scripts/deploy.py` — deploys the bot (see Deploying).
- `scripts/preview_overlay.py` — runs the overlay, customise page and web dashboard (`/demo-login`) locally with
  example data (`overlay-preview` in `.claude/launch.json`).
- `deploy/` — server setup: `oracle_setup.sh`, and the bot's systemd sandbox (`hardening.conf`) with its test
  (`check_hardening.sh`).
- `site/` — mogitracker.com: `index.html` (landing page, with a static copy of the HUD overlay), `docs/index.html`
  (user docs) and the shared `style.css`. Preview with `site-preview` in `.claude/launch.json`.
- `tests/` — pytest; DB tests use a fresh SQLite file per test. The Auto mode page's scripts are tested with Node.js, partly on cut-down
  game pictures in `tests/samples/`: like the icons, never commit them (those tests skip without them).

## Commands

```bash
# tests (the default Windows temp dir is not writable for pytest here, hence --basetemp)
.venv/Scripts/python.exe -m pytest -q --basetemp=.pytest_tmp
rm -rf .pytest_tmp

# all tests, four groups at once. Deploying the same version within a day then skips them
.venv/Scripts/python.exe scripts/deploy.py --test

# overlay, customise page and web dashboard with example data (no token needed)
.venv/Scripts/python.exe scripts/preview_overlay.py

# the bot itself (needs .env with a test bot's DISCORD_TOKEN)
.venv/Scripts/python.exe bot.py
```

Never run `bot.py` locally with the production token: the live bot is already connected, so both would answer the
same messages, each with its own database.

## Rules and gotchas

### General

- **Production runs Python 3.9.** discord.py evaluates slash-command parameter annotations at runtime, so
  command signatures must use `Optional[X]`, not `X | None`. Elsewhere `X | None` is fine thanks to
  `from __future__ import annotations`. No `match` statements. Pin dependencies to versions that support
  3.9 (e.g. matplotlib 3.9.4 and aiohttp 3.13.5 are the last releases for 3.9).
  The local `.venv` is Python 3.13, so passing tests don't prove a change works on 3.9. `deploy.py` only checks
  syntax there before restarting, so check that any newer standard-library feature exists in 3.9.
- When adding or changing a command or entry format, update `HELP_COMMANDS` in `bot.py` and `site/docs/index.html`.
  The docs also list every track and the points tables. Keep the README short: only main features and setup go there.
- Chart rendering uses `matplotlib.figure.Figure` directly (not pyplot) because it runs in
  `asyncio.to_thread` and pyplot's global state is not thread-safe.

### Commands and typed entries

- The bot works in guilds, DMs, and as a user-installed app (commands allow those contexts in global
  sync mode only; Discord rejects contexts on guild-scoped commands). User-installed apps never receive
  channel messages, so every typed interaction needs a slash-command equivalent (`/race`, `/edit_race`,
  `/delete_race`). Typed entries and those commands share `record_race_entry` / `edit_race_entry` /
  `remove_race_entry`. Typed patterns are checked in `on_message` before `ENTRY_PATTERN`, which also
  matches text like `edit 5 3`.
- Typed entries that name no track stay silent (it's usually chat) unless `suggest_tracks(..., strong_only=True)`
  finds a close match (`STRONG_MATCH`); slash commands always reply, with looser suggestions (`WEAK_MATCH`).
  If you loosen the cutoffs, keep `tests/test_suggestions.py`'s chat phrases unanswered.
- Someone typing a race must always learn whether it was saved, or they add it twice or lose it. So answer typed messages with
  `answer_typed` (reply, then the channel, then their DMs), and only say "type it again" when nothing was saved.
- For 10 minutes after a mogi ends, typed fixes for its races get a reply with the `/edit_race` to use
  (`finished_mogi_reply`). It stays silent unless the race, track and placement are real, as `EDIT_RACE_PATTERN` matches chat.
- Let Discord validate slash-command inputs: `gamemode` is typed `Gamemode` (`Literal[12, 24]`, a picker),
  placements `Placement` and race numbers `RaceNumber` (`app_commands.Range`). Placement still has to be
  checked against the mogi's own gamemode, since a 12p mogi caps it at 12.
- Replies can repeat what a user typed, so the client's `allowed_mentions` stops their text pinging anyone, and
  `unknown_track_message` cuts it short (Discord's limit is 2,000 characters).
- Stats views render into embeds (description limit 4096 chars); `/mogi_stats` pages 30 mogis at a time and
  `/track_stats` 50 rows (`TRACK_STATS_PAGE_SIZE`; all 202 routes would not fit one embed). Button views
  subclass `AuthorOnlyView` (author check, error reply, buttons disabled on timeout); set
  `view.last_interaction = interaction` after sending so the timeout can edit the message.
- Button views live in memory and die on restart, except /mogi_stop's: `UndoMogiStopButton` and
  `DeleteStoppedMogiButton` are `DynamicItem`s (user and mogi in the custom_id, registered in `__init__`). Undo checks
  the message's age itself.
- `/leaderboard`'s `LeaderboardView` is the exception: anyone can press Join or Leave, and it never times out
  (`setup_hook` registers it for both gamemodes, so old messages work after a restart). Its message keeps showing the
  place of whoever ran the command.
- One-time messages (the dashboard notice, and the Join button on the first mogi someone finishes) are remembered per
  person in `seen_notices`, and only marked as seen once sent.
- Leaderboard membership (`leaderboard_members`, per server, with `DM_GUILD_ID` as the separate global leaderboard used
  in DMs) is the only consent to show someone's stats to others, for both `/leaderboard` and `/compare`. Anything new
  that shows another user's stats must check it too, for the same leaderboard.
- In servers the bot is in, leaderboard names are looked up live with `guild.query_members(user_ids=...)`, which needs no
  members intent and shows who has left. In DMs and user-install servers they're the names saved in `leaderboard_members`.
- Command usage: every slash command (and typed race/edit/delete message) adds a `command_usage` row with only its
  name, user and time, never its options; rows older than a year are deleted on startup. Recording failures are
  logged and never break the command. The /mogi_stop Undo button counts as `button:undo stop`, and its
  Delete button as `button:delete stopped`. Leaderboard buttons (`button:join leaderboard`, `button:leave leaderboard`)
  and dashboard changes (`web:edit mogi`, `web:delete mogi`, `web:delete race`) count too.
- The custom status (`refresh_status`, run by `status_loop` every minute) is only resent when its text
  changes. It also sets `self.activity`, because `change_presence` alone is lost on a new gateway session.

### Stats and database

- Users are scoped globally by `user_id`; the `guild_id` parameters on DB methods are kept for API shape
  but not used in queries. One active mogi per user. In DMs there is no guild, so callers pass
  `guild_or_dm(interaction)` (`DM_GUILD_ID`, 0, in DMs).
- `COMPLETED` mogis (12 races) count toward every stat. `PARTIAL` ones (stopped early with at least one race) count
  toward per-track stats only (`/track_stats`, `/track_history`, best/worst tracks, and their dashboard
  equivalents), never per-mogi scores. The overlay shows them between mogis, like completed ones.
  `CANCELLED` (no races, or stopped before `PARTIAL` existed) and `DELETED` are excluded.
- Timestamps are stored as UTC ISO strings. `/track_stats` and dashboard months use the user's `/timezone`
  (`user_settings` table, UTC when unset), so month queries take a `tz` and compare with `julianday()`.
- Points are never stored: they're derived from `placement` and the mogi's `gamemode` via
  `mogi_tracker/points.py`, so changing a table re-scores every saved mogi.
- Schema changes need an idempotent `_migrate_*` step in `Database.initialize`; the production DB is
  long-lived and there is no migration tool.

### Tracks and routes

- Tracks and routes share the `tracks` table, distinguished by `kind` (`'track'` / `'route'`). Route
  abbreviations look like `WS→rKTB`. Stats queries take a `kind` argument so the two never mix.
- Adding a track: append to `TRACK_SEED` (aliases are generated from abbr and full name). Renaming an
  abbreviation: add a `_migrate_*` step that moves existing race entries over.
- Routes: `ROUTES_BY_DESTINATION` mirrors the table on https://www.mariowiki.com/Route. `tests/test_routes.py`
  asserts the wiki's published figures (202 routes, per-destination counts, the 10 one-way routes); update
  both together if a game update adds routes. The SNES courses (rMC1-3, rGV1-3, rCI1-2, rVL1, rKB1) and the 1.9.0 sub-courses
  (MBC2, rDH2, rSGB2, rWS2, rAF2, rDKP2, rKTB2, SSS2) have none.

### Overlay and dashboard

- Overlay: each user gets a secret token (`overlay_tokens` table) that is the only access control on
  their overlay URL, so never log or display it outside the ephemeral `/overlay` reply. Course icons
  are Nintendo artwork: `overlay_icons/` is gitignored and must never be committed. When adding a
  track, check `fetch_track_icons.py` finds its icon (the page falls back to the abbreviation). The
  SNES and 1.9.0 sub-course icons (`MKWorld <Name> 2 Icon.png` on the wiki; `WIKI_NAMES` covers
  spellings that differ from `TRACK_SEED`) are fully opaque, so the script clears the colour outside their white frame
  (`clear_outside_frame`), then trims every icon's transparent padding (`trim_padding`) so the art
  fills its slot; the page draws wide icons (the SNES and sub-course tiles) smaller to even out their weight. After
  changing that processing, re-run it with `--force` on the VM.
- The dashboard's Overlay tab (`overlay_tab.py`) and the customise page change the same settings through the same secret link, so change
  both when adding a setting. The tab gets the link from `/dashboard/api/overlay` and never shows it as text, as people open the dashboard on stream.
- Overlay updates: `state.json` sends `OVERLAY_VERSION` (a hash of the page), and an open overlay reloads itself when that isn't its own
  version, after checking that the new page loads. So a change to `OVERLAY_PAGE` reaches OBS without anyone refreshing.
  Its requests go through `load`, which gives up after 10 seconds, because one that's never answered would freeze the overlay.
- Overlay look: saved per user in `overlay_settings` (`OverlayLook`) and sent to OBS in `state.json`. URL
  parameters override saved settings. The customise page previews the real overlay page (`?preview`).
- Dashboard: the session cookie (`mt_session`, path `/dashboard`, HttpOnly, SameSite=Lax) is the only access
  control; only its SHA-256 is stored. Every API query must be scoped to the session's `user_id`,
  except the admin page's. Requests that change data must also call `require_own_page` (Origin check). Mogi edits go
  through `edit_mogi`, which checks the owner and allows active mogis too (the Auto mode page's Edit buttons). The page builds HTML from data, so anything user- or Discord-provided goes through `esc()`.
- Auto mode: the page sends races to `/dashboard/api/auto/race` with the login session, so its routes may only touch that user's own active mogi. Races it
  added have an `auto_id` in `race_entries`, which stops retries adding them twice (`finished_at` does that for a second open page, which makes its own IDs; tabs of one browser take turns with a Web Lock, `takeTurn`), and lets someone typing the same track
  within 10 minutes correct it. They're posted in the mogi's `channel_id`, if the user can
  still write there (`may_post_for`) and hasn't had `MAX_AUTO_POSTS_PER_HOUR`. Otherwise they're only saved. The page can also start a mogi, which goes in the same
  place as the user's last one (`get_last_mogi_place`), and cancel one with no races. The docs explain it in
  `#auto-mode`, which `/auto_mode` links to. `/help` adds the command itself (`build_help_embeds`).
- Who can use auto mode: `OverlaySettings.can_use_auto_mode`, everyone while `AUTO_MODE_PUBLIC=true` (production, since 2026-12-27),
  otherwise the admins plus `AUTO_TESTER_IDS`. That also turns on `/auto_mode`, its line in `/overlay`, a one-time message after race 12 and the menu's "New" label
  (`MogiTrackerBot.auto_mode_on`). Everyone but admins gets only the Auto mode
  page and team scores, so its routes use `require_auto_user`, and everything else for admins `require_admin`.
- Its track and route lists are checked by `tests/test_auto_page.py`. It loads tesseract.js from jsDelivr with pinned hashes (`track_reader.js`), which must be redone when the
  version changes.
- Routes (`routes.js`): the map only names the finish, so the start comes from where that name is. The name is below its track when
  the road comes from above, and the map is zoomed to fit the route. If two starts fit, the page asks, and `/dashboard/api/auto/unclear_route` keeps
  where the name was in `error_log` (20 a day per user). `tests/test_auto_page_routes.py` has the real maps.
- Before race 1 is saved, players can open the map themselves, and it names whatever they point at. So until then
  (`beforeRace1`), a new name replaces the last one and nothing counts as a missed race.
- A race's results only count when at least 8 of the 12 totals can be read (`hasTotals`), because scenery can look like the
  player's yellow row.
- Names on the results are read by PaddleOCR in `name_worker.js` (28 MB from jsDelivr and Hugging Face, also pinned, kept in
  the browser's Cache Storage), because it knows Japanese. `track_reader.js` falls back to Tesseract if it can't be used.
- The page keeps the mogi's team scores in `localStorage` (they hold pictures of names, so they stay on the PC) and carries
  on from them after a reload. Anything new that `TeamScores` remembers has to be in its `save` and `restore`.
- Team scores come from the Auto mode page as tags and points only: players' names must never be sent. They're
  kept in `team_scores` and shown by the overlay (`OverlayLook.teams`): `row` or `compact` above the bar, or `full` or
  `full_compact` (thinner, without the gaps) in their own `?teams` source. The customise page and the dashboard's Overlay tab call these Horizontal and Vertical, with a Compact switch.
  Without teams the page lists every player's points instead (`playerScores`), which are never sent.
  The overlay hides them once they're over a race behind. The customise page only offers them to
  auto mode users.
- The page keeps looking for teams until it finds them. Team colours only count when the teams are even and most races had them, because
  scenery can look like them (Bowser's Castle gave a free for all teams).
- In 12p, once all 12 players are known, a new name takes over the spot (and points) of whoever is missing: a CPU, a substitute
  or a rename (`seatNewcomers`). If two could have been replaced, the page asks (`openSwaps`).
- 12p races the page missed (auto mode started late, or OBS closed) are worked out from the totals in the next results it sees
  (`missed_races.js`), once the mogi has them: `fillMissed` in `auto.js` calls `fillGaps`. The place the user typed has to fit, or the
  scores stay hidden. It can't be done if the room was remade after them, before the page saw another race. After a disconnect the game gives fewer points than Lounge,
  so it goes by the order of the gains. 24p catches up from the map by itself.
- Players with the same name in 12p are told apart by their totals on the results (`splitSameNames`). Someone who
  comes back starts from 0 on the screen, so they're whoever is left over. If that isn't clear, it goes by the names.
- 24p team scores (`room_scores.js`) come from all 24 totals on the map before each race and on the final screen, read by
  `standings.js`. Until those show, the latest race's points come from its results (`addRaceList`), which the game scrolls through
  for about 1.5 seconds, just before the player's own result shows. If it isn't clear what everyone got, the scores wait for the map,
  and the map always wins. Every race gives 144
  points, which shows what the game leaves out when someone quits, comes back from 0, or is replaced by a CPU or substitute.
  Totals that don't add up are ignored. The list changes order when someone leaves, and one-letter names look alike, so totals
  help match players too. If players on different teams are missing points from the same race, the page asks who got what
  (`openDoubts`), unless they were in the race's results. `tests/test_auto_page_room.py` plays all of these.
- Deleting a race (Delete in the page's Edit row, or in Discord) takes its points out of the scores too: `findRemoved` in `auto.js` notices
  race IDs that are gone, and `removeRace` takes them out. It also clears the bot's `team_scores`, and the page sends new ones. When a
  race doesn't count, everyone makes a new room, so in 24p a map where everyone has 0 means the game restarted and the mogi carries on.
- "Report a problem" on the Auto mode page (`report.js`) keeps the problem, a note, what was read and pictures of the race's map
  and results in `auto_reports`, for the admin page only. The pictures show players' names, which is fine there and nowhere
  else. The newest 100 are kept, for 30 days, and each user can send 20 a day.
- Every race's screenshots (`screenshots.js`) are kept in the browser's IndexedDB for the last 20 mogis, by the race's `entry_id`, and shown on the
  Auto mode page and the Mogis page. They show players' names, so they must never be sent. In 24p, `chooseListPictures` picks
  the pictures of the scrolling results that show everyone below 12th.
- The page's Lounge table (`lounge_table.js`) copies a finished mogi as Lounge's `!submit <team size> <tier>` message. In-game
  names often aren't the Lounge ones, so it only fills in clear matches with the Lounge bot's pasted player list,
  and their teammates, who are on the same line. The names stay on the PC.
- Errors: anything that catches and logs an unexpected error should also call `save_error`. Its `source` is shown on the
  admin page, so keep tokens and typed text out of it (web requests use the route's pattern, since real overlay paths
  hold the token). Repeats count up on one row; rows go after 30 days, and only the newest 500 are kept.
- Admin page: every admin route must check `is_admin(session)` on the server (hiding the link isn't enough). Its
  queries (`get_all_*`, `get_command_usage`) cover every user, so nothing else may call them. The page sets names
  with `textContent`, never `innerHTML`.
- Temporary dashboard notice (added 2026-12-22): see the comment above `DASHBOARD_NOTICE` in `bot.py`. Ask first.
- Temporary overlay notice about the customise page (added 2026-12-08, for a month or two): the comment above `OVERLAY_MOVED_AT` in
  `bot.py` lists what to remove. Ask first.

## Deploying

The bot runs as the `mogitracker` systemd service on an Oracle Cloud VM (see `DEPLOY_ORACLE.md`).
Deploy with `scripts/deploy.py` (full command in `CLAUDE.local.md`). It runs the tests (unless that version just passed them), copies `bot.py`,
`mogi_tracker/*.py`, `mogi_tracker/auto_js/*.js` and `requirements.txt`, restarts the bot, and puts the old version back if it doesn't log
in. It refuses while someone is mid-mogi. Other files (`scripts/`, `deploy/`) need copying with `scp`.

**The bot is sandboxed in production** (`deploy/hardening.conf`, installed as a `mogitracker.service.d` drop-in).
It can only write to `data/` (plus a private `/tmp` and `/var/cache/mogitracker`), and can't see `/proc`, use
sudo, or see the rest of the home folder. A feature that writes elsewhere will work locally and fail there. After
adding one that touches files or runs programs, extend `deploy/hardening_probe.py` and run
`bash ~/mogi-bot/deploy/check_hardening.sh` on the VM.

The overlay listens on `OVERLAY_PORT` (8080). `overlay.mogitracker.com` reaches it through a Cloudflare
Tunnel (the `cloudflared` service). Older `http://<ip>:8080` links need the port open in both the OCI subnet's
security list and the VM's firewalld.

`site/` is the Cloudflare Pages project `mogitracker`. Pushing a change to it on `main` publishes it, through
`.github/workflows/deploy-site.yml` (uses the `CLOUDFLARE_API_TOKEN` repository secret). After adding a track, re-run
`./.venv/bin/python scripts/fetch_track_icons.py` on the VM to fetch its icon.

Slash commands sync on startup, globally unless `COMMAND_GUILD_ID` is set. If a new command doesn't show up in
Discord, reload the Discord client. Host, user and key path are in `CLAUDE.local.md` (not committed).

# Mogi Tracker Bot

Discord bot for tracking Mario Kart lounge mogis.

Website: [mogitracker.com](https://mogitracker.com)

## Features

- `/mogi_start` with a 12/24 gamemode picker (Discord also caps placement and race-number inputs)
- `/help` paginated command guide (ephemeral)
- Per-user active mogi enforcement
- Free-text race parser (example: `fo 3`)
- Confirmation output with race points, the mogi's running points total, and accumulated race history
- `/mogi_stop` — ends your mogi; under 12 races, its races count toward track stats only, with buttons to undo or
  delete it
- `/race`, `/edit_race` and `/delete_race` — slash-command race entry that works anywhere the app can be used
  (`/edit_race` can also fix an earlier mogi: pick it in `mogi_id`)
- `/delete_mogi` — pick a finished mogi from a list (date, score, average) to delete it
- `/delete_all_mogis` (irreversible: deletes all of your mogis and race history, after asking you to confirm)
- `/view_mogi` — pick a mogi from a menu (date, score, average; newest first, 25 per page; cancelled mogis
  are left out) to see its races, points per race, and best and worst finish; `mogi_id` (with autocomplete)
  jumps straight to one. Completed mogis have a **Recap card** button
- `/track_stats` (with gamemode: 12 or 24) — paginate months with the Prev/Next buttons, switch to All Time, or flip between Tracks and Routes; lists longer than 50 rows get Page buttons
- `/track_history` (track or route + gamemode) — graph of your placements over time
- `/mogi_history` (with gamemode: 12 or 24) — graph of your points per mogi over time
- `/profile` (with gamemode: 12 or 24) — summary of your completed mogis: average points and placement,
  best mogi, last 5 results, and your best and worst 5 tracks (tracks with 3+ races)
- `/practice` (with gamemode: 12 or 24) — the 3 tracks costing you the most points lately (see [Practice](#practice))
- `/leaderboard` (with gamemode: 12 or 24) — top 10 by average score, per server and globally in DMs, for people who press **Join** (see
  [Leaderboard and comparing](#leaderboard-and-comparing))
- `/compare` (player + gamemode) — your stats side by side with another player's
- Recap card — an image of your score, races and how you did against your average, posted when a mogi finishes
- `/timezone` — set the timezone `/track_stats` and the web dashboard use to group mogis by month (UTC until you
  set one)
- `/overlay` — private link to a live OBS overlay of your current mogi (see [Stream overlay](#stream-overlay))
- Route (connector) races, e.g. `WS -> rKTB 3`
- Custom status showing live totals, e.g. `Tracking 1,234 mogis · 12 servers · 40 users` (completed mogis,
  servers the bot is in, and users who have tracked a mogi; recounted every minute)
- `/mogi_stats` (with gamemode: 12 or 24) — 30 mogis per page with each mogi's total points, opens on your latest

## Setup

1. Create and activate a Python environment.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Copy `.env.example` to `.env` and set `DISCORD_TOKEN`.
4. Optional: set `COMMAND_GUILD_ID` to speed up command sync in one test server.
5. In Discord Developer Portal, enable Message Content Intent for the bot application.
6. Start the bot:

```bash
.venv\Scripts\python.exe bot.py
```

You should see a startup log indicating command sync mode (`guild-only` when `COMMAND_GUILD_ID` is set, otherwise `global`).

## Where it works

- **Servers the bot is added to**: all slash commands, plus typed race entries (below).
- **DMs with the bot**: same as above — slash commands and typed entries both work.
- **Anywhere else, via "Add App" (user install)**: slash commands and buttons only. Discord doesn't send
  the bot channel messages there, so record races with `/race`, `/edit_race` and `/delete_race` instead
  of typing.

## Message format while active mogi is running

- Format: `<track_abbreviation> <placement>`
- Example: `fo 3`
- You can also use full track names, for example: `faraway oasis 3`
- Routes (driving from one track into the next) use `<start> -> <end> <placement>`, e.g. `WS -> rKTB 3`.
  `to`, `>`, `=>` and `→` also work as the separator, and either side can be an abbreviation or full name
  (`Whistlestop Summit to Koopa Troopa Beach 3`). Routes are stored as `WS→rKTB` and tracked separately
  from the 3-lap track.
- Only the 202 real Mario Kart World routes are accepted; anything else is rejected with the list of valid
  destinations from that start track. The SNES courses and the version 1.9.0 sub-courses (`rDH2`,
  `rKTB2`, ...) have no routes.
- Placement must be within the active mogi gamemode range.
- Messages that don't name a known track (chat like `gg 2`) are ignored rather than answered with an error.
  A route with one recognised side (`WS -> KTBB 3`) still gets an error, since it was clearly meant as an entry.
- A near miss gets a "Did you mean" reply instead: `sgb 12` (missing the `r` of `rSGB`) or
  `shy guy bazar 12` is answered with ``Did you mean rSGB (Shy Guy Bazaar)? Send `rSGB 12`.`` Typed messages
  only get this for a close match, so chat stays unanswered; `/race` and the edit commands list up to three
  looser matches.
- Every race entry is saved immediately when you send it.
- While active, you can remove a wrong entry by sending `delete race <number>`.
- To fix one instead, send `edit <race> <placement>` (e.g. `edit 5 3`), or name a course to change the track
  too: `edit 5 FO 3`. `edit race 5 3` also works. To fix an earlier mogi, use `/edit_race` with its `mogi_id`.
- A mogi has a hard limit of 12 races.
- After race 12 is recorded, the bot automatically closes and saves the mogi, and posts its recap card. If the bot can't attach
  files in that channel, it lists the races as text instead.

## Seeded tracks and aliases

- Tracks are seeded from `TRACK_SEED` in `mogi_tracker/database.py`.
- Aliases are generated automatically from both abbreviation and full name forms.
- Routes are defined in `mogi_tracker/routes.py` (sourced from [mariowiki.com/Route](https://www.mariowiki.com/Route))
  and seeded into the same `tracks` table with `kind = 'route'`.

## Mogi Stats Rules

- Use `/mogi_stats gamemode:12` or `/mogi_stats gamemode:24` for completed mogi history.
- If a mogi is stopped before reaching 12 races, its races still count in `/track_stats`, `/track_history` and the
  best and worst tracks in `/profile`. It has no comparable score, so it's left out of every per-mogi stat.
- To leave its races out too, press **Delete** on the `/mogi_stop` reply or use `/delete_mogi`. Mogis stopped with no
  races are cancelled.
- `/track_stats` groups mogis by the month they started in your `/timezone` (UTC by default).

## Practice

`/practice` and the dashboard's "Practise these" panel rank tracks by points lost: the number of races on a track ×
how far your points per race there fall below your average over all tracks. So a track you race often can rank above
one you do worse on. They look at the last 60 days, so tracks you've since got better at drop off; picking a month on
the dashboard uses that month instead. Tracks need at least 3 races, routes are left out, and races from mogis stopped
early count.

## Leaderboard and comparing

`/leaderboard` ranks a server's players, or everyone on the global leaderboard when used in DMs, by average score over
the last 30 days. It needs at least 5 completed mogis in that time, and mogis count wherever they were tracked. 12p
and 24p are ranked separately. The top 10 are shown, plus your own place if you're further down.

Nobody is listed until they press **Join** (there, or on the button offered once when a mogi finishes), separately in each server and for the global leaderboard. Joining also
lets others who joined there use `/compare` with them; **Leave** undoes both. `/compare` covers all time: averages,
best score, the last 5 mogis, and the tracks where each player has the better average place (both need 3+ races on a
track).

Both commands also work in servers where the app is only installed on people's accounts. Discord doesn't tell the bot who
is in those, so names come from when each player last used either command there, and anyone who leaves the server stays
listed until they press **Leave**. In servers the bot is in, names are current and people who left are skipped.

## Points

Each race earns Mario Kart World points for its placement (tables in `mogi_tracker/points.py`). Points are
calculated from the stored placement and the mogi's gamemode, so every saved mogi has them too.

| Place | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13–15 | 16–18 | 19–21 | 22–23 | 24 |
|-------|---|---|---|---|---|---|---|---|---|----|----|----|-------|-------|-------|-------|----|
| 12p   | 15 | 12 | 10 | 9 | 8 | 7 | 6 | 5 | 4 | 3 | 2 | 1 | | | | | |
| 24p   | 15 | 12 | 10 | 9 | 9 | 8 | 8 | 7 | 7 | 6 | 6 | 6 | 5 | 4 | 3 | 2 | 1 |

## Stream overlay

The bot serves a live overlay for OBS: a bar showing all 12 races of your current mogi (course icon,
placement, points; routes as start icon › destination icon) and your running points total. Between
mogis it keeps showing your last mogi (unless you deleted it), and before your first mogi it shows an empty bar so you
can position the source.

1. Run `/overlay` in Discord to get your private link (`/overlay new_link:true` replaces it).
2. In OBS, add a **Browser Source** with that URL and place it at the bottom of your scene. Size it to
   your OBS canvas (Settings → Video → Base Resolution), not your monitor:

   | OBS canvas | Width × Height |
   |------------|----------------|
   | 1080p      | 1920 × 200     |
   | 1440p      | 2560 × 267     |
   | 4K         | 3840 × 400     |

   The bar scales with the source width, so any other size works with height = width × 200 / 1920.
   Stretching a 1920 × 200 source in OBS also works, but the text renders softer on larger canvases.
3. To change how it looks, open the **Customise** link from `/overlay` in your browser. Pick a style
   (Classic or In-game HUD), the background opacity, and whether to show per-race points, with a live
   preview. OBS updates a couple of seconds after you press Save.

You can also add settings to the URL in OBS. They override what you saved on the customise page:

| URL setting                      | Effect                                                              |
|----------------------------------|---------------------------------------------------------------------|
| `?newui=true` / `?newui=false`   | In-game HUD / Classic style                                         |
| `?points=on` / `?points=off`     | Show / hide per-race points                                         |
| `?opacity=70`                    | How solid the background is, 0–100 (default 82, or 68 for the HUD)  |
| `?idle=hide`                     | Hide the bar when no mogi is active (URL only)                      |

Combine them with `&`, e.g. `?idle=hide&opacity=70`.

Server setup: the overlay listens on `OVERLAY_PORT` (default 8080; `0` turns it off). Set
`OVERLAY_PUBLIC_URL` to the address OBS should use (production uses `https://overlay.mogitracker.com`; see
`DEPLOY_ORACLE.md`). Course icons are fetched from [Super Mario Wiki](https://www.mariowiki.com) onto the
server with `python scripts/fetch_track_icons.py` (add `--force` to re-download existing ones); they're
Nintendo artwork, so they're gitignored and not part of this repo. Without them the overlay shows course
abbreviations instead.

## Web dashboard

Users can log in with Discord at `<OVERLAY_PUBLIC_URL>/dashboard` (production:
<https://overlay.mogitracker.com/dashboard>) to see their stats in the browser: headline numbers, points per
mogi, placement spread, best and worst tracks, tracks to practise, every track and route (by month or all time, with each one's
placement history), and every mogi with its races. Open a completed mogi there to fix its tracks and placements, or to
delete it. It has a sidebar on desktop and a single column with tabs
on phones.

It's served by the overlay's web server and only reads the user's Discord id, name and avatar (`identify`
scope). To turn it on, set `DISCORD_CLIENT_ID` and `DISCORD_CLIENT_SECRET` (Discord developer portal → your
app → OAuth2) and add `<OVERLAY_PUBLIC_URL>/dashboard/callback` there as a redirect. Logins last 30 days and
are stored as hashes in the `web_sessions` table.

`<OVERLAY_PUBLIC_URL>/dashboard/admin` is a view-only page for whoever runs the bot: activity, command usage, recent
errors (kept for 30 days), track stats across everyone, users and servers. Only the Discord user IDs in `ADMIN_USER_IDS` (comma-separated) can open it;
anyone else who is logged in gets a 404. It's off when that is empty.

## Running Tests

```bash
python -m pytest -q
```

To see the overlay on your own machine with an example mogi, run `python scripts/preview_overlay.py` and open
<http://127.0.0.1:8796>. <http://127.0.0.1:8796/demo-login> opens the web dashboard with example data, without
a Discord login.

## Deploy (Oracle Always Free)

- Checklist: `DEPLOY_ORACLE.md`
- One-command setup script: `deploy/oracle_setup.sh`

Example:

```bash
DISCORD_TOKEN=YOUR_TOKEN bash deploy/oracle_setup.sh
```

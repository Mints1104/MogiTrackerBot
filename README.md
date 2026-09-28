# Mogi Tracker Bot

Discord bot for tracking Mario Kart lounge mogis.

## Current status

Chunk 0 and Chunk 1 MVP are implemented:

- Project scaffold
- SQLite schema and track seed
- `/mogi_start` with gamemode validation (12/24)
- Optional `/mogi_start debug:true` diagnostics (ephemeral follow-up)
- `/help` paginated command guide (ephemeral)
- Per-user active mogi enforcement
- Free-text race parser (example: `fo 3`)
- Confirmation output with accumulated race history
- `/mogi_stop`
- `/mogi_delete`
- `/mogi_reset` (irreversible: deletes all of your mogis and race history)
- `/mogi_edit_race`
- `/view_mogi`
- `/track_stats` (with gamemode: 12 or 24) — paginate months with the Prev/Next buttons, or switch to All Time
- `/track_history` (track + gamemode) — graph of your placements on one track over time
- `/mogi_stats` (with gamemode: 12 or 24) — 30 mogis per page, opens on your latest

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

## Message format while active mogi is running

- Format: `<track_abbreviation> <placement>`
- Example: `fo 3`
- You can also use full track names, for example: `faraway oasis 3`
- Placement must be within the active mogi gamemode range.
- Every race entry is saved immediately when you send it.
- While active, you can remove a wrong entry by sending `delete race <number>`.
- A mogi has a hard limit of 12 races.
- After race 12 is recorded, the bot automatically closes and saves the mogi.

## Seeded tracks and aliases

- Tracks are seeded from `TRACK_SEED` in `mogi_tracker/database.py`.
- Aliases are generated automatically from both abbreviation and full name forms.
- Manual alias overrides can be defined in `TRACK_ALIASES`.

## Mogi Stats Rules

- Use `/mogi_stats gamemode:12` or `/mogi_stats gamemode:24` for completed mogi history.
- If a mogi is stopped before reaching 12 races, it is marked as cancelled and hidden from stats output.

## Running Tests

```bash
python -m pytest -q
```

## Deploy (Oracle Always Free)

- Checklist: `DEPLOY_ORACLE.md`
- One-command setup script: `deploy/oracle_setup.sh`

Example:

```bash
DISCORD_TOKEN=YOUR_TOKEN bash deploy/oracle_setup.sh
```

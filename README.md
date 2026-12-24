# Mogi Tracker

A Discord bot that tracks your Mario Kart World lounge mogis. Type `fo 3` after a race and it works out your points,
keeps your stats and can show the mogi live on your stream.

[Add to Discord](https://discord.com/oauth2/authorize?client_id=1485646157102452806) ·
[Website](https://mogitracker.com) · [Docs](https://mogitracker.com/docs/) ·
[Dashboard](https://overlay.mogitracker.com/dashboard)

## Features

- **Race tracking:** type a track and your placement, or use `/race`. Works in servers and DMs, for 12 and 24 players.
- **Routes:** races between two tracks, like `WS -> rKTB 3`, have their own stats.
- **Stats:** averages, best and worst tracks, and graphs over time.
- **Recap card:** an image of your score and races after every mogi.
- **Practice:** `/practice` lists the tracks costing you the most points.
- **Leaderboard:** rank against your server and compare stats. You're only listed if you join.
- **Stream overlay:** a live bar for OBS with your races and points.
- **Auto mode:** adds your races for you by watching your game through OBS.
- **Web dashboard:** see your stats and fix old mogis in your browser.

The [docs](https://mogitracker.com/docs/) cover every command, track name and overlay setting.

## Run it yourself

You need Python 3.9 or newer and a bot from the [Discord developer portal](https://discord.com/developers/applications)
with **Message Content Intent** turned on.

1. Install the dependencies, ideally in a virtual environment:

   ```bash
   pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and set `DISCORD_TOKEN`. To try commands in one test server, set `COMMAND_GUILD_ID` too.
3. Start the bot:

   ```bash
   python bot.py
   ```

### Overlay and dashboard

The bot also runs a web server for these, on port 8080 unless you change `OVERLAY_PORT`.

- **Overlay:** set `OVERLAY_PUBLIC_URL` to the address OBS should use. Run `python scripts/fetch_track_icons.py` to
  download the course icons from [Super Mario Wiki](https://www.mariowiki.com). They're Nintendo artwork, so they aren't
  in this repo. Without them, the overlay shows track abbreviations.
- **Dashboard:** set `DISCORD_CLIENT_ID` and `DISCORD_CLIENT_SECRET`, then add
  `<OVERLAY_PUBLIC_URL>/dashboard/callback` as a redirect in the developer portal, under OAuth2.
- **Auto mode:** set `AUTO_MODE_PUBLIC=true` to open it to everyone. It needs the dashboard.
- **Admin page:** put your Discord user ID in `ADMIN_USER_IDS` to see activity and errors at `/dashboard/admin`.

To host it on a free Oracle Cloud server, follow [DEPLOY_ORACLE.md](DEPLOY_ORACLE.md).

## Development

It's built with discord.py, SQLite, aiohttp and matplotlib.

| Path | What's in it |
|------|--------------|
| `bot.py` | Commands and typed race entries |
| `mogi_tracker/` | Database, stats, charts, overlay and dashboard |
| `site/` | mogitracker.com and the docs |
| `scripts/` | Deploying, backups, course icons and the local preview |
| `tests/` | Tests |

[CODE_GUIDE.md](CODE_GUIDE.md) explains how it all fits together.

Run the tests:

```bash
python -m pytest -q
```

To see the overlay and dashboard with example data, without a Discord bot:

```bash
python scripts/preview_overlay.py
```

Then open <http://127.0.0.1:8796> for the overlay and its settings, or <http://127.0.0.1:8796/demo-login> for the
dashboard.

---

An unofficial fan project, not affiliated with Nintendo.

# Code guide

How the code fits together, for someone reading it for the first time. You don't need to read all of it: pick one thing
the bot does and follow it from start to finish.

## The big picture

There's one program, `bot.py`. When it runs, it does two jobs:

- **Discord bot:** answers slash commands and typed races like `FO 3`.
- **Web server:** serves the stream overlay, the dashboard and the Auto mode page.

Both use the same database, one SQLite file.

```
Discord message or command ──► bot.py ──────────────┐
OBS overlay ─────────────────► overlay.py ──────────┼──► database.py ──► SQLite file
Dashboard and Auto mode ─────► dashboard.py ────────┘
```

Python runs on the server. JavaScript runs in the user's browser. The website (`site/`) is separate and doesn't talk to
the bot.

## Start here: a typed race

This is the heart of the bot, and the shortest path through it. Someone types `FO 3` in Discord:

1. `on_message` in `bot.py` gets the message. `ENTRY_PATTERN` checks that it looks like a track and a number. If not, the
   bot ignores it.
2. `get_active_mogi` in `database.py` finds the mogi they're playing. If there isn't one, `finished_mogi_reply` in `bot.py`
   checks whether they're fixing a race in the mogi that just ended, and tells them how.
3. `record_race_entry` in `bot.py` does the main work. It calls `resolve_course` to turn `FO` into Faraway Oasis, and
   checks the placement isn't higher than the number of players.
4. `add_race_entry` in `database.py` saves the race.
5. `race_added` in `bot.py` writes the reply. After race 12 it also ends the mogi.
6. `on_message` sends the reply with `answer_typed`, which tries the channel and then their DMs if replying fails. After
   race 12, `send_mogi_saved` sends the recap card too. If saving fails, they're told to type it again.

The `/race` command does the same from step 3, so both always behave the same way. `tests/test_race_entry.py` shows what
should happen in each case.

## A slash command: `/practice`

1. `register_commands` in `bot.py` has every command. Search for `name="practice"`.
2. It asks `database.py` for the user's recent races.
3. `find_practice_tracks` in `practice.py` works out which tracks lose the most points. It's short, and it has no
   Discord or database code in it.
4. `build_practice_embed` in `bot.py` turns that into a message.

Most commands go like this: **get the data, work something out, write the reply.**

## The overlay

1. OBS opens the page in `overlay.py` (`OVERLAY_PAGE`).
2. Every 2 seconds, the page asks the bot for `state.json`.
3. `build_overlay_state` answers with the mogi, its races and how the user wants it to look.
4. The page redraws itself.

## Auto mode: from the screen to Discord

The hardest part of the code, so leave it for last. It all happens in the browser until step 5. The files are in
`mogi_tracker/auto_js/`.

1. `worker.js` gets about 4 pictures of the game a second and checks each one (`look`).
2. `recognise.js` finds things by colour and position: the map's label, and the player's row on the results.
3. `track_reader.js` reads the track's name with Tesseract, which turns pictures of text into text.
4. `race_reader.js` waits until several reads agree. Then `auto.js` has a track and a place, which make a race.
5. `auto.js` sends the race to the bot (`sendUntilAnswered`), and tries again if the bot can't be reached.
6. `dashboard.py` checks who's logged in, and `auto_races.py` checks that what they sent makes sense.
7. `add_auto_race` in `bot.py` saves the race and posts it in Discord.

`screenshots.js` keeps a screenshot of each race's results in the player's own browser, and shows them on this page and the Mogis page.

Scores for everyone else come from the same pictures: `team_scores.js` for 12 players, and `room_scores.js` and
`standings.js` for 24. `missed_races.js` works out 12-player races the page missed.

## Where to look

| I want to change... | Look in |
|---|---|
| A command or a reply | `bot.py` |
| The text in `/help` | `HELP_COMMANDS` in `bot.py` |
| What gets saved, or a stat | `mogi_tracker/database.py` |
| The tracks | `TRACK_SEED` in `mogi_tracker/database.py` |
| Points for each place | `mogi_tracker/points.py` |
| The charts or the recap card | `mogi_tracker/charts.py`, `mogi_tracker/recap.py` |
| How the overlay looks | `OVERLAY_PAGE` in `mogi_tracker/overlay.py` |
| How the dashboard looks | `mogi_tracker/dashboard_page.py` |
| The dashboard's Overlay tab | `mogi_tracker/overlay_tab.py` |
| What the dashboard shows | `mogi_tracker/dashboard.py` |
| The Auto mode page's text | the functions ending in `Html` in `mogi_tracker/auto_js/auto.js` |
| The website or docs | `site/` |

Long files have headings like `# --- Buttons and menus ---`. Search for `# ---` to jump between them.

## Words you'll see

| Word | Meaning |
|---|---|
| mogi | 12 races in a row with the same players |
| 12p, 24p, `gamemode` | How many players are in the mogi |
| placement | Where you finished a race |
| route | A race from one track to another, like `WS→rKTB` |
| course | A track or a route |
| abbr | A track's short name, like `FO` |
| seat | In 24p scores, one of the 24 places in the room. A CPU or substitute can take over someone's seat |
| standings | Everyone's total points |
| embed | Discord's name for a message in a box with a coloured edge |
| view | discord.py's name for the buttons under a message |
| guild | Discord's name for a server |
| token | A long secret that works like a password |
| migration | Code that updates a database made by an older version |

And some Python:

| Code | Meaning |
|---|---|
| `async def`, `await` | A function that can wait, for Discord to answer for example, while the bot does other things |
| `@dataclass` | A small class that only holds data |
| `-> str \| None` | The function gives back text, or nothing |
| `_name` | Only meant to be used inside its own file or class |
| `"""text"""` under a function | What the function does. Read these first |

## Try things safely

None of these touch the real bot or its data.

Run the tests. They take a minute or two:

```bash
python -m pytest -q
```

Run one file of them:

```bash
python -m pytest -q tests/test_points.py
```

Open the overlay and dashboard with made-up data:

```bash
python scripts/preview_overlay.py
```

A good way to learn a function is to break it: change a number in `points.py`, run its tests, and see what fails. Then
undo it with `git checkout mogi_tracker/points.py`, which throws away your changes to that file.

Don't run `bot.py` on your PC with the real bot's token. Two copies would answer the same messages.

## What to read, in order

1. `mogi_tracker/points.py`: about 20 lines, and everything else uses it.
2. `mogi_tracker/practice.py`: one small feature from start to finish.
3. `on_message` and `record_race_entry` in `bot.py`.
4. `add_race_entry` and `get_mogi_stats_for_user` in `mogi_tracker/database.py`, to see how it saves and reads.
5. One slash command you use a lot.
6. `mogi_tracker/auto_js/race_reader.js`, once the rest makes sense.

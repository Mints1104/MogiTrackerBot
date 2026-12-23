# Auto mode

Watches Mario Kart World in OBS, shows each race it reads and adds it to your mogi in the bot. Works for 12-player mogis, with or without teams, with the game in English. Routes aren't recognised as routes yet.

## Set up (once)

1. In OBS, open **Tools > WebSocket Server Settings** and tick **Enable WebSocket server**. Keep the password on.
2. Press **Show Connect Info**, copy the password, and paste it between the quotes after `OBS_PASSWORD=` in
   `settings.env`. If that file is missing, copy `settings.env.example` and rename it.

3. To have races added to your mogi, open **Auto mode** on the web dashboard, press **Make a key**, and paste it between
   the quotes after `BOT_KEY=` in `settings.env`. Add that line if it isn't there. Without a key, races are only shown in
   the window. Anyone with the key can add races to your mogi, so keep it private; **Replace key** stops the old one.

## Use

Double-click `start.bat` before the mogi, type the format (like `2v2`), and leave the window open. If you just press Enter,
it works the format out from the names. You can type a different format at any time, such as before your next mogi. Press Ctrl+C to stop.

### Adding races to your mogi

Run `/mogi_start` for a 12p mogi first, in a channel the bot can post in. After each race the bot saves it and posts it
there. `edit race 5 3` and `delete race 5` work as usual.

- If you type a race yourself, it isn't added twice, and your place is the one that's kept.
- If a race can't be read, nothing is sent. Type it in Discord before the next race finishes, so the order stays right.
- If the connection drops, it keeps trying until the bot answers. Closing the window loses races that haven't been sent.
- Only the track and your place are sent. Team scores and other players' names stay on your PC.

### Team scores

When players' names start with their team's tag, each team's points are added up and shown after every race. It works in
2v2, 3v3, 4v4 and 6v6, and says nothing in a free for all. Points are the Lounge ones, as if the room was full, so after
someone disconnects they differ from the game's. Whoever disconnected gets 1 point for each race they miss.
A full 12-player mogi adds up to 984 points (82 a race), and it tells you if the scores so far don't add up.
When two people miss the same race they still get 1 each, so the total is 1 lower, and it shows the total to expect.

Tags are matched by their shape, so symbols and Japanese work too. If a tag can't be read, the team gets a number, like
`#3`, and is listed by where its players finished. With the game's own teams on, it gets its colour instead.

If someone is in the wrong team, type their name and tag in the window and press Enter, like `Warren = W`. You can also use
their place in the latest race, like `7th = W`. Scores from
earlier races are corrected too. They only cover races it has seen, so start it before race 1.

### If something can't be read

A `?` means it couldn't read something. When it can't read a track, it saves the picture in `unsure/`.

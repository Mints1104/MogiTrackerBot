// The dashboard's Auto mode page. It reads races from OBS's virtual camera and adds them to the player's mogi. Reading
// carries on while other dashboard pages are open, so everything it knows is kept here and not in the page.
import { openCamera } from "./camera.js";
import { STARTS } from "./routes.js";
import { createRaceReader } from "./race_reader.js";
import { createNameReader, nameUrl } from "./track_reader.js";
import { createLoungeTable } from "./lounge_table.js";
import { createReport } from "./report.js";
import { createViewer, downloadAll, keepShots, removeShots, shotsFrom, shotsOf } from "./screenshots.js";
import { ROOM, RoomScores } from "./room_scores.js";
import { FREE_FOR_ALL, TeamScores, looksLikeTeams } from "./team_scores.js";

const NO_PICTURE_MS = 5000, STILL_MS = 30000;
// How long OBS's "camera off" picture has to show, as it can flash up while the camera starts.
const CAMERA_OFF_MS = 1000;
const FIRST_RETRY_MS = 5000, LONGEST_RETRY_MS = 60000;
// How long before its result a race is taken to have started, if its map wasn't seen.
const RACE_MS = 180000;
// Reconnecting to OBS while the map is up reads the same map again.
const SAME_RACE_MS = 60000;
// How long to wait for another tab to stop reading.
const TURN_MS = 1500;
const OTHER_TAB = "Auto mode is already running in another tab. Use that one, or close it and press Connect OBS here.";
const FORMATS = [["", "Work it out"], [String(FREE_FOR_ALL), "FFA"], ["2", "2v2"], ["3", "3v3"], ["4", "4v4"], ["6", "6v6"]];
const MAX_TAG = 8;
const SOUND_KEY = "auto-sound", TEAMS_KEY = "auto-teams", CHECKED_KEY = "auto-picture-checked", CLOSED_KEY = "auto-picture-closed";
// The camera this tab is reading, so it can connect again after a refresh. Gone once the player presses Stop.
const CAMERA_KEY = "auto-camera";
// The race being played, so a refresh doesn't forget its track. After this long, it must be over.
const RACE_KEY = "auto-race", LONGEST_RACE_MS = 6 * 60000;
// No race is this short, so results this soon after the last ones are the same ones, seen again after
// reloading or reconnecting.
const SHORTEST_RACE_MS = 30000;

// `tools` are the dashboard's own helpers, and `isOpen` says whether this page is the one showing.
// `guide` links to the setup guide, or is empty.
export function createAutoMode({ api, esc, ordinal, courseIcon, options, isOpen, onSaved, guide }) {
  let endTurn = null;  // lets another tab read, or null if this one isn't
  // "off", "starting", "on", "still" (the picture isn't changing), "camera off" (OBS's virtual camera is) or "lost".
  let phase = "off", problem = "", unreachable = false, reconnecting = false;
  // The first time OBS is connected, the player is asked if the picture is right: "ask", "fix" (it isn't) or "" once it is.
  let pictureCheck = localStorage.getItem(CHECKED_KEY) ? "" : "ask";
  const checkingPicture = () => reading() && phase !== "camera off" && pictureCheck !== "";
  // The mogi from the server, and the one races went into, which stays on the page once it's finished.
  let mogi = null, playedMogi = null;
  // Where races of a mogi started here get posted, or null. And whether one is being started or cancelled, and what went wrong.
  let postsIn = null, starting = false, startProblem = "";
  // The race being played: { track, started }. The track is null until enough reads agree.
  let current = null, mapSeen = 0;
  // Races that need the player: { id, track, place, started, finished, text, canAdd }.
  let help = [], courses = {};
  let stream = null, worker = null, cameras = [], cameraId = "", lastPicture = 0, audio = null;
  let sending = Promise.resolve();
  // Team scores: the mogi they're for, the latest race with a result, and what the overlay was last sent.
  let nameReader, scoresMogi = null, lastRace = null, sentTeams = "";
  // Whether the scores from before a reload have been looked for, and when the latest race was added to them.
  let lookedForSaved = false, addedAt = 0;
  // For taking deleted races out of the scores. `known` is the races the mogi last had, and `removed` the ones that have gone
  // since. In 12p, each race in the scores has a key here, and `saved` has the race it was saved as.
  let known = { mogi: null, ids: [] }, removed = [], raceKeys = [], saved = {};
  const loadNameReader = () => (nameReader ??= createNameReader().catch((error) => { nameReader = undefined; throw error; }));
  const readName = async (...name) => (await loadNameReader())(...name);
  // Both come from each race's results. In 24p, everyone's totals on the next map or the final screen then check them.
  const smallScores = new TeamScores(readName), roomScores = new RoomScores(readName);
  let scores = smallScores, covered = false, formatMogi = null;
  const pickScores = () => { if (mogi) scores = mogi.gamemode === ROOM ? roomScores : smallScores; };
  const video = Object.assign(document.createElement("video"), { muted: true, playsInline: true });

  const reading = () => phase === "on" || phase === "still" || phase === "camera off";
  const report = createReport({ api, esc, ordinal, mogi: () => shown(), draw: () => draw("report"), facts: () => ({
    phase, problem, unreachable, waiting: help.length, track: current?.track ?? null, camera: stream?.getVideoTracks()[0]?.getSettings().height ?? null,
    // Tags and points, without the players' names.
    scores: mogi && teamsShown() ? { races: scores.raceCount, format: scores.teamSize, settled: scores.settled, teams: scores.teams(), players: scores.playerScores().map((player) => player.points) } : null,
  }) });
  const table = createLoungeTable({ esc, finished: () => (
    shown() && teamsShown() && scores.raceCount >= 12 && !missingRaces() ? { mogi: mogi.id, scores, room: mogi.gamemode, isFreeForAll: showsPlayers() } : null
  ) });
  // Each race's screenshots, by the bot's ID for it: { pictures, url }, where `url` is for the small one in the list.
  let shots = new Map(), shotsMogi = null;
  const viewShots = createViewer({ esc, ordinal }), picturesOf = () => new Map([...shots].map(([id, { pictures }]) => [id, pictures]));
  const newId = () => crypto.randomUUID().replaceAll("-", "");

  // Races

  function setCurrent(race) {
    current = race;
    if (race?.track) sessionStorage.setItem(RACE_KEY, JSON.stringify({ track: race.track, startedAt: Date.now() - (performance.now() - race.started) }));
    else sessionStorage.removeItem(RACE_KEY);
  }
  // The race from before a refresh, or null.
  function savedRace() {
    const saved = JSON.parse(sessionStorage.getItem(RACE_KEY)), ago = saved ? Date.now() - saved.startedAt : Infinity;
    return ago < LONGEST_RACE_MS ? { track: saved.track, started: performance.now() - ago } : null;
  }
  // The map is up, so a race is about to start.
  function onMap() {
    mapSeen = performance.now();
    // One sighting isn't enough to give up on a race whose track is known. onTrack does that.
    if (current?.track) return;
    setCurrent({ track: null, started: mapSeen });
    draw("main");
  }
  // The finish of a route whose start isn't clear, or null.
  const routeEnd = (track) => (track?.startsWith("? → ") ? track.slice(4) : null);
  const whereFrom = (finish) => `This route ends at ${finish}. Where did it start?`;
  // Where the name was goes on the admin page, so the route can be fixed.
  function reportRoute(finish, [x, y]) {
    api("auto/unclear_route", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ finish, x: Math.round(x), y: Math.round(y) }) })
      .catch((error) => console.warn("Couldn't report the route:", error));
  }
  // Until race 1 is added, a map could just be the player looking at it while they wait, so it isn't a missed race.
  const beforeRace1 = () => !mogi?.active || !(mogi.races.length || help.some((race) => race.canAdd));
  // The map's track has been read. `spot` is where its name was, for routes.
  function onTrack(name, spot) {
    const waiting = beforeRace1();
    if (current?.track && !waiting) {
      if (current.track === name && mapSeen - current.started < SAME_RACE_MS) return;
      missed();
    }
    setCurrent({ track: name, started: mapSeen });
    if (routeEnd(name) && !waiting) reportRoute(routeEnd(name), spot);
    draw("main");
  }
  // The player's result is on the screen: adds the race, or asks about whatever wasn't clear. `place` is null if it couldn't
  // be read.
  function onPlace(place) {
    const now = performance.now(), race = { id: newId(), track: current?.track ?? null, place, started: current?.started ?? now - RACE_MS, finished: now, photos: report.photos() };
    setCurrent(null);
    lastRace = race;
    if (race.track && !routeEnd(race.track) && place) send(race);
    else if (race.track && place) ask(race, whereFrom(routeEnd(race.track)));
    else if (routeEnd(race.track)) ask(race, `${whereFrom(routeEnd(race.track))} Your place wasn't clear, so check that too.`);
    else if (race.track) ask(race, "The track was clear, but your place wasn't. Check it, then add it.");
    else ask(race, "Your place was clear, but the track wasn't. Check it, then add it.");
    draw("main");
  }
  // A new map came up before the last race's result was seen.
  function missed() {
    const race = { id: newId(), place: null, finished: performance.now(), ...current };
    ask(race, `A new race started before it saw the result of this one. If you finished it, add your place.${routeEnd(race.track) ? " " + whereFrom(routeEnd(race.track)) : ""}`);
  }
  // Shows "A race needs your help". Without `canAdd`, there's only an OK button.
  function ask(race, text, canAdd = true) {
    help.push({ ...race, text, canAdd });
    beep();
    draw("help");
  }

  // Races go one at a time, so they're added in the order they were played.
  function send(race) {
    sending = sending.then(() => sendUntilAnswered(race));
    return sending;
  }
  // Keeps trying until the bot answers. If it says no, the player is told why.
  async function sendUntilAnswered(race) {
    for (let wait = FIRST_RETRY_MS; ; wait = Math.min(wait * 2, LONGEST_RETRY_MS)) {
      try {
        const now = performance.now();
        if (!unreachable) await refresh();
        const answer = await api("auto/race", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            // The same ID on every try, so the bot never adds a race twice.
            id: race.id,
            track: race.track,
            placement: race.place,
            gamemode: race.place > 12 ? 24 : mogi?.active ? mogi.gamemode : 12,
            started_ago: (now - race.started) / 1000,
            finished_ago: Math.max(0, now - race.finished) / 1000,
          }),
        });
        unreachable = false;
        if (["saved", "repeat", "typed"].includes(answer.status)) {
          await refresh(true);
          saved[race.id] = mogi?.races.at(-1)?.id;
          if (mogi && mogi.id === scoresMogi) saveTeams();
          if (mogi) report.onSaved(race, mogi);
          saveShots(race);
          onSaved();
        } else {
          race.refused = true;
          ask(race, answer.message, false);
        }
        draw("status");
        return;
      } catch (error) {
        if (/^HTTP 4/.test(error.message)) {
          race.refused = true;
          ask(race, "The bot didn't accept this race. Type it in Discord.", false);
          return;
        }
        unreachable = true;
        draw("status");
        await new Promise((resolve) => setTimeout(resolve, wait));
      }
    }
  }
  // Gets the mogi from the bot again, and redraws the page if it changed. `added` is whether this page just added a race.
  async function refresh(added = false) {
    const { mogi: found, posts_in: place } = await api("auto/mogi");
    if (added && found) playedMogi = found.id;
    const otherMogi = JSON.stringify(found) !== JSON.stringify(mogi), changed = added || place !== postsIn || otherMogi;
    if (otherMogi) startProblem = "";
    mogi = found;
    postsIn = place;
    pickScores();
    loadShots();
    forgetFormat();
    if (!lookedForSaved) restoreTeams();
    findRemoved();
    if (!changed) return;
    // A missed race can be typed after the next one has been seen.
    sending = sending.then(() => {
      if (!fillMissed()) return;
      saveTeams();
      return shareTeams();
    }).catch((error) => console.error(error));
    draw("main");
    draw("status");
    if (mogi && !(added || document.activeElement?.closest("#auto-teams"))) draw("teams");
  }

  // Races deleted here or in Discord.
  function findRemoved() {
    const ids = mogi ? mogi.races.map((race) => race.id) : [], left = known.mogi === mogi?.id ? [...known.ids] : [];
    const gone = left.filter((id) => !ids.includes(id));
    for (const id of gone) {
      removed.push({ mogi: mogi.id, id, number: left.indexOf(id) + 1 });
      left.splice(left.indexOf(id), 1);
    }
    known = { mogi: mogi?.id ?? null, ids };
    if (!gone.length) return;
    editing = null;  // the races after it have other numbers now
    for (const id of gone) removeShots(id).catch((error) => console.warn("Couldn't delete a screenshot:", error));
    // Not while a race is being added to the scores.
    sending = sending.then(() => {
      takeOut();
      return shareTeams();
    }).catch((error) => console.error(error));
  }
  // Takes the races in `removed` out of the scores.
  function takeOut() {
    const races = removed.filter((race) => race.mogi === scoresMogi && race.mogi === mogi?.id);
    removed = [];
    if (!races.length) return;
    for (const { id, number } of races) {
      if (scores === roomScores) scores.removeRace(number);
      else {
        const at = raceKeys.findIndex((key) => key !== null && saved[key] === id);
        if (at < 0) continue;  // this page didn't see it
        scores.removeRace(at);
        raceKeys.splice(at, 1);
      }
    }
    sentTeams = "";  // the bot forgot them too
    saveTeams();
  }

  // Screenshots

  function showShots(id, pictures) {
    if (shots.has(id)) URL.revokeObjectURL(shots.get(id).url);
    shots.set(id, { pictures, url: URL.createObjectURL(pictures[0].picture) });
  }
  // Brings back the ones from before a refresh.
  async function loadShots() {
    if (!mogi || shotsMogi === mogi.id) return;
    const id = shotsMogi = mogi.id;
    for (const { url } of shots.values()) URL.revokeObjectURL(url);
    shots = new Map();
    const found = await shotsOf(id).catch((error) => { console.warn("Couldn't get the screenshots:", error); return new Map(); });
    if (shotsMogi !== id || !found.size) return;
    for (const [race, pictures] of found) if (!shots.has(race)) showShots(race, pictures);
    draw("main");
  }
  // Keeps a race's screenshots once the bot has the race. Its pictures can still be coming in then, so this is called for each.
  function saveShots(race) {
    const id = race && saved[race.id], added = mogi?.races.find((other) => other.id === id);
    const pictures = added && race.photos ? shotsFrom(race.photos, { gamemode: mogi.gamemode, place: race.place, ordinal }) : [];
    if (!pictures.length || shotsMogi !== mogi.id) return;
    showShots(id, pictures);
    draw("main");
    keepShots(mogi.id, id, pictures).catch((error) => console.warn("Couldn't keep a screenshot:", error));
  }

  // Teams

  // The format picked for one mogi shouldn't carry on into the next.
  function forgetFormat() {
    if (!mogi || mogi.id === formatMogi) return;
    const isNext = formatMogi !== null;
    formatMogi = mogi.id;
    if (!isNext) return;
    smallScores.teamSize = roomScores.teamSize = null;
    worker?.postMessage({ lookForColours: scores.couldHaveColours });
    draw("teams");
  }

  // Adds a 12p race's results to the scores. `pictures` are a few reads of the same results.
  function onResults(pictures, place) {
    const race = lastRace;
    // After the race is saved, so it's known which mogi it's in.
    sending = sending.then(async () => {
      if (race.refused) return;
      await refresh().catch(() => {});
      takeOut();
      if (mogi?.gamemode !== 12) return;
      if (scoresMogi === mogi.id && Date.now() - addedAt < SHORTEST_RACE_MS) return;
      if (scoresMogi !== mogi.id) scores.reset();
      scoresMogi = mogi.id;
      await scores.addRace(pictures, place);
      raceKeys = [...raceKeys, race.id].slice(-scores.raceCount);
      addedAt = Date.now();
      fillMissed();
      saveTeams();
      await shareTeams();
    }).catch((error) => console.error(error));
    return sending;
  }
  // Adds the 12p races this page didn't see, once the mogi has them. Returns whether it did.
  function fillMissed() {
    if (scores !== smallScores || mogi?.id !== scoresMogi || !scores.gaps.length) return false;
    const seen = new Set(raceKeys.map((key) => saved[key])), missed = mogi.races.filter((race) => !seen.has(race.id));
    // Otherwise one that was seen isn't in the mogi yet, so it's not clear which is which.
    if (missed.length !== missingRaces()) return false;
    const filled = scores.fillGaps(missed);
    for (const { at, ids } of filled) {
      raceKeys.splice(at, 0, ...ids);
      for (const id of ids) saved[id] = id;
    }
    return filled.length > 0;
  }
  // What everyone got in a 24p race.
  function onRaceList(rows) {
    sending = sending.then(async () => {
      await refresh().catch(() => {});
      takeOut();
      if (mogi?.gamemode !== ROOM || scoresMogi !== mogi.id) return;
      scores.addRaceList(rows);
      saveTeams();
      await shareTeams();
    }).catch((error) => console.error(error));
    return sending;
  }
  // Everyone's totals in 24p, from the map or the final screen (`final`).
  function onStandings(rows, final) {
    sending = sending.then(async () => {
      await refresh().catch(() => {});
      takeOut();
      if (mogi?.gamemode !== ROOM) return;
      // Once a mogi is over, only its last race can still be missing. A map would be from the next one.
      if (!mogi.active && !(final && scoresMogi === mogi.id)) return;
      if (scoresMogi !== mogi.id) scores.reset();
      scoresMogi = mogi.id;
      const result = await scores.addStandings(rows, final);
      covered = result === "covered";
      if (final && result === "unclear") worker?.postMessage({ finalAgain: true });
      if (result === "added") saveTeams();
      await shareTeams();
    }).catch((error) => console.error(error));
    return sending;
  }
  // The scores are kept in this browser, because they have pictures of the players' names, so reloading the page doesn't
  // lose them.
  function saveTeams() {
    try {
      localStorage.setItem(TEAMS_KEY, JSON.stringify({ mogi: scoresMogi, addedAt, known, raceKeys, saved, scores: scores.save() }));
    } catch (error) {
      console.warn("Couldn't keep the team scores:", error);
    }
  }
  // Brings those scores back, if they're for the mogi that's still running.
  function restoreTeams() {
    lookedForSaved = true;
    try {
      const kept = JSON.parse(localStorage.getItem(TEAMS_KEY));
      if (!kept) return;
      if (!mogi?.active || kept.mogi !== mogi.id) return localStorage.removeItem(TEAMS_KEY);
      scores.restore(kept.scores);
      scoresMogi = kept.mogi;
      addedAt = kept.addedAt;
      known = kept.known ?? known;
      saved = { ...kept.saved, ...saved };
      raceKeys = kept.raceKeys ?? Array(scores.raceCount).fill(null);
    } catch (error) {
      console.warn("Couldn't bring back the team scores:", error);
      scores.reset();
      localStorage.removeItem(TEAMS_KEY);
    }
  }
  const teamsShown = () => mogi && mogi.id === scoresMogi && (scores.raceCount > 0 || covered);
  // Races in the mogi whose results this page didn't see. The teams' points would be short, so the overlay hides them.
  // In 24p, a race's points can have to wait for the next map.
  const missingRaces = () => Math.max(0, mogi.races.length - scores.raceCount - (scores === roomScores ? 1 : 0));
  // In 12p, missed races can be worked out once the mogi has them, but only if the user's place in them fits.
  const missingHint = () => (scores === smallScores && scores.gaps.length ? " Check the places of any races you added yourself." : "");
  // Sends the teams' tags and points to the overlay. The players' names stay here.
  async function shareTeams() {
    draw("teams");
    if (!teamsShown() || !scores.raceCount) return;
    const teams = missingRaces() ? null : scores.teams();
    const body = JSON.stringify({ mogi: mogi.id, races: scores.raceCount, teams });
    if (body === sentTeams) return;
    await api("auto/teams", { method: "POST", headers: { "Content-Type": "application/json" }, body });
    sentTeams = body;
  }
  const changeTeams = () => {
    if (teamsShown()) saveTeams();
    draw("teams");
    sending = sending.then(shareTeams).catch((error) => console.error(error));
  };

  // The camera

  // Chrome and Edge can hand the camera straight to the worker. Firefox can't yet, so there it's played in a hidden
  // video, and the worker asks for a picture of it 4 times a second. Safari is left out: it freezes in background tabs.
  const hasProcessor = "MediaStreamTrackProcessor" in window;
  const isFirefox = /firefox/i.test(navigator.userAgent) && "VideoFrame" in window;
  const hiddenVideo = document.createElement("video");
  hiddenVideo.muted = true;

  // Gives the worker one picture from the hidden video.
  function sendPicture(reader) {
    // A camera that has stopped leaves its last picture in the video, which would look like it's still going.
    const [track] = stream?.getVideoTracks() ?? [];
    if (track?.readyState !== "live" || track.muted || hiddenVideo.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) return;
    const frame = new VideoFrame(hiddenVideo, { timestamp: performance.now() * 1000 });
    reader.postMessage({ frame }, [frame]);
  }

  // Only one tab can read at a time, because each would send every race. The browser gives the turn to the next tab once this
  // one lets go or closes. Gives whether this tab has it.
  async function takeTurn() {
    if (endTurn) return true;
    return new Promise((resolve, reject) => {
      // Waits a little, as the page from before a refresh can take a moment to go.
      navigator.locks.request("auto-mode", { signal: AbortSignal.timeout(TURN_MS) }, () => {
        resolve(true);
        return new Promise((done) => { endTurn = done; });
      }).catch((error) => (error.name === "TimeoutError" || error.name === "AbortError" ? resolve(false) : reject(error)));
    });
  }

  // Everything behind the Connect OBS button: opens the camera, starts the worker and sends it the pictures.
  async function connect(id = "") {
    problem = "";
    if (!hasProcessor && !isFirefox) {
      problem = "This needs Chrome, Edge or Firefox on a computer.";
      return draw("status");
    }
    phase = "starting";
    if (pictureCheck) pictureCheck = "ask";
    draw();
    try {
      if (!await takeTurn()) {
        disconnect();
        problem = OTHER_TAB;
        return draw();
      }
      audio ??= new AudioContext();  // silent until a click, which it may not have had after a refresh
      stream?.getTracks().forEach((track) => track.stop());
      stream = await openCamera(id);
      const [track] = stream.getVideoTracks();
      cameras = (await navigator.mediaDevices.enumerateDevices()).filter((device) => device.kind === "videoinput");
      cameraId = track.getSettings().deviceId;
      worker?.terminate();
      const made = new Worker("/dashboard/auto/worker.js", { type: "module" });
      const onMessage = await createRaceReader({ map: onMap, track: onTrack, place: onPlace, results: onResults, raceList: onRaceList, standings: onStandings, beforeRace1 }, () => made.postMessage({ newMap: true }));
      worker = made;
      loadNameReader().catch((error) => console.error(error));  // early, as the first time is a big download
      made.onmessage = ({ data }) => {
        if (worker !== made) return;
        if (data.type === "picture") onPicture(data);
        else if (data.type === "next") sendPicture(made);
        else if (data.type === "ended") setPhase("lost");
        else if (data.type === "photo") {
          report.onPhoto(data.kind, data.picture, data.places);
          saveShots(lastRace);
        }
        else if (data.type === "finished") report.onFinish();
        else onMessage(data)?.catch((error) => console.error(error));
      };
      made.onerror = () => setPhase("lost");
      made.postMessage({ lookForColours: scores.couldHaveColours });
      current ??= savedRace();
      if (current) made.postMessage({ newMap: true, ago: performance.now() - current.started });
      if (hasProcessor) {
        const { readable } = new MediaStreamTrackProcessor({ track });
        made.postMessage({ readable }, [readable]);
      } else {
        track.onended = () => { if (worker === made) setPhase("lost"); };
        hiddenVideo.srcObject = new MediaStream([track]);
        await hiddenVideo.play();
        made.postMessage({ askForPictures: true });
      }
      // The preview gets its own copy, so it can't hold up the reader.
      video.srcObject = new MediaStream([track.clone()]);
      video.play().catch(() => {});
      lastPicture = performance.now();
      phase = "on";
      sessionStorage.setItem(CAMERA_KEY, cameraId);
    } catch (error) {
      console.error(error);
      disconnect();
      const cantOpen = "Couldn't open the camera. Check that OBS's virtual camera is on, and close any other app that's using a camera. If it still won't open, pick OBS Virtual Camera as the camera in your browser's settings.";
      problem = {
        NotAllowedError: "The browser wasn't allowed to use the camera. Allow it from the address bar, then try again.",
        NotFoundError: "No camera found. Press Start Virtual Camera in OBS, then try again.",
        NotReadableError: cantOpen,
        AbortError: cantOpen,  // Firefox's name for it
      }[error.name] || "Couldn't start. Check your connection, then try again.";
    }
    draw();
  }
  // After a refresh, carries on with the camera this tab was reading.
  async function reconnect() {
    const id = sessionStorage.getItem(CAMERA_KEY);
    if (id === null || phase !== "off") return;
    reconnecting = true;
    phase = "starting";  // so it can't be started twice
    const known = await navigator.mediaDevices.enumerateDevices().catch(() => []);
    await connect(known.some((device) => device.deviceId === id) ? id : "");
    reconnecting = false;
    draw("status");
  }
  // Stops the worker and the camera.
  function disconnect() {
    worker?.terminate();
    worker = null;
    for (const source of [stream, video.srcObject]) source?.getTracks().forEach((track) => track.stop());
    stream = video.srcObject = hiddenVideo.srcObject = null;
    current = null;
    phase = "off";
    endTurn?.();
    endTurn = null;
  }
  // The worker looked at a picture. `still` is how long they've all been the same.
  function onPicture({ still, cameraOff }) {
    lastPicture = performance.now();
    if (cameraOff) {
      if (still > CAMERA_OFF_MS) setPhase("camera off");
    } else setPhase(still > STILL_MS ? "still" : "on");
  }
  function setPhase(next) {
    if (phase === next || phase === "off" || phase === "starting") return;
    phase = next;
    if (next === "lost" || next === "camera off") beep();
    draw(pictureCheck ? undefined : "status");  // the picture moves up while the player's asked about it
  }

  // Two short notes, if the player turned the sound on.
  function beep() {
    if (!audio || localStorage.getItem(SOUND_KEY) !== "on") return;
    for (const [at, pitch] of [[0, 660], [0.18, 880]]) {
      const tone = audio.createOscillator(), volume = audio.createGain();
      tone.frequency.value = pitch;
      volume.gain.setValueAtTime(0.15, audio.currentTime + at);
      volume.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + at + 0.16);
      tone.connect(volume).connect(audio.destination);
      tone.start(audio.currentTime + at);
      tone.stop(audio.currentTime + at + 0.17);
    }
  }

  let fixing = false;  // whether "Fix the teams" is open
  // The race being changed: { mogi, number, was, track, place, problem, saving, deleting }. `track` and `place` are what's
  // typed, and `deleting` is whether it's asking to delete the race.
  let editing = null;

  // The page. Its parts are drawn separately, so a race coming in doesn't clear what's being typed.

  const shown = () => (mogi && (mogi.active || mogi.id === playedMogi) ? mogi : null);
  const points = (found) => found.races.reduce((sum, race) => sum + race.points, 0);

  // The top of the page: how to set up, or whether it's reading OBS.
  function statusHtml() {
    if (phase === "starting" && reconnecting) {
      return `<div class="panel strip"><b>Connecting to OBS again...</b><span class="status">If your browser asks to use your camera, press Allow.</span></div>`;
    }
    if (phase === "off" || phase === "starting") {
      const warning = phase === "off" && mogi?.active && problem !== OTHER_TAB
        ? `<div class="panel strip warn" role="alert"><b><span class="bad">●</span> Not reading your game</b><span class="status">You have a mogi running, but its races won't be added until you connect OBS.</span><button data-auto-do="connect">Connect OBS</button></div>`
        : "";
      return `${warning}<div class="panel"><h2>Add your races automatically</h2>
        <p>Play your mogi like normal. This page watches your game through OBS and adds each race for you.</p>
        <ul class="needs" aria-label="What you need"><li>OBS showing your game</li><li>Chrome, Edge or Firefox on this PC</li><li>Game in English</li></ul>
        <div class="setup"><ol><li>In OBS, press the <b>gear</b> next to <b>Start Virtual Camera</b>.</li>
        <li>Set the output type to <b>Source</b> and pick your game capture, so your stream overlays won't get in the way.</li>
        <li>Press <b>Start Virtual Camera</b>.</li>
        <li>Press <b>Connect OBS</b> here. If your browser asks to use your camera, press <b>Allow</b>.</li></ol>
        <div class="obs" aria-hidden="true"><small>In OBS, bottom right</small><i>Start Streaming</i><i>Start Recording</i><span><i class="hot">Start Virtual Camera</i><i class="hot">⚙</i></span><i>Studio Mode</i></div></div>
        ${problem ? `<p class="bad" role="alert">${esc(problem)}</p>` : ""}
        <div class="actions"><button class="save" data-auto-do="connect"${phase === "starting" ? " disabled" : ""}>${phase === "starting" ? "Connecting..." : "Connect OBS"}</button>
        ${guide ? `<span class="status">Stuck? <a href="${esc(guide)}" target="_blank" rel="noopener">See the guide</a></span>` : ""}<button data-auto-do="report">Report a problem</button></div></div>`;
    }
    if (phase === "lost") {
      return `<div class="panel strip warn" role="alert"><b><span class="bad">●</span> OBS stopped sending video</b>
        <span class="status">Races won't be added until it's back. Start the virtual camera again in OBS.</span>
        <button data-auto-do="report">Report a problem</button><button data-auto-do="connect">Reconnect</button></div>`;
    }
    if (phase === "camera off") {
      return `<div class="panel strip warn" role="alert"><b><span class="bad">●</span> Your virtual camera is off</b>
        <span class="status">Press Start Virtual Camera in OBS. Your races won't be added until you do.</span>
        <button data-auto-do="report">Report a problem</button><button data-auto-do="stop">Stop</button></div>`;
    }
    if (checkingPicture()) return pictureCheck === "ask" ? askPictureHtml() : fixPictureHtml();
    const found = shown();
    const facts = !found ? "" : `${found.gamemode}p mogi · ${found.races.length} of 12 races · ${points(found)} pts`;
    let state = `<b><span class="ok">●</span> Reading OBS</b>`, note = facts;
    if (unreachable) [state, note] = [`<b><span class="bad">●</span> Can't reach the bot</b>`, "Your races are kept and will be added once it answers. Keep this tab open."];
    else if (phase === "still") [state, note] = [`<b><span class="unsure">●</span> The picture isn't moving</b>`, "If your game is, start the virtual camera again in OBS."];
    return `<div class="panel strip${unreachable || phase === "still" ? " warn" : ""}">${state}<span class="status">${note}</span><button data-auto-do="report">Report a problem</button><button data-auto-do="stop">Stop</button></div>`;
  }

  // Picking a start gives the whole route.
  function startPicker(finish) {
    const starts = [...STARTS[finish]].sort().map((start) => `<option value="${esc(`${start} → ${finish}`)}">${esc(start)}</option>`).join("");
    return `<select name="track" aria-label="Where the route started" required><option value="">Pick the start</option>${starts}<option value="${esc(finish)}">It wasn't a route</option></select>`;
  }
  // Races that need the player's help.
  function helpHtml() {
    return help.map((race) => {
      const finish = routeEnd(race.track), track = finish ? "" : race.track || "";
      const what = [track, race.place && ordinal(race.place)].filter(Boolean).join(", ");
      const form = race.canAdd
        ? `<form class="fix" data-help="${race.id}">${finish ? startPicker(finish) : `<input name="track" list="courses" value="${esc(track)}" placeholder="Track" aria-label="Track" autocomplete="off" required>`}
           <input name="place" type="number" min="1" max="24" value="${race.place || ""}" placeholder="Place" aria-label="Place" required>
           <button class="save">Add race</button><button type="button" data-auto-do="skip">Skip</button></form>`
        : `<div class="fix" data-help="${race.id}"><button data-auto-do="skip">OK</button></div>`;
      return `<div class="panel warn"><h2>A race needs your help</h2><p>${what ? `<b>${esc(what)}.</b> ` : ""}${esc(race.text)}</p>${form}<p class="bad" hidden></p></div>`;
    }).join("");
  }

  const askPictureHtml = () => `<div class="panel"><h2>Can you see only your game?</h2><div id="auto-check"></div>
    <div class="actions"><button class="save" data-auto-do="picture-right">Yes, that's it</button><button data-auto-do="picture-wrong">No</button></div></div>`;
  const fixPictureHtml = () => `<div class="panel"><h2>Let's fix the picture</h2><ul class="fixes">
    <li><b>It's black or shows the OBS logo:</b> press Start Virtual Camera in OBS.</li>
    <li><b>It's my webcam:</b> ${cameras.length < 2 ? "press Start Virtual Camera in OBS, then try again." : `pick OBS Virtual Camera here: ${cameraPicker()}`}</li>
    <li><b>I can see my overlays:</b> press the gear in OBS, choose Source, then pick your game capture.</li></ul>
    <div class="actions"><button class="save" data-auto-do="connect">Try again</button><button data-auto-do="report">Report a problem</button></div></div>`;
  const cameraPicker = () => `<select id="auto-camera" aria-label="Camera">${cameras.map((camera) => `<option value="${esc(camera.deviceId)}"${camera.deviceId === cameraId ? " selected" : ""}>${esc(camera.label)}</option>`).join("")}</select>`;

  // The race being played, and the mogi's races so far.
  function mainHtml() {
    if (checkingPicture()) return "";
    const found = shown();
    if (!found && reading()) {
      return `<div class="panel"><h2>You're ready</h2><p class="status">Press Start when your mogi begins. Your races show up here as you play.</p>${startHtml()}</div>`;
    }
    if (!found) {
      return `<div class="panel"><h2>Your mogi</h2><p class="status">You don't have a mogi running. Connect OBS, then start one here.</p></div>`;
    }
    const rows = [...found.races].reverse().map((race) => (editing?.mogi === found.id && editing.number === race.number ? editHtml(race, found) : `<tr><td class="num gap">${race.number}</td>
      <td><span class="course">${courseIcon(race.abbr)}<b>${esc(race.name)}</b></span></td>
      <td class="num"><b>${ordinal(race.placement)}</b></td><td class="num gap">+${race.points}</td><td>${shotHtml(race)}</td>
      <td class="num"><button class="small" data-auto-do="edit" data-race="${race.number}" aria-label="Edit race ${race.number}">Edit</button></td></tr>`)).join("");
    const list = `<div class="panel">${rows ? `<table><tbody>${rows}</tbody></table>` : `<p class="status">No races yet.</p>`}</div>`;
    const all = shots.size ? `<button data-auto-do="shots">Download screenshots</button>` : "";
    if (!found.active) return `<div class="panel"><h2>Mogi finished: ${points(found)} pts${all}</h2><p class="status">${reading() ? "Playing another? Start it here." : "Connect OBS to start another."}</p>${reading() ? startHtml() : ""}</div>${list}`;
    if (!reading() && phase !== "lost") return list;
    let now = `<small>Race ${found.races.length + 1}</small><h2>Waiting for the track</h2>`;
    if (current) {
      const abbr = Object.keys(courses).find((key) => courses[key] === current.track);
      now = `<small>Race ${found.races.length + 1}, racing now</small>${abbr ? courseIcon(abbr) : ""}<h2>${esc(routeEnd(current.track) ? `Route to ${routeEnd(current.track)}` : current.track || "Reading the track...")}</h2><p class="status">Your place gets added when the results show.</p>`;
    }
    if (!found.races.length) {
      now += `<button class="small" data-auto-do="cancel-mogi"${starting ? " disabled" : ""}>Cancel mogi</button>${startProblem ? `<p class="bad" role="alert">${esc(startProblem)}</p>` : ""}`;
    }
    return `<div class="racing"><div class="panel now">${now}</div>${list}</div>`;
  }

  // The buttons that start a mogi, and where its races will be posted.
  function startHtml() {
    const off = starting ? " disabled" : "";
    const where = postsIn
      ? `Races get posted in <b>${esc(postsIn)}</b>, like last time. To post them somewhere else, type <b>/mogi_start</b> there.`
      : `Races get saved, but not posted in Discord. To post them in a channel, type <b>/mogi_start</b> there.`;
    return `<div class="start"><button class="save" data-auto-do="start-mogi" data-gamemode="12"${off}>Start 12p</button>
      <button class="save" data-auto-do="start-mogi" data-gamemode="24"${off}>Start 24p</button></div>
      ${startProblem ? `<p class="bad" role="alert">${esc(startProblem)}</p>` : ""}<p class="status where">${where}</p>`;
  }
  // Starts or cancels a mogi, with `ask` sending it to the bot.
  async function changeMogi(ask, trouble) {
    if (starting) return;
    starting = true;
    startProblem = "";
    draw("main");
    try {
      await ask();
    } catch (error) {
      // Not found: it already has a race or isn't running, which shows once the mogi is loaded again.
      if (error.message !== "HTTP 404") startProblem = trouble;
    }
    await refresh().catch((error) => console.warn("Couldn't get the mogi:", error));
    starting = false;
    draw("main");
  }
  const startMogi = (gamemode) => changeMogi(
    () => api("auto/mogi", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ gamemode }) }),
    "Couldn't start it. Please try again.",
  );
  const cancelMogi = () => changeMogi(() => api("auto/mogi/" + mogi.id, { method: "DELETE" }), "Couldn't cancel it. Please try again.");

  function shotHtml(race) {
    const shot = shots.get(race.id);
    return shot ? `<button class="shot" data-auto-do="shot" data-race="${race.id}" aria-label="Screenshot of race ${race.number}"><img src="${shot.url}" alt=""></button>` : "";
  }

  // The row of a race that's being changed or deleted.
  function editHtml(race, found) {
    const off = editing.saving ? " disabled" : "", trouble = editing.problem ? `<span class="bad" role="alert">${esc(editing.problem)}</span>` : "";
    if (editing.deleting) {
      return `<tr><td class="num gap">${race.number}</td><td colspan="5"><div class="fix">${courseIcon(race.abbr)}<b>Delete race ${race.number}?</b>
        <button class="danger" data-auto-do="delete-race"${off}>Delete</button><button data-auto-do="keep-race"${off}>Keep</button>${trouble}</div></td></tr>`;
    }
    return `<tr><td class="num gap">${race.number}</td><td colspan="5"><form class="fix" data-edit>${courseIcon(race.abbr)}
      <input name="track" list="courses" value="${esc(editing.track)}" aria-label="Track" autocomplete="off" required${off}>
      <input name="place" type="number" min="1" max="${found.gamemode}" value="${esc(String(editing.place))}" aria-label="Place" required${off}>
      <button class="save"${off}>Save</button><button type="button" data-auto-do="cancel-edit"${off}>Cancel</button>
      ${found.active ? `<button type="button" class="delete" data-auto-do="ask-delete"${off}>Delete</button>` : ""}${trouble}</form></td></tr>`;
  }
  // The Edit button.
  function startEdit(number) {
    const race = shown()?.races.find((other) => other.number === number);
    if (!race) return;
    editing = { mogi: mogi.id, number, was: race, track: race.name, place: race.placement, problem: "", saving: false };
    draw("main");
    document.querySelector("form[data-edit] [name=place]")?.select();
  }
  // The Save button.
  async function saveEdit() {
    const change = editing, name = fullName(change.track), abbr = Object.keys(courses).find((key) => courses[key] === name);
    change.problem = abbr ? "" : "Pick a track or route from the list.";
    change.saving = Boolean(abbr);
    draw("main");
    if (!abbr) return;
    const race = { number: change.number, placement: Number(change.place), ...(abbr === change.was.abbr ? {} : { abbr }) };
    try {
      await api("mogi/" + change.mogi, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ races: [race] }) });
    } catch (error) {
      change.saving = false;
      change.problem = error.message === "HTTP 404" ? "This race isn't there any more." : "Couldn't save. Please try again.";
      return draw("main");
    }
    if (editing === change) editing = null;
    draw("main");
    onSaved();
    await refresh().catch((error) => console.error(error));
  }

  function askDelete(deleting) {
    editing.deleting = deleting;
    editing.problem = "";
    draw("main");
    document.querySelector(deleting ? '[data-auto-do="keep-race"]' : "form[data-edit] [name=place]")?.focus();
  }
  // The Delete button, once they've confirmed it.
  async function deleteRace() {
    const change = editing;
    change.saving = true;
    draw("main");
    try {
      await api("auto/race/" + change.was.id, { method: "DELETE" });
    } catch (error) {
      if (error.message !== "HTTP 404") {
        change.saving = false;
        change.problem = "Couldn't delete it. Please try again.";
        return draw("main");
      }
    }
    if (editing === change) editing = null;
    draw("main");
    onSaved();
    await refresh().catch((error) => console.error(error));
  }

  // In 24p, if the latest race's results weren't clear, it's missing until everyone's totals show on the next map.
  function raceNote() {
    const counted = scores.raceCount, waiting = mogi.races.length === counted + 1 && (mogi.active || counted === 11);
    if (counted >= 12) return "After race 12.";
    if (scores !== roomScores || !waiting) return `After race ${scores === roomScores ? counted : Math.max(counted, mogi.races.length)}.`;
    return `After race ${counted}. Race ${counted + 1} gets added when ${counted === 11 ? "the final results show" : "the next track shows"}.`;
  }

  // The page shows each player's points if it's a free for all, or looks like one.
  const showsPlayers = () => scores.teamSize === FREE_FOR_ALL || (scores.teamSize === null && !scores.settled && !looksLikeTeams(scores));
  const gapText = (gap) => (gap > 0 ? "+" + gap : gap < 0 ? "−" + -gap : "Tied");
  // Everyone's points, for a free for all.
  function playersHtml() {
    const players = scores.playerScores(), own = players.find((player) => player.own), missing = missingRaces();
    const rows = players.map(({ index, points, own: isOwn }) => `<tr class="${isOwn ? "you" : ""}"><td class="num gap">${ordinal(1 + players.filter((other) => other.points > points).length)}</td>
      <td><img class="player" src="${nameUrl(scores.players[index].picture)}" alt="Player's name"></td><td class="num"><b>${points}</b></td><td class="gap">${isOwn ? "You" : own ? gapText(points - own.points) : ""}</td></tr>`).join("");
    return `<table><tbody>${rows}</tbody></table>${missing ? `<p class="bad">This page didn't see ${missing} of this mogi's races, so these points are short.${missingHint()}</p>` : ""}<p class="status">${raceNote()}</p>${doubtsHtml()}`;
  }
  const guessHtml = () => (scores.guessed ? `<p class="status">Some points are a guess, because this page missed a race.</p>` : "");
  // For 12p, when two players were replaced at once.
  const swapsHtml = () => scores.openSwaps().map((swap, number) => `<p class="status"><img class="player" src="${nameUrl(swap.name)}" alt="A new player"> joined in race ${swap.from + 1}. Who did they replace? ${swap.choices.map((seat) => (
    `<button class="small" data-auto-do="swap" data-swap="${number}" data-seat="${seat}" aria-pressed="${seat === swap.seat}"><img class="player" src="${nameUrl(scores.players[seat].picture)}" alt="This player">${seat === swap.seat ? " ✓" : ""}</button>`
  )).join(" ")}</p>`).join("");
  // For 24p, where some points can't be read.
  function doubtsHtml() {
    if (scores !== roomScores) return guessHtml() + swapsHtml();
    return guessHtml() + scores.openDoubts().map((doubt, number) => `<p class="status">Some points are missing from race ${doubt.race}, so check who got what: ${doubt.seats.map((seat, at) => (
      `<label><img class="player" src="${nameUrl(scores.players[seat].picture)}" alt=""> <select data-doubt="${number}" data-at="${at}" aria-label="Points">${[...new Set(doubt.values)].map((value) => `<option value="${value}"${value === doubt.values[at] ? " selected" : ""}>+${value}</option>`).join("")}</select></label>`
    )).join(" ")}</p>`).join("");
  }

  // The scores: teams or players, whatever needs checking, and "Fix the teams".
  function teamsHtml() {
    if (checkingPicture()) return "";
    if ((!reading() && !teamsShown()) || (shown() && ![12, ROOM].includes(shown().gamemode))) return "";
    const picker = `<label class="format">Format <select id="auto-format">${FORMATS.map(([size, name]) => `<option value="${size}"${size === String(scores.teamSize ?? "") ? " selected" : ""}>${name}</option>`).join("")}</select></label>`;
    let body = "";
    if (!teamsShown()) body = `<p class="status">Scores show here after the first race.</p>`;
    else if (!scores.raceCount) body = "";
    else if (showsPlayers()) body = `${scores.teamSize === null ? `<p class="status">No teams found. If this is a team mogi, pick the format.</p>` : ""}${playersHtml()}`;
    else if (!scores.settled) body = `<p class="status">The teams aren't clear yet. The next race may settle it, or you can put players in teams below.</p>`;
    else {
      const teams = scores.teams();
      if (teams) {
        const own = teams.find((team) => team.own);
        body = `<table><tbody>${teams.map((team) => {
          const place = 1 + teams.filter((other) => other.points > team.points).length, gap = team.points - own.points;
          return `<tr class="${team.own ? "own" : ""}"><td class="num gap">${ordinal(place)}</td><td><input data-team="${esc(team.tag)}" value="${esc(team.tag)}" maxlength="${MAX_TAG}" aria-label="Team tag" autocomplete="off"></td><td class="num"><b>${team.points}</b></td><td class="gap">${team.own ? "You" : gapText(gap)}</td></tr>`;
        }).join("")}</tbody></table>`;
        const missing = missingRaces();
        if (missing) body += `<p class="bad">This page didn't see ${missing} of this mogi's races, so these points are short and your overlay hides them.${missingHint()}</p>`;
        body += (scores === roomScores ? `<p class="status">${raceNote()}</p>` : "") + doubtsHtml();
      } else body = `<p class="bad">Someone isn't in a team yet, so the scores are hidden. Pick their team below.</p>`;
    }
    if (covered) body += `<p class="bad">Something is covering the list of players on the loading screen, so the scores can't update. In OBS, check that the virtual camera only shows your game.</p>`;
    if (teamsShown() && scores.raceCount && scores.teamSize !== FREE_FOR_ALL) {
      const known = scores.settled ? [...new Set(scores.players.map((player) => player.tag).filter((tag) => tag !== null))] : null;
      const rows = [...scores.places].map(([place, index]) => {
        const player = scores.players[index], tag = player.tag ?? "";
        const field = known
          ? `<select data-player="${index}" aria-label="Team">${[...new Set([tag, ...known])].map((name) => `<option value="${esc(name)}"${name === tag ? " selected" : ""}>${esc(name || "?")}</option>`).join("")}</select>`
          : `<input data-player="${index}" value="${esc(tag)}" maxlength="${MAX_TAG}" placeholder="Tag" aria-label="Team" autocomplete="off">`;
        return `<tr><td class="num gap">${ordinal(place)}</td><td><img class="player" src="${nameUrl(player.picture)}" alt=""></td><td>${field}</td></tr>`;
      }).join("");
      body += `<details${fixing ? " open" : ""} id="auto-fix"><summary class="status">Fix the teams</summary><p class="status">Who's in each team, ${scores === roomScores ? "by points" : "from the latest race"}. You can also change a team's tag above.</p><table><tbody>${rows}</tbody></table></details>`;
    }
    return `<div class="panel teamscores"><h2>${teamsShown() && scores.raceCount && !showsPlayers() ? "Team scores" : teamsShown() && scores.raceCount ? "Player scores" : "Scores"} ${picker}</h2>${body}</div>`;
  }

  // The bottom of the page: the sound, and the camera's picture.
  function footHtml() {
    if ((!reading() && phase !== "lost") || checkingPicture()) return "";
    const picker = cameras.length < 2 ? "" : cameraPicker();
    return `<p class="status">You can switch to another tab, but keep this one open.</p>
      <label class="status"><input type="checkbox" id="auto-sound"${localStorage.getItem(SOUND_KEY) === "on" ? " checked" : ""}> Play a sound when a race needs me</label>
      <details id="auto-picture"${localStorage.getItem(CLOSED_KEY) ? "" : " open"}><summary class="status">Check the picture</summary><div id="auto-video"></div>${picker}</details>`;
  }

  const parts = { status: statusHtml, report: report.html, help: helpHtml, main: mainHtml, teams: teamsHtml, table: table.html, foot: footHtml };
  // Draws the whole page again, or `only` one of its parts.
  function draw(only) {
    if (!isOpen()) return;
    for (const [name, html] of Object.entries(parts)) {
      const element = document.getElementById("auto-" + name);
      // A race can come in while another is being changed, so the player carries on typing where they were.
      const typing = name === "main" && document.activeElement?.closest("form[data-edit]") ? document.activeElement.name : "";
      const wanted = !only || only === name || (only === "teams" && name === "table");
      if (element && wanted && !(name === "table" && table.isTyping())) {
        element.innerHTML = html();
        if (typing) element.querySelector(`form[data-edit] [name=${typing}]`)?.focus();
      }
    }
    (document.getElementById("auto-check") ?? document.getElementById("auto-video"))?.append(video);
    if (video.srcObject && video.paused) video.play().catch(() => {});  // moving it in the page pauses it
  }

  // Anything typed as a track: its abbreviation or its name.
  function fullName(text) {
    const wanted = text.trim().toLowerCase().replace(/\s*(->|>|→)\s*/, "→");
    const found = Object.entries(courses).find(([abbr, name]) => abbr.toLowerCase() === wanted || name.toLowerCase().replace(" → ", "→") === wanted);
    return found?.[1];
  }

  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-auto-do]");
    if (!button) return;
    const action = button.dataset.autoDo;
    if (action === "connect") connect(cameraId);
    else if (action === "stop") { sessionStorage.removeItem(CAMERA_KEY); setCurrent(null); disconnect(); draw(); }
    else if (action === "picture-right") { pictureCheck = ""; localStorage.setItem(CHECKED_KEY, "yes"); draw(); }
    else if (action === "picture-wrong") { pictureCheck = "fix"; draw(); }
    else if (action === "report") report.open();
    else if (action === "report-close") report.close();
    else if (action === "shot") viewShots(shown(), picturesOf(), Number(button.dataset.race));
    else if (action === "shots") downloadAll(shown(), picturesOf(), ordinal).catch((error) => console.error(error));
    else if (action === "copy-table") table.copy();
    else if (action === "edit") startEdit(Number(button.dataset.race));
    else if (action === "swap") { scores.answerSwap(scores.openSwaps()[button.dataset.swap], Number(button.dataset.seat)); changeTeams(); }
    else if (action === "cancel-edit") { editing = null; draw("main"); }
    else if (action === "ask-delete" || action === "keep-race") askDelete(action === "ask-delete");
    else if (action === "delete-race") deleteRace();
    else if (action === "start-mogi") startMogi(Number(button.dataset.gamemode));
    else if (action === "cancel-mogi") cancelMogi();
    else if (action === "skip") { help = help.filter((race) => race.id !== button.closest("[data-help]").dataset.help); draw("help"); }
  });
  document.addEventListener("pointerdown", () => { if (audio?.state === "suspended") audio.resume(); });
  document.addEventListener("input", (event) => {
    const form = event.target.closest("form[data-edit]");
    if (!editing || !form) return;
    editing[event.target.name] = event.target.value;
    editing.problem = "";
    form.querySelector(".bad")?.remove();
  });
  document.addEventListener("submit", (event) => {
    if (event.target.closest("form[data-edit]")) {
      event.preventDefault();
      return saveEdit();
    }
    const form = event.target.closest("form[data-help]");
    if (!form) return;
    event.preventDefault();
    const race = help.find((item) => item.id === form.dataset.help), track = fullName(form.elements.track.value);
    const most = mogi?.active ? mogi.gamemode : 24, place = Number(form.elements.place.value);
    const wrong = !track ? "Pick a track or route from the list." : place > most ? `Your place has to be 1 to ${most}.` : "";
    const note = form.nextElementSibling;
    note.textContent = wrong;
    note.hidden = !wrong;
    if (wrong) return;
    help = help.filter((item) => item !== race);
    draw("help");
    send({ ...race, track, place });
  });
  document.addEventListener("change", (event) => {
    const { team, player, doubt, at } = event.target.dataset;
    if (event.target.id === "auto-format") {
      scores.setFormat(event.target.value ? Number(event.target.value) : null);
      worker?.postMessage({ lookForColours: scores.couldHaveColours });
      changeTeams();
    } else if (team !== undefined) {
      const tag = event.target.value.trim(), taken = scores.players.some((other) => other.tag === tag);
      if (tag && !taken) scores.renameTeam(team, tag);
      changeTeams();
    } else if (doubt !== undefined) {
      scores.answerDoubt(scores.openDoubts()[doubt], Number(at), Number(event.target.value));
      changeTeams();
    } else if (player !== undefined) {
      scores.movePlayer(Number(player), (scores.settled ? event.target.value : event.target.value.trim().toUpperCase()) || null);
      changeTeams();
    }
    if (event.target.id === "auto-camera") connect(event.target.value);
    if (event.target.id === "auto-sound") {
      localStorage.setItem(SOUND_KEY, event.target.checked ? "on" : "off");
      beep();
    }
  });
  document.addEventListener("toggle", (event) => {
    if (event.target.id === "auto-fix") fixing = event.target.open;
    else if (event.target.id === "auto-picture") {
      if (event.target.open) localStorage.removeItem(CLOSED_KEY);
      else localStorage.setItem(CLOSED_KEY, "yes");
    }
  }, true);
  addEventListener("beforeunload", (event) => {
    if (reading() || unreachable) event.preventDefault();
  });
  setInterval(() => {
    if (reading() && performance.now() - lastPicture > NO_PICTURE_MS) setPhase("lost");
  }, 1000);

  return {
    // The page's HTML, for the dashboard to show. `drawn` has to be called once it has.
    async html() {
      ({ courses } = await options());
      await refresh();
      return `<div class="automode">${Object.entries(parts).map(([name, html]) => `<div id="auto-${name}">${html()}</div>`).join("")}</div>`;
    },
    drawn: () => draw("foot"),
    // For the dashboard to call once after it loads.
    reconnect,
    // For the dashboard to call every few seconds, for races typed in Discord.
    check: () => (isOpen() && !unreachable ? refresh() : null),
  };
}

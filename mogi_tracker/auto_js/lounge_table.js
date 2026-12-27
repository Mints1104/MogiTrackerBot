// "Lounge table" on the Auto mode page: everyone's points as the message that submits a mogi in Lounge. The game's names are
// often not the Lounge ones, above all with team tags, so the player checks them. The names never leave the PC.
import { nameUrl, likeness } from "./track_reader.js";
import { FREE_FOR_ALL, mostCommon, sum } from "./team_scores.js";

const TIER_KEY = "auto-tier";
const FULL_ROOM = { 12: 984, 24: 1728 };
const CLOSE_ENOUGH = 0.75, CLEAR_LEAD = 0.05, SHORTEST_PART = 3;

// The Lounge bot's player list: a line that ends in "Tier B", then a team on each line, "1. Name, Name (12345 MMR)".
// Gives { tier, teams, names }. Lists without the tier, numbers or MMR work too, and anything above the tier's line is skipped.
export function readList(text) {
  const lines = text.split("\n").map((line) => line.replace(/[`*]/g, "").trim()).filter(Boolean);
  const tiers = lines.map((line) => /\bTier\s+(\w{1,6})$/i.exec(line)?.[1].toUpperCase() ?? "");
  const heading = tiers.findIndex(Boolean), tier = tiers[heading] ?? "";
  const teams = lines.slice(heading + 1).map((line) => (
    line.replace(/^(\d{1,2}[.)]|[-•])\s+/, "").replace(/\s*\([^()]*\)$/, "").split(",").map((name) => name.trim()).filter((name) => name && name.length <= 40)
  )).filter((team) => team.length);
  return { tier, teams, names: [...new Set(teams.flat())] };
}

const plain = (name) => name.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
// How alike a name read from the game and a Lounge name are, from 0 to 1.
function closeness(read, name) {
  const [a, b] = [plain(read), plain(name)];
  if (!a || !b) return 0;
  if (a === b) return 1;
  // The game cuts long names short.
  const [short, long] = a.length < b.length ? [a, b] : [b, a];
  if ([...short].length >= SHORTEST_PART && long.startsWith(short)) return 0.95;
  return likeness(a, b);
}

// Who each player is in the list, as a Map from `index`, leaving out anyone unclear. `players` are { index, read, tag }.
export function matchNames(players, list) {
  const pairs = players.flatMap(({ index, read, tag }) => {
    const reads = tag && plain(read).startsWith(plain(tag)) ? [read, plain(read).slice(plain(tag).length)] : [read];
    return list.map((name) => ({ index, name, score: Math.max(...reads.map((part) => closeness(part, name))) }));
  });
  const found = new Map(), used = new Set();
  const free = () => pairs.filter((pair) => pair.score >= CLOSE_ENOUGH && !found.has(pair.index) && !used.has(pair.name)).sort((a, b) => b.score - a.score);
  const unclear = new Set();
  for (let left = free(); left.length; left = free().filter((pair) => !unclear.has(pair))) {
    const best = left[0];
    // Someone else could just as well have this name, or this player another one.
    const rivals = left.filter((pair) => pair !== best && (pair.index === best.index || pair.name === best.name) && best.score - pair.score < CLEAR_LEAD);
    if (rivals.length) for (const pair of [best, ...rivals]) unclear.add(pair);
    else {
      found.set(best.index, best.name);
      used.add(best.name);
    }
  }
  return found;
}

// Like `matchNames`, but knowing who plays together: once a player is found, whoever is left in their team is too.
// In a free for all, that's when everyone but one player is found, and the list has as many names as there are players.
export function matchTeams(players, { teams, names }) {
  const found = matchNames(players, names), tags = [...new Set(players.map((player) => player.tag))];
  if (tags.length === 1 && tags[0] === null && names.length === players.length && found.size === players.length - 1) {
    const taken = new Set(found.values());
    found.set(players.find(({ index }) => !found.has(index)).index, names.find((name) => !taken.has(name)));
    return found;
  }
  const membersOf = (tag) => players.filter((player) => player.tag === tag);
  if (tags.length !== teams.length || tags.some((tag) => tag === null)) return found;
  const teamOf = (name) => teams.findIndex((team) => team.includes(name));
  const claims = new Map(tags.map((tag) => [tag, new Set(membersOf(tag).filter(({ index }) => found.has(index)).map(({ index }) => teamOf(found.get(index))))]));
  for (const tag of tags) {
    const members = membersOf(tag), [number] = claims.get(tag);
    if (number === undefined) continue;
    if (claims.get(tag).size > 1 || tags.some((other) => other !== tag && claims.get(other).has(number))) {
      // The list says they aren't together, so someone is wrong.
      for (const { index } of members) found.delete(index);
      continue;
    }
    const left = () => [members.filter(({ index }) => !found.has(index)), teams[number].filter((name) => !members.some(({ index }) => found.get(index) === name))];
    for (const [index, name] of matchNames(...left())) found.set(index, name);
    const [[player, ...others], [name, ...more]] = left();
    if (player && name && !others.length && !more.length) found.set(player.index, name);
  }
  return found;
}

// `rows` are { name, points, tag }, with each team's players together. Teams have an empty line between them.
export const tableText = (teamSize, tier, rows) => `!submit ${teamSize} ${tier}\n` + rows.map(({ name, points, tag }, i) => (
  `${i && tag !== rows[i - 1].tag ? "\n" : ""}${name} ${points}`
)).join("\n");

// `finished` gives { mogi, scores, room, isFreeForAll } once all 12 races of a mogi have been seen, or null.
export function createLoungeTable({ esc, finished, draw }) {
  let mogiId = null, list = "", typed = new Map(), copied = false, failed = false, listOpen = false;
  let tier = localStorage.getItem(TIER_KEY) ?? "";

  // Everyone in the order they go in the table: { index, points, own, tag, name }. Null while someone has no team.
  function readTable() {
    const found = finished();
    if (!found) return null;
    if (found.mogi !== mogiId) [mogiId, list, typed, copied, failed, listOpen] = [found.mogi, "", new Map(), false, false, false];
    const { scores, room, isFreeForAll } = found, ranked = scores.playerScores();
    const players = ranked.map((row) => {
      const player = scores.players[row.index];
      return { ...row, tag: isFreeForAll ? null : player.tag, read: mostCommon(player.readings)?.[0] ?? "" };
    });
    if (!isFreeForAll && (!scores.settled || players.some((player) => player.tag === null))) return { problem: "Put everyone in a team above, and the table shows here." };
    const total = (tag) => sum(players.filter((player) => player.tag === tag).map((player) => player.points));
    const tags = [...new Set(players.map((player) => player.tag))].sort((a, b) => total(b) - total(a));
    const read = readList(list), matched = matchTeams(players, read);
    const rows = tags.flatMap((tag) => players.filter((player) => player.tag === tag)).map((player) => (
      {
        ...player, name: typed.get(player.index) ?? matched.get(player.index) ?? (isFreeForAll ? player.read : ""),
        // Still the game's name, though there's a list and it isn't in it.
        unlisted: isFreeForAll && read.names.length > 0 && !typed.has(player.index) && !matched.has(player.index),
      }
    ));
    return { rows, teamSize: isFreeForAll ? FREE_FOR_ALL : Math.round(room / tags.length), sum: sum(rows.map((row) => row.points)), full: FULL_ROOM[room] };
  }

  const needsCheck = (row) => !row.name.trim() || row.unlisted;
  // The Copy button, and what's left to do before it can be used.
  function endHtml(table) {
    const names = table.rows.map((row) => row.name.trim()), empty = names.filter((name) => !name).length;
    const twice = names.find((name, i) => name && names.indexOf(name) !== i);
    const todo = empty ? `${empty} ${empty === 1 ? "name" : "names"} left` : twice ? `${twice} is in here twice` : !tier.trim() ? "Add the tier" : "";
    const unlisted = table.rows.filter((row) => row.unlisted && row.name.trim()).length;
    const check = unlisted ? ` <span class="bad">${unlisted} ${unlisted === 1 ? "name isn't" : "names aren't"} in your list.</span>` : "";
    const adds = table.sum === table.full ? `<span class="ok">Adds up to ${table.sum} ✓</span>` : `<span class="bad">Adds up to ${table.sum}. A full room is ${table.full}.</span>`;
    return `<button class="save" data-auto-do="copy-table"${todo ? " disabled" : ""}>${copied ? "Copied ✓" : "Copy table"}</button>
      <span class="status" role="status">${failed ? `<span class="bad">Couldn't copy it. Please try again.</span>` : (todo ? esc(todo) : adds) + check}</span>`;
  }
  function html() {
    const table = readTable();
    if (!table) return "";
    if (table.problem) return `<div class="panel"><h2>Lounge table</h2><p class="status">${table.problem}</p></div>`;
    const isTeams = table.teamSize !== FREE_FOR_ALL, options = readList(list).names;
    const rows = table.rows.map((row, i) => `${isTeams && row.tag !== table.rows[i - 1]?.tag ? `<tr class="team"><td colspan="3">Team ${esc(row.tag)}</td></tr>` : ""}<tr class="${row.own ? "you" : ""}">
      <td><img class="player" src="${nameUrl(finished().scores.players[row.index].picture)}" alt="Name in the game"></td>
      <td><input data-lounge-name="${row.index}" class="${needsCheck(row) ? "todo" : ""}" list="lounge-names" value="${esc(row.name)}" maxlength="40" placeholder="Lounge name" aria-label="Lounge name" autocomplete="off"></td><td class="num"><b>${row.points}</b></td></tr>`).join("");
    return `<div class="panel teamscores lounge"><h2>Lounge table <label class="format">Tier <input id="auto-tier" value="${esc(tier)}" maxlength="6" autocomplete="off"></label></h2>
      <details id="auto-lounge-list"${isTeams || listOpen ? " open" : ""}><summary class="status">Paste the Lounge player list to fill in the names</summary><textarea id="auto-lounge-names" rows="3" aria-label="Lounge player list">${esc(list)}</textarea></details>
      <p class="status">Check that the names match Lounge.</p>
      <datalist id="lounge-names">${options.map((name) => `<option value="${esc(name)}"></option>`).join("")}</datalist>
      <table><tbody>${rows}</tbody></table><div class="actions" id="auto-table-end">${endHtml(table)}</div></div>`;
  }
  // Only what changed, so nobody loses their place while typing, or a click on Copy table.
  function update() {
    const table = readTable(), end = document.getElementById("auto-table-end");
    if (!table?.rows || !end) return;
    for (const row of table.rows) {
      const input = document.querySelector(`[data-lounge-name="${row.index}"]`);
      if (!input) continue;
      if (input !== document.activeElement) input.value = row.name;
      input.classList.toggle("todo", needsCheck(row));
    }
    document.getElementById("lounge-names").innerHTML = readList(list).names.map((name) => `<option value="${esc(name)}"></option>`).join("");
    end.innerHTML = endHtml(table);
  }
  // The Copy table button.
  async function copy() {
    const { teamSize, rows } = readTable();
    try {
      await navigator.clipboard.writeText(tableText(teamSize, tier.trim().toUpperCase(), rows.map((row) => ({ ...row, name: row.name.trim() }))));
      [copied, failed] = [true, false];
    } catch (error) {
      console.error(error);
      [copied, failed] = [false, true];
    }
    update();
  }

  document.addEventListener("input", ({ target }) => {
    if (target.dataset.loungeName !== undefined) {
      // Emptying it brings back the name it was filled in with, once the player moves on.
      if (target.value.trim()) typed.set(Number(target.dataset.loungeName), target.value);
      else typed.delete(Number(target.dataset.loungeName));
    } else if (target.id === "auto-lounge-names") {
      list = target.value;
      const found = readList(list).tier;
      if (found) document.getElementById("auto-tier").value = tier = found;
    }
    else if (target.id === "auto-tier") {
      tier = target.value;
      localStorage.setItem(TIER_KEY, tier.trim().toUpperCase());
    } else return;
    copied = failed = false;
    update();
  });
  document.addEventListener("toggle", ({ target }) => { if (target.id === "auto-lounge-list") listOpen = target.open; }, true);

  // Whether the player is typing in the table that's on the page. Not once the next mogi starts, so the old table goes.
  const isTyping = () => mogiId !== null && finished()?.mogi === mogiId && Boolean(document.activeElement?.closest("#auto-table input, #auto-table textarea"));

  return { html, copy, isTyping };
}

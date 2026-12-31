"""Runs the overlay page's own script with Node.js, with a made-up page, clock and bot."""
from __future__ import annotations

import json
import re
from typing import Any

import pytest

from mogi_tracker.overlay import OVERLAY_PAGE, OVERLAY_VERSION
from tests.auto_mode_helpers import NODE, run_node

pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node.js")

# Each of `answers` is what the bot does with one request: "offline", "refused", "stuck" (never answers), "half" (starts
# answering, then stops), or an answer.
RUN = r"""
import { readFileSync } from "node:fs";
import vm from "node:vm";
const { script, answers } = JSON.parse(readFileSync(0));

class Element {
  constructor() {
    const names = new Set();
    Object.assign(this, { children: [], dataset: {}, textContent: "", hidden: false, style: { setProperty() {}, removeProperty() {} } });
    this.classList = {
      add: (name) => names.add(name), remove: (name) => names.delete(name), contains: (name) => names.has(name),
      toggle: (name, on = !names.has(name)) => (on ? names.add(name) : names.delete(name), on),
    };
  }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
}
const ids = {}, asked = [];
let timers = [], clock = 0, reloads = 0, lastTimer = 0;
const stuck = (signal) => new Promise((_, fail) => signal?.addEventListener("abort", () => fail(new Error("aborted"))));

async function fetch(url, { signal } = {}) {
  asked.push({ url, at: clock, shown: ids.total?.textContent ?? "" });
  const answer = answers.shift();
  if (answer === "offline") throw new Error("offline");
  if (answer === "stuck") return stuck(signal);
  const read = async () => (answer === "half" ? stuck(signal) : answer);
  return { ok: answer !== "refused", json: read, text: read };
}
vm.runInNewContext(script, {
  fetch, AbortController, URLSearchParams, performance: { now: () => clock }, innerHeight: 100,
  document: {
    body: new Element(), documentElement: new Element(), createElement: () => new Element(), querySelector: () => null,
    getElementById: (id) => (ids[id] ??= new Element()),
  },
  location: { search: "", pathname: "/overlay/t", origin: "http://bot", href: "http://bot/overlay/t", reload: () => reloads++ },
  addEventListener() {}, setInterval() {},
  setTimeout: (run, wait) => (timers.push({ id: ++lastTimer, run, at: clock + wait }), lastTimer),
  clearTimeout: (id) => { timers = timers.filter((timer) => timer.id !== id); },
});
while (answers.length) {
  await new Promise((done) => setImmediate(done));
  timers.sort((a, b) => a.at - b.at);
  const next = timers.shift();
  if (!next) break;  // nothing will ever happen again
  clock = next.at;
  next.run();
}
await new Promise((done) => setImmediate(done));
console.log(JSON.stringify({ asked, reloads, shown: ids.total.textContent, count: ids.count.textContent }));
"""


def play(*answers: Any) -> dict[str, Any]:
    script = re.search(r"<script>\n(.*)</script>", OVERLAY_PAGE, re.S)[1]
    return run_node(RUN, json.dumps({"script": script, "answers": answers}).encode())


def state(points: int, races: int, version: str = OVERLAY_VERSION) -> dict[str, Any]:
    race = {"name": "Crown City", "tracks": ["CC"], "route": False, "placement": 1, "points": 15}
    mogi = {"id": 1, "gamemode": 12, "active": True, "total_points": points, "max_races": 12, "teams": None}
    return {"version": version, "mogi": {**mogi, "races": [race] * races}}


def test_it_asks_every_2_seconds_and_shows_the_mogi() -> None:
    out = play(state(15, 1), state(30, 2))
    assert [(ask["url"], ask["at"]) for ask in out["asked"]] == [("/overlay/t/state.json", 0), ("/overlay/t/state.json", 2000)]
    assert (out["shown"], out["count"]) == (30, "2 / 12")


@pytest.mark.parametrize(("problem", "next_try"), [("offline", 4000), ("refused", 4000), ("stuck", 14000), ("half", 14000)])
def test_it_keeps_going_when_the_bot_does_not_answer(problem: str, next_try: int) -> None:
    out = play(state(15, 1), problem, state(30, 2))
    # It keeps showing the last points until then.
    assert (out["asked"][-1]["at"], out["asked"][-1]["shown"]) == (next_try, 15)
    assert (out["shown"], out["count"]) == (30, "2 / 12")


def test_it_reloads_only_once_the_new_page_loads() -> None:
    new = state(15, 1, version="new")
    assert play(new, 'VERSION = "new"')["reloads"] == 1
    for problem in ("offline", "stuck", "half", "an old page"):
        out = play(new, problem, state(30, 2, version="new"))
        assert (out["reloads"], out["shown"]) == (0, 30), problem

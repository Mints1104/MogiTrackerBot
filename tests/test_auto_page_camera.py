"""Finding OBS's camera for the Auto mode page (auto_js/camera.js)."""
from __future__ import annotations

import json
from typing import Any

import pytest

from auto_mode_helpers import NODE, run_node

pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node.js")
SCRIPT = """
import { readFileSync } from "node:fs";
const { openCamera } = await import(process.argv[1] + "camera.js");
const { cameras, broken, allowed, answer, id } = JSON.parse(readFileSync(0));
let named = allowed;
const tried = [], stopped = [];
const fail = (name) => { throw Object.assign(new Error(name), { name }); };
Object.defineProperty(globalThis, "navigator", { value: { mediaDevices: {
  enumerateDevices: async () => cameras.map((label) => ({ kind: "videoinput", label: named ? label : "", deviceId: named ? label : "" })),
  getUserMedia: async ({ video }) => {
    const label = video.deviceId?.exact ?? cameras[0];
    tried.push(label);
    if (!answer) fail("NotAllowedError");
    named = true;
    if (!label) fail("NotFoundError");
    if (broken.includes(label)) fail("NotReadableError");
    const track = { getSettings: () => ({ deviceId: label }), stop: () => stopped.push(label) };
    return { label, getTracks: () => [track], getVideoTracks: () => [track] };
  },
} } });
let opened = null, error = null;
try { opened = (await openCamera(id)).label; } catch (problem) { error = problem.name; }
console.log(JSON.stringify({ opened, error, tried, stopped }));
"""


def connect(cameras: list[str], broken: tuple[str, ...] = (), allowed: bool = False, answer: bool = True, id: str = "") -> dict[str, Any]:
    data = {"cameras": cameras, "broken": broken, "allowed": allowed, "answer": answer, "id": id}
    return run_node(SCRIPT, json.dumps(data).encode())


def test_a_webcam_that_is_in_use_does_not_stop_obs() -> None:
    assert connect(["Webcam", "OBS Virtual Camera"], broken=("Webcam",))["opened"] == "OBS Virtual Camera"


def test_obs_is_used_instead_of_a_working_webcam_which_is_turned_off() -> None:
    found = connect(["Webcam", "OBS Virtual Camera"])
    assert found["opened"] == "OBS Virtual Camera"
    assert found["stopped"] == ["Webcam"]


def test_the_webcam_is_left_alone_once_cameras_are_allowed() -> None:
    assert connect(["Webcam", "OBS Virtual Camera"], allowed=True)["tried"] == ["OBS Virtual Camera"]


def test_obs_as_the_default_camera_is_opened_once() -> None:
    assert connect(["OBS Virtual Camera", "Webcam"])["tried"] == ["OBS Virtual Camera"]


def test_an_obsbot_webcam_is_not_obs() -> None:
    assert connect(["OBSBOT Tiny 2", "OBS Virtual Camera"])["opened"] == "OBS Virtual Camera"


def test_the_other_obs_is_tried_when_one_does_not_open() -> None:
    cameras = ["OBS Virtual Camera", "Streamlabs OBS Virtual Webcam"]
    assert connect(cameras, broken=("OBS Virtual Camera",))["opened"] == "Streamlabs OBS Virtual Webcam"


def test_the_picked_camera_is_the_only_one_tried() -> None:
    assert connect(["OBS Virtual Camera", "Capture card"], allowed=True, id="Capture card")["tried"] == ["Capture card"]


def test_what_went_wrong_is_passed_on() -> None:
    assert connect(["Webcam"], broken=("Webcam",))["error"] == "NotReadableError"
    assert connect(["Webcam", "OBS Virtual Camera"], broken=("Webcam", "OBS Virtual Camera"))["error"] == "NotReadableError"
    assert connect(["Webcam", "OBS Virtual Camera"], answer=False) == {"opened": None, "error": "NotAllowedError", "tried": ["Webcam"], "stopped": []}
    assert connect([])["error"] == "NotFoundError"
    assert connect(["Webcam"])["opened"] == "Webcam"

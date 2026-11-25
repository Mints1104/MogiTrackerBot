from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "fetch_track_icons.py"
spec = importlib.util.spec_from_file_location("fetch_track_icons", SCRIPT)
fetch_track_icons = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch_track_icons)


def test_wiki_icon_titles() -> None:
    title = fetch_track_icons.wiki_icon_title

    assert title("FO", "Faraway Oasis") == "File:MKWorld Icon Faraway Oasis.png"
    assert title("BC", "Bowser's Castle") == "File:MKWorld Icon Bowsers Castle.png"
    assert title("GBR", "Great ? Block Ruins") == "File:MKWorld Icon Great Question Block Ruins.png"
    assert title("rMC1", "Mario Circuit 1") == "File:MKWorld SNES Mario Circuit 1 Icon.png"
    # The N64-era Mario Circuit is a normal course, not one of the SNES ones.
    assert title("rMC", "Mario Circuit") == "File:MKWorld Icon Mario Circuit.png"
    # Version 1.9.0 sub-courses use a third naming scheme, keeping "Mario Bros." with its period.
    assert title("rDH2", "Desert Hills 2") == "File:MKWorld Desert Hills 2 Icon.png"
    assert title("MBC2", "Mario Bros Circuit 2") == "File:MKWorld Mario Bros. Circuit 2 Icon.png"
    assert title("rMC2", "Mario Circuit 2") == "File:MKWorld SNES Mario Circuit 2 Icon.png"


def test_framed_icons_are_the_snes_courses_and_sub_courses() -> None:
    has_frame = fetch_track_icons.has_frame

    assert has_frame("rMC2") and has_frame("rKB1")
    assert has_frame("rDH2") and has_frame("SSS2") and has_frame("rSGB2")
    assert not has_frame("rDH") and not has_frame("MBC") and not has_frame("rMC")


def test_clear_outside_frame_only_clears_pixels_outside_the_frame() -> None:
    # 9x9 opaque teal icon with a white frame ring at index 2..6 and a dark map inside it.
    icon = np.zeros((9, 9, 4))
    icon[..., :3] = (0.1, 0.4, 0.4)
    icon[..., 3] = 1.0
    icon[2:7, 2:7, :3] = 1.0
    icon[3:6, 3:6, :3] = (0.2, 0.2, 0.2)

    cleaned = fetch_track_icons.clear_outside_frame(icon)

    alpha = cleaned[..., 3]
    assert alpha[0, 0] == 0 and alpha[8, 8] == 0 and alpha[0, 4] == 0
    assert (alpha[2:7, 2:7] == 1).all()
    assert np.array_equal(cleaned[..., :3], icon[..., :3])
    assert icon[0, 0, 3] == 1  # input is left untouched


def test_trim_padding_crops_to_visible_artwork() -> None:
    icon = np.zeros((10, 12, 4))
    icon[3:7, 2:9, :] = 1.0
    icon[0, 0, 3] = 0.02  # faint enough to count as padding

    trimmed = fetch_track_icons.trim_padding(icon)

    assert trimmed.shape == (4, 7, 4)
    assert (trimmed[..., 3] == 1).all()
    empty = np.zeros((4, 4, 4))
    assert fetch_track_icons.trim_padding(empty) is empty

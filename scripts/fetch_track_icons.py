"""Download Mario Kart World course icons from Super Mario Wiki for the stream overlay.

Icons are Nintendo artwork: they're fetched onto the machine running the bot for personal
overlay use and are gitignored, never committed. Run from the project root:

    python scripts/fetch_track_icons.py [output_dir] [--force]

Saves <abbr>.png (e.g. FO.png, rMC1.png) into output_dir (default: OVERLAY_ICONS_DIR or
overlay_icons/). Re-running skips icons that already exist unless --force is given.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from collections import deque
from pathlib import Path

import numpy as np
from matplotlib import image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mogi_tracker.database import TRACK_SEED  # noqa: E402

API_URL = "https://www.mariowiki.com/api.php"
USER_AGENT = "MogiTrackerBot-overlay/1.0 (personal stream overlay)"
ICON_WIDTH = 128
SNES_ABBR = re.compile(r"^r(MC|GV|CI|VL|KB)\d$")
# The version 1.9.0 sub-courses (rDH2, MBC2, ...): every other abbreviation ending in 2.
SUB_COURSE_ABBR = re.compile(r"^(?!r(MC|GV|CI|VL|KB)\d$)\w+2$")
# Where the wiki's file name spells a course differently from TRACK_SEED.
WIKI_NAMES = {"MBC2": "Mario Bros. Circuit 2"}
# Pixels at least this bright in every channel count as the framed icons' white frame.
FRAME_BRIGHTNESS = 0.75
# Pixels more transparent than this count as empty padding when trimming.
PADDING_ALPHA = 0.05


def wiki_icon_title(abbr: str, name: str) -> str:
    """The name of a track's icon file on the wiki."""
    if SNES_ABBR.match(abbr):
        return f"File:MKWorld SNES {name} Icon.png"
    if SUB_COURSE_ABBR.match(abbr):
        return f"File:MKWorld {WIKI_NAMES.get(abbr, name)} Icon.png"
    wiki_name = name.replace("'", "").replace("?", "Question")
    return f"File:MKWorld Icon {wiki_name}.png"


def has_frame(abbr: str) -> bool:
    return bool(SNES_ABBR.match(abbr) or SUB_COURSE_ABBR.match(abbr))


def clear_outside_frame(rgba: np.ndarray) -> np.ndarray:
    """Make everything outside the SNES and sub-course icons' light rounded frame transparent.

    Those icons are fully opaque, with coloured corners around the frame; flood-filling
    from the corners over non-frame pixels clears them without touching the map inside.
    """
    rgba = rgba.copy()
    height, width = rgba.shape[:2]
    frame = rgba[..., :3].min(axis=2) > FRAME_BRIGHTNESS
    seen = np.zeros((height, width), dtype=bool)
    queue: deque[tuple[int, int]] = deque()
    for y, x in ((0, 0), (0, width - 1), (height - 1, 0), (height - 1, width - 1)):
        if not frame[y, x] and not seen[y, x]:
            seen[y, x] = True
            queue.append((y, x))
    while queue:
        y, x = queue.popleft()
        rgba[y, x, 3] = 0
        for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
            if 0 <= ny < height and 0 <= nx < width and not seen[ny, nx] and not frame[ny, nx]:
                seen[ny, nx] = True
                queue.append((ny, nx))
    return rgba


def trim_padding(rgba: np.ndarray) -> np.ndarray:
    """Crop the transparent margin so every icon's artwork fills its overlay slot."""
    rows, cols = np.nonzero(rgba[..., 3] > PADDING_ALPHA)
    if rows.size == 0:
        return rgba
    return rgba[rows.min() : rows.max() + 1, cols.min() : cols.max() + 1]


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def resolve_icon_urls(titles: list[str]) -> dict[str, str]:
    """Ask the wiki where each icon file is. It answers for up to 50 at a time."""
    urls: dict[str, str] = {}
    for start in range(0, len(titles), 50):
        params = {
            "action": "query",
            "titles": "|".join(titles[start : start + 50]),
            "prop": "imageinfo",
            "iiprop": "url",
            "iiurlwidth": str(ICON_WIDTH),
            "format": "json",
        }
        query = json.loads(fetch(f"{API_URL}?{urllib.parse.urlencode(params)}")).get("query", {})
        # The API reports titles in normalized form; map them back to what we asked for.
        normalized = {item["to"]: item["from"] for item in query.get("normalized", [])}
        for page in query.get("pages", {}).values():
            info = page.get("imageinfo")
            if info:
                title = normalized.get(page["title"], page["title"])
                urls[title] = info[0].get("thumburl") or info[0]["url"]
    return urls


def save_icon(abbr: str, data: bytes, path: Path) -> None:
    rgba = image.imread(io.BytesIO(data), format="png")
    if rgba.shape[2] == 3:
        rgba = np.dstack([rgba, np.ones(rgba.shape[:2], dtype=rgba.dtype)])
    if has_frame(abbr):
        rgba = clear_outside_frame(rgba)
    image.imsave(path, trim_padding(rgba), format="png")


def main() -> int:
    """Download the icons that are missing, or all of them with --force."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output_dir", nargs="?", default=os.getenv("OVERLAY_ICONS_DIR", "overlay_icons"))
    parser.add_argument("--force", action="store_true", help="re-download icons that already exist")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    wanted = {
        abbr: wiki_icon_title(abbr, name)
        for abbr, name in TRACK_SEED
        if args.force or not (out_dir / f"{abbr}.png").exists()
    }
    if not wanted:
        print(f"All {len(TRACK_SEED)} icons already in {out_dir}")
        return 0

    urls = resolve_icon_urls(sorted(set(wanted.values())))
    missing: list[str] = []
    for abbr, title in wanted.items():
        url = urls.get(title)
        if url is None:
            missing.append(f"{abbr} ({title})")
            continue
        save_icon(abbr, fetch(url), out_dir / f"{abbr}.png")
        print(f"saved {abbr}.png")

    if missing:
        print("No icon found for: " + ", ".join(missing))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

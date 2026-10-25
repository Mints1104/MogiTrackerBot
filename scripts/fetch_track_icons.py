"""Download Mario Kart World course icons from Super Mario Wiki for the stream overlay.

Icons are Nintendo artwork: they're fetched onto the machine running the bot for personal
overlay use and are gitignored, never committed. Run from the project root:

    python scripts/fetch_track_icons.py [output_dir]

Saves <abbr>.png (e.g. FO.png, rMC1.png) into output_dir (default: OVERLAY_ICONS_DIR or
overlay_icons/). Re-running skips icons that already exist.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mogi_tracker.database import TRACK_SEED  # noqa: E402

API_URL = "https://www.mariowiki.com/api.php"
USER_AGENT = "MogiTrackerBot-overlay/1.0 (personal stream overlay)"
ICON_WIDTH = 128
SNES_ABBR = re.compile(r"^r(MC|GV|CI|VL|KB)\d$")


def wiki_icon_title(abbr: str, name: str) -> str:
    if SNES_ABBR.match(abbr):
        return f"File:MKWorld SNES {name} Icon.png"
    wiki_name = name.replace("'", "").replace("?", "Question")
    return f"File:MKWorld Icon {wiki_name}.png"


def fetch_json(params: dict[str, str]) -> dict:
    url = f"{API_URL}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def resolve_icon_urls(titles: list[str]) -> dict[str, str]:
    urls: dict[str, str] = {}
    for start in range(0, len(titles), 50):
        data = fetch_json(
            {
                "action": "query",
                "titles": "|".join(titles[start : start + 50]),
                "prop": "imageinfo",
                "iiprop": "url",
                "iiurlwidth": str(ICON_WIDTH),
                "format": "json",
            }
        )
        query = data.get("query", {})
        # The API reports titles in normalized form; map them back to what we asked for.
        normalized = {item["to"]: item["from"] for item in query.get("normalized", [])}
        for page in query.get("pages", {}).values():
            info = page.get("imageinfo")
            if info:
                title = normalized.get(page["title"], page["title"])
                urls[title] = info[0].get("thumburl") or info[0]["url"]
    return urls


def main() -> int:
    out_dir = Path(sys.argv[1] if len(sys.argv) > 1 else os.getenv("OVERLAY_ICONS_DIR", "overlay_icons"))
    out_dir.mkdir(parents=True, exist_ok=True)

    wanted = {
        abbr: wiki_icon_title(abbr, name)
        for abbr, name in TRACK_SEED
        if not (out_dir / f"{abbr}.png").exists()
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
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=30) as response:
            (out_dir / f"{abbr}.png").write_bytes(response.read())
        print(f"saved {abbr}.png")

    if missing:
        print("No icon found for: " + ", ".join(missing))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

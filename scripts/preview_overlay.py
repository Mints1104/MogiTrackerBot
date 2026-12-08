"""Run the stream overlay on this PC with an example mogi, to see changes before deploying.

    .venv/Scripts/python.exe scripts/preview_overlay.py [--port 8796]

Then open http://127.0.0.1:8796/ for the customise page, or /overlay/demo for the overlay itself.
Uses a temporary database, so nothing is saved. Courses show as abbreviations unless overlay_icons/
exists (see fetch_track_icons.py). Restart it to pick up code changes.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aiohttp import web  # noqa: E402

from mogi_tracker.database import Database  # noqa: E402
from mogi_tracker.overlay import create_overlay_app  # noqa: E402

USER_ID = 1
TOKEN = "demo"
RACES = [("rMC", 3), ("CC", 1), ("WS→rKTB", 10), ("DKS", 2), ("rDH", 8), ("rDH2", 4), ("RR", 12)]


def main() -> None:
    parser = argparse.ArgumentParser(description="Preview the stream overlay with an example mogi.")
    parser.add_argument("--port", type=int, default=8796)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        db = Database(str(Path(folder) / "preview.db"))
        db.initialize()
        db.get_overlay_token(USER_ID)
        conn = db.connect()
        with conn:
            conn.execute("UPDATE overlay_tokens SET token = ?", (TOKEN,))
        conn.close()
        mogi_id, _ = db.create_mogi_or_get_active(0, USER_ID, 12)
        for track, placement in RACES:
            db.add_race_entry(mogi_id, track, placement)

        async def home(request: web.Request) -> web.Response:
            raise web.HTTPFound(f"/overlay/{TOKEN}/customise")

        app = create_overlay_app(db, str(ROOT / "overlay_icons"))
        app.router.add_get("/", home)
        web.run_app(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()

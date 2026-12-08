"""Checks run by check_hardening.sh inside the bot's sandbox. Changes nothing outside a temporary test database."""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
TEST_DB = Path("data/sandbox-test.db")
failures = 0


def needs(name, check):
    """The bot must be able to do this."""
    global failures
    try:
        check()
        print("ok      works  ", name)
    except Exception as error:
        failures += 1
        print("FAILED  broken ", name, repr(error))


def blocked(name, check):
    """A compromised bot must not be able to do this."""
    global failures
    try:
        check()
    except Exception:
        print("ok      blocked", name)
    else:
        failures += 1
        print("FAILED  allowed", name)


def write_database():
    from mogi_tracker.database import Database

    try:
        live = sqlite3.connect("file:data/mogi.db?mode=ro", uri=True)
        copy = sqlite3.connect(TEST_DB)
        live.backup(copy)
        copy.close()
        live.close()
        Database(str(TEST_DB)).initialize()
        assert os.access("data/mogi.db", os.W_OK)
    finally:
        TEST_DB.unlink(missing_ok=True)


def draw_charts():
    from mogi_tracker.charts import render_mogi_history_chart, render_track_history_chart

    assert render_track_history_chart([1, 5, 3], "test", 12)
    assert render_mogi_history_chart([50, 80, 90], "test", 12)


def reach_discord():
    request = urllib.request.Request(
        "https://discord.com/api/v10/gateway", headers={"User-Agent": "DiscordBot (test, 1)"}
    )
    urllib.request.urlopen(request, timeout=20).close()


def run(command):
    subprocess.run(command, shell=True, check=True, capture_output=True, timeout=15)


def writable(path):
    # access() also reports read-only mounts.
    if not os.access(path, os.W_OK):
        raise PermissionError(path)


needs("save to the database", write_database)
needs("draw charts", draw_charts)
needs("import bot.py", lambda: __import__("bot"))
needs("read course icons", lambda: next(Path("overlay_icons").glob("*.png")).read_bytes())
needs("reach Discord", reach_discord)

blocked("sudo", lambda: run("sudo -n true"))
blocked("the system bus", lambda: run("busctl --system list"))
blocked("cron jobs", lambda: run("crontab -l"))
blocked("new namespaces", lambda: run("unshare -Ur true"))
blocked("other processes", lambda: os.listdir("/proc/self"))
blocked("SSH keys", lambda: os.listdir(Path.home() / ".ssh"))
blocked("backups", lambda: os.listdir(Path.home() / "backups"))
blocked("tunnel credentials", lambda: os.listdir("/etc/cloudflared"))
for path in (APP, APP / "bot.py", APP / ".env", APP / ".venv", APP / "mogi_tracker", "/etc"):
    blocked(f"writing to {path}", lambda path=path: writable(path))

print("All checks passed." if not failures else f"{failures} check(s) failed.")
sys.exit(1 if failures else 0)

"""Deploy the bot to the server from this PC.

    .venv/Scripts/python.exe scripts/deploy.py --remote opc@HOST --key PATH_TO_KEY [--dry-run]
    .venv/Scripts/python.exe scripts/deploy.py --test

Runs the tests (unless this exact version passed them in the last day; --test only does this part), then copies over bot.py, mogi_tracker/*.py, mogi_tracker/auto_js/*.js and requirements.txt where
they differ from the server's, and restarts the bot. It stops if:
  - someone has started a mogi or logged a race in the last 30 minutes (--even-if-busy overrides this)
  - the server's copy of a file was never in git, so deploying would lose changes (--force overrides this;
    also needed after deploying something you haven't committed)

If the bot doesn't log in, the old files go back and it restarts. That doesn't undo newly installed
packages or database migrations; a copy of the database from just before is kept with the old files, in
~/deploy-backups on the server.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import hashlib
import io
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATTERNS = ["bot.py", "mogi_tracker/*.py", "mogi_tracker/auto_js/*.js", "requirements.txt"]
TEST_TEMP = ROOT / ".pytest_tmp"
# These take about as long as half of the others together, so each runs on its own.
SLOW_TESTS = ["test_auto_page_reading.py", "test_auto_page_teams.py"]
# Everything the tests' results depend on. Their pictures aren't in git, so those are added separately.
TESTED = [*PATTERNS, "tests", "scripts"]
# A day, as a few tests use today's date.
TESTS_COUNT_FOR = 24 * 60 * 60

# Exits 3 if the bot is busy, 1 if the new version was rolled back. $1 app folder, $2 service,
# $3 "busy-ok" or "check-busy", $4 uploaded tar, then the files in it.
REMOTE_SCRIPT = r"""
set -euo pipefail
APP=$1 SERVICE=$2 BUSY=$3 TAR=$4; shift 4
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE" "$TAR"' EXIT
cd "$APP"
PY="$APP/.venv/bin/python"

tar -xf "$TAR" -C "$STAGE"
for f in "$@"; do
  case $f in *.py) "$PY" -c 'import sys; compile(open(sys.argv[1], encoding="utf-8").read(), sys.argv[1], "exec")' "$STAGE/$f";; esac
done

stop_if_busy() {
  if [ "$BUSY" != check-busy ]; then return; fi
  "$PY" - <<'PYTHON' || exit 3
import sqlite3, sys
db = sqlite3.connect("file:data/mogi.db?mode=ro", uri=True)
recent = "julianday({}.created_at) > julianday('now', '-30 minutes')"
count = db.execute(
    "SELECT COUNT(*) FROM mogis m WHERE m.status = 'ACTIVE' AND (" + recent.format("m")
    + " OR EXISTS (SELECT 1 FROM race_entries r WHERE r.mogi_id = m.id AND " + recent.format("r") + "))"
).fetchone()[0]
if count:
    print(f"{count} mogi(s) in progress. Try again later.")
    sys.exit(1)
PYTHON
}

# The running bot uses the same packages, so they're left alone while someone is mid-mogi.
stop_if_busy
if [ -f "$STAGE/requirements.txt" ]; then
  "$APP/.venv/bin/pip" install -q -r "$STAGE/requirements.txt"
  # Installing can take minutes, so someone may have started since.
  stop_if_busy
fi

SAVED=~/deploy-backups/auto-$(date +%Y%m%d-%H%M%S)
mkdir -p "$SAVED"
"$PY" scripts/backup_db.py "$SAVED"
for f in "$@"; do if [ -f "$f" ]; then cp -p --parents "$f" "$SAVED"; fi; done
ls -1d ~/deploy-backups/auto-* | head -n -10 | xargs -r rm -rf

rollback() {
  trap - ERR
  echo "Putting the old version back."
  for f in "$@"; do if [ -f "$SAVED/$f" ]; then cp -p "$SAVED/$f" "$f"; else rm -f "$f"; fi; done
  restart && echo "The old version is running again." || echo "THE OLD VERSION DID NOT START EITHER. Check the bot now."
  exit 1
}

restart() {
  local since; since="@$(date +%s)"
  sudo systemctl restart "$SERVICE" || return 1
  for _ in $(seq 1 30); do
    sleep 2
    if sudo journalctl -u "$SERVICE" --since "$since" -o cat --no-pager | grep "Logged in as" >/dev/null; then
      sleep 5
      systemctl is-active --quiet "$SERVICE" && return 0
    fi
  done
  sudo journalctl -u "$SERVICE" --since "$since" -o cat --no-pager | grep -v /overlay/ | tail -n 20
  return 1
}

for f in "$@"; do mkdir -p "$(dirname "$f")" && cp "$STAGE/$f" "$f" || rollback "$@"; done
restart || rollback "$@"
echo "Deployed. The bot is logged in."
"""


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)


def in_git(content: bytes) -> bool:
    """Whether this exact file content has ever been stored in this repository."""
    blob = hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()
    return git("cat-file", "-e", blob).returncode == 0


def unix(content: bytes) -> bytes:
    return content.replace(b"\r\n", b"\n")


def run_tests() -> bool:
    """Run every test file, in four groups at the same time. Returns whether they all passed."""
    files = sorted((ROOT / "tests").glob("test_*.py"))
    slow = [file for file in files if file.name in SLOW_TESTS]
    others = [file for file in files if file.name not in SLOW_TESTS]
    groups = [[file] for file in slow] + [others[::2], others[1::2]]
    TEST_TEMP.mkdir(exist_ok=True)
    # They'd all write to the same cache folder, so it's off.
    command = [sys.executable, "-m", "pytest", "-q", "--disable-warnings", "-p", "no:cacheprovider"]
    running = []
    for number, group in enumerate(groups):
        output = open(TEST_TEMP / f"{number}.txt", "w+", encoding="utf-8", errors="replace")
        names = [str(file) for file in group]
        running.append((subprocess.Popen(
            [*command, f"--basetemp={TEST_TEMP / str(number)}", *names], cwd=ROOT, stdout=output, stderr=subprocess.STDOUT,
        ), output))
    passed = True
    for tests, output in running:
        failed = tests.wait() != 0
        passed = passed and not failed
        output.seek(0)
        text = output.read()
        output.close()
        print(text if failed else text.strip().splitlines()[-1])
    shutil.rmtree(TEST_TEMP, ignore_errors=True)
    return passed


def tested_version() -> str:
    """A hash of everything that could change the tests' results, including untracked files and installed packages."""
    listed = git("ls-files", "--cached", "--others", "--exclude-standard", "--", *TESTED)
    if listed.returncode != 0:
        sys.exit(f"Couldn't list the files to test. {listed.stderr}")
    version = hashlib.sha256(sys.version.encode())
    for package in sorted(f"{found.metadata['Name']} {found.version}" for found in importlib.metadata.distributions()):
        version.update(package.encode() + b"\0")
    names = [name for name in sorted(set(listed.stdout.splitlines())) if (ROOT / name).is_file()]
    for name in names:
        content = unix((ROOT / name).read_bytes())
        version.update(f"{name} {len(content)}\0".encode() + content)
    pictures = [file for file in (ROOT / "tests" / "samples").rglob("*") if file.is_file()]
    for name in sorted(f"{file.relative_to(ROOT).as_posix()} {file.stat().st_size}" for file in pictures):
        version.update(name.encode() + b"\0")
    return version.hexdigest()


def tests_pass() -> bool:
    """Run the tests, unless they already passed for this exact version."""
    # In .git, so it's never committed and every worktree shares it.
    passed_file = Path(ROOT, git("rev-parse", "--git-common-dir").stdout.strip()) / "tests-passed"
    version = tested_version()
    if passed_file.is_file() and passed_file.read_text() == version and time.time() - passed_file.stat().st_mtime < TESTS_COUNT_FOR:
        print("This version already passed the tests.")
        return True
    if not run_tests():
        return False
    # A file edited while they ran may not have been tested.
    if tested_version() == version:
        passed_file.write_text(version)
    return True


def main() -> int:
    """Test, compare, copy, restart and check, stopping at the first problem."""
    parser = argparse.ArgumentParser(description="Deploy the bot to the server.")
    parser.add_argument("--remote", help="e.g. opc@203.0.113.5")
    parser.add_argument("--key", help="SSH private key")
    parser.add_argument("--app-dir", default="/home/opc/mogi-bot")
    parser.add_argument("--service", default="mogitracker")
    parser.add_argument("--dry-run", action="store_true", help="only show which files differ")
    parser.add_argument("--even-if-busy", action="store_true", help="restart even if someone is mid-mogi")
    parser.add_argument("--force", action="store_true", help="overwrite server files that were never in git")
    parser.add_argument("--test", action="store_true", help="only run the tests, so that deploying can skip them")
    args = parser.parse_args()
    if args.test:
        return 0 if tests_pass() else 1
    if not args.remote or not args.key:
        parser.error("--remote and --key are needed to deploy")

    options = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-i", args.key]

    def ssh(command: str, **kwargs) -> subprocess.CompletedProcess:
        return subprocess.run(["ssh", *options, args.remote, command], **kwargs)

    # Includes new files that aren't committed yet.
    listed = git("ls-files", "--cached", "--others", "--exclude-standard", "--", *PATTERNS)
    names = [name for name in listed.stdout.splitlines() if (ROOT / name).is_file()]
    if listed.returncode != 0 or not names:
        sys.exit(f"Couldn't list the files to deploy. {listed.stderr}")
    local = {name: unix((ROOT / name).read_bytes()) for name in names}

    quoted = " ".join(shlex.quote(name) for name in names)
    fetched = ssh(
        f"cd {shlex.quote(args.app_dir)} && for f in {quoted}; do [ -f $f ] && echo $f; done | tar -cf - -T -",
        stdout=subprocess.PIPE,
    )
    if fetched.returncode != 0:
        sys.exit("Couldn't read the server's files.")
    with tarfile.open(fileobj=io.BytesIO(fetched.stdout)) as tar:
        server = {member.name: unix(tar.extractfile(member).read()) for member in tar.getmembers()}

    changed = [name for name in names if server.get(name) != local[name]]
    if not changed:
        print("The server already has this version.")
        return 0
    unknown = [name for name in changed if name in server and not in_git(server[name])]
    print("Files to deploy:")
    for name in changed:
        print(f"  {name}" + ("  (the server's copy was never in git)" if name in unknown else ""))
    if args.dry_run:
        return 0
    if unknown and not args.force:
        sys.exit("Stopped: check what's on the server first, or use --force to overwrite it.")

    sys.stdout.flush()  # Keep our output in order with the test output.
    if not tests_pass():
        sys.exit("Stopped: the tests failed.")

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name in changed:
            info = tarfile.TarInfo(name)
            info.size = len(local[name])
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(local[name]))
    upload = ssh("f=$(mktemp) && cat > $f && echo $f", input=buffer.getvalue(), stdout=subprocess.PIPE)
    if upload.returncode != 0:
        sys.exit("Stopped: the upload failed.")

    busy = "busy-ok" if args.even_if_busy else "check-busy"
    remote_args = [args.app_dir, args.service, busy, upload.stdout.decode().strip(), *changed]
    command = "bash -c " + shlex.quote(unix(REMOTE_SCRIPT.encode()).decode()) + " deploy " + shlex.join(remote_args)
    return ssh(command).returncode


if __name__ == "__main__":
    sys.exit(main())

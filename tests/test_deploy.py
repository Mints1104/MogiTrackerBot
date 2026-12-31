from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import deploy  # noqa: E402


@pytest.fixture
def runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """A small project to test. The list grows by one each time its tests run, and they pass unless its first item is False."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "bot.py").write_bytes(b"one\ntwo\n")
    (tmp_path / "tests" / "samples").mkdir(parents=True)
    runs: list[bool] = []

    def run_tests() -> bool:
        runs.append(True)
        return runs[0]

    monkeypatch.setattr(deploy, "ROOT", tmp_path)
    monkeypatch.setattr(deploy, "run_tests", run_tests)
    return runs


def test_the_same_version_is_only_tested_once(runs: list[bool], tmp_path: Path) -> None:
    assert deploy.tests_pass() and deploy.tests_pass()
    # Git can check the same file out with other line endings.
    (tmp_path / "bot.py").write_bytes(b"one\r\ntwo\r\n")
    assert deploy.tests_pass()
    assert len(runs) == 1


def test_any_change_is_tested(runs: list[bool], tmp_path: Path) -> None:
    deploy.tests_pass()
    for count, name in enumerate(("bot.py", "tests/test_new.py", "tests/samples/picture.png", "mogi_tracker/auto_js/new.js"), start=2):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("changed")
        deploy.tests_pass()
        assert len(runs) == count, name


def test_failed_tests_run_again(runs: list[bool]) -> None:
    runs.append(False)
    assert not deploy.tests_pass()
    assert not deploy.tests_pass()
    assert len(runs) == 3


def test_a_pass_only_counts_for_a_day(runs: list[bool], tmp_path: Path) -> None:
    deploy.tests_pass()
    yesterday = time.time() - 25 * 60 * 60
    os.utime(tmp_path / ".git" / "tests-passed", (yesterday, yesterday))
    deploy.tests_pass()
    assert len(runs) == 2


def test_a_file_changed_during_the_tests_is_tested_again(runs: list[bool], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_tests = deploy.run_tests

    def edit_and_run() -> bool:
        (tmp_path / "bot.py").write_text(f"edit {len(runs)}")
        return run_tests()

    monkeypatch.setattr(deploy, "run_tests", edit_and_run)
    deploy.tests_pass()
    deploy.tests_pass()
    assert len(runs) == 2


def find_bash() -> str | None:
    """Git's own bash on Windows, where plain "bash" can be WSL's."""
    if os.name != "nt":
        return shutil.which("bash")
    git = shutil.which("git")
    found = [folder / "bin" / "bash.exe" for folder in Path(git).parents] if git else []
    return next((str(path) for path in found if path.is_file()), None)


class FakeServer:
    """The app folder on a pretend server. `log` gets a line for each package install and restart."""

    def __init__(self, folder: Path) -> None:
        self.app, self.home, self.tools, self.log = folder / "app", folder / "home", folder / "tools", folder / "log.txt"
        for path in (self.app / ".venv" / "bin", self.app / "data", self.app / "scripts", self.home, self.tools):
            path.mkdir(parents=True)
        self.log.write_text("")
        with sqlite3.connect(self.app / "data" / "mogi.db") as db:
            db.execute("CREATE TABLE mogis (id INTEGER PRIMARY KEY, status TEXT, created_at TEXT)")
            db.execute("CREATE TABLE race_entries (mogi_id INTEGER, created_at TEXT)")
        db.close()
        (self.app / "scripts" / "backup_db.py").write_text("")
        (self.app / "start_mogi.py").write_text(
            "import sqlite3\ndb = sqlite3.connect('data/mogi.db')\n"
            f"db.execute(\"INSERT INTO mogis (status, created_at) VALUES ('ACTIVE', '{datetime.now(timezone.utc).isoformat()}')\")\n"
            "db.commit()\n"
        )
        log = self.log.as_posix()
        self.script(self.app / ".venv" / "bin" / "python", f'exec "{Path(sys.executable).as_posix()}" "$@"')
        self.script(self.app / ".venv" / "bin" / "pip", f'echo install >> "{log}"')
        self.script(self.tools / "sudo", f'case $1 in journalctl) echo "Logged in as Test";; *) echo "$2" >> "{log}";; esac')
        self.script(self.tools / "systemctl", "exit 0")
        self.script(self.tools / "sleep", "exit 0")

    @staticmethod
    def script(path: Path, text: str) -> None:
        path.write_bytes(f"#!/bin/sh\n{text}\n".encode())
        path.chmod(0o755)

    def start_mogi(self) -> None:
        subprocess.run([sys.executable, "start_mogi.py"], cwd=self.app, check=True)

    def deploy(self, bash: str, busy: str = "check-busy") -> tuple[int, list[str]]:
        """The exit code, and what was installed and restarted."""
        new = self.home / "requirements.txt"
        new.write_text("new-package\n")
        with tarfile.open(self.home / "upload.tar", "w") as tar:
            tar.add(new, "requirements.txt")
        # Inside bash, so that Git's bash turns Windows paths into its own first.
        start = 'cd "$1"; APP=$PWD; cd "$2"; export HOME=$PWD; cd "$3"; export PATH=$PWD:$PATH; bash -c "$4" deploy "$APP" bot "$5" "$HOME/upload.tar" requirements.txt'
        done = subprocess.run(
            [bash, "-c", start, "test", self.app.as_posix(), self.home.as_posix(), self.tools.as_posix(), deploy.REMOTE_SCRIPT, busy],
            capture_output=True, text=True, timeout=60,
        )
        print(done.stdout, done.stderr)
        return done.returncode, self.log.read_text().split()


@pytest.fixture
def bash() -> str:
    return find_bash() or pytest.skip("needs bash")


@pytest.fixture
def server(tmp_path: Path) -> FakeServer:
    return FakeServer(tmp_path)


def test_packages_are_installed_before_the_restart(server: FakeServer, bash: str) -> None:
    assert server.deploy(bash) == (0, ["install", "restart"])
    assert (server.app / "requirements.txt").read_text() == "new-package\n"


def test_nothing_is_installed_while_someone_is_mid_mogi(server: FakeServer, bash: str) -> None:
    server.start_mogi()
    assert server.deploy(bash) == (3, [])
    assert not (server.app / "requirements.txt").exists()
    assert server.deploy(bash, "busy-ok") == (0, ["install", "restart"])


def test_a_mogi_started_during_the_install_stops_the_restart(server: FakeServer, bash: str) -> None:
    server.script(server.app / ".venv" / "bin" / "pip", f'echo install >> "{server.log.as_posix()}"; .venv/bin/python start_mogi.py')
    assert server.deploy(bash) == (3, ["install"])
    assert not (server.app / "requirements.txt").exists()

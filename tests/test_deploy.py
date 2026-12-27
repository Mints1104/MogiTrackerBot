from __future__ import annotations

import os
import subprocess
import sys
import time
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

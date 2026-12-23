"""Reads text in pictures with Windows' own text reader, through a PowerShell helper that's kept running."""

from __future__ import annotations

import base64
import io
import subprocess
from pathlib import Path

from PIL import Image

SCRIPT = Path(__file__).with_name("read_text.ps1")


class TextReader:
    def __enter__(self) -> TextReader:
        self._helper = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            errors="replace",
        )
        if self._helper.stdout.readline().strip() != "ready":
            self.__exit__()
            raise RuntimeError("Windows' text reader couldn't start. It needs a language with text recognition installed.")
        return self

    def __exit__(self, *_: object) -> None:
        self._helper.stdin.close()
        try:
            self._helper.wait(5)
        except subprocess.TimeoutExpired:
            self._helper.kill()

    def read(self, picture: Image.Image) -> str:
        png = io.BytesIO()
        picture.save(png, "PNG")
        self._helper.stdin.write(base64.b64encode(png.getvalue()).decode() + "\n")
        self._helper.stdin.flush()
        line = self._helper.stdout.readline()
        if not line:
            raise RuntimeError("Windows' text reader stopped.")
        return line.strip()

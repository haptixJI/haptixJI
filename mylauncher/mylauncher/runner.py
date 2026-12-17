"""Running a command and streaming its output."""

from __future__ import annotations

import os
import subprocess
import threading
from typing import Callable

from .launch import Command


class ProcessRunner:
    """Runs one command at a time. ``on_line`` and ``on_exit`` are called from
    a background thread, so a UI should pass them through a queue."""

    def __init__(
        self,
        on_line: Callable[[str], None],
        on_exit: Callable[[int], None],
    ) -> None:
        self._on_line = on_line
        self._on_exit = on_exit
        self._process: subprocess.Popen[str] | None = None

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self, command: Command) -> None:
        if self.running:
            raise RuntimeError("A command is already running.")
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0  # type: ignore[attr-defined]
        process = subprocess.Popen(
            command.argv,
            cwd=command.cwd,
            env=command.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=flags,
        )
        self._process = process
        threading.Thread(target=self._pump, args=(process,), daemon=True).start()

    def _pump(self, process: subprocess.Popen[str]) -> None:
        assert process.stdout is not None
        for line in process.stdout:
            self._on_line(line.rstrip("\r\n"))
        self._on_exit(process.wait())

    def stop(self) -> None:
        """Ask the command to end, and force it to if it has not after 5 s."""
        process = self._process
        if process is None or process.poll() is not None:
            return
        process.terminate()
        threading.Timer(5.0, lambda: process.poll() is None and process.kill()).start()

"""Start/Pause/Resume/Stop state and the console commands that drive it."""
from __future__ import annotations

import queue
import sys
from enum import Enum
from threading import Thread


class RunState(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"


_MOVES = {
    "start": ({RunState.IDLE}, RunState.RUNNING),
    "pause": ({RunState.RUNNING}, RunState.PAUSED),
    "resume": ({RunState.PAUSED}, RunState.RUNNING),
    "stop": ({RunState.IDLE, RunState.RUNNING, RunState.PAUSED}, RunState.STOPPED),
}


class Controller:
    def __init__(self) -> None:
        self.state = RunState.IDLE

    def apply(self, command: str) -> bool:
        """Apply a command. Returns False if it is not valid in the current state."""
        allowed, target = _MOVES[command]
        if self.state not in allowed:
            return False
        self.state = target
        return True


class ConsoleInput:
    """Reads stdin on a thread, because Playwright must stay on the main thread."""

    def __init__(self) -> None:
        self._lines: queue.Queue[str] = queue.Queue()

    def start(self) -> None:
        Thread(target=self._read, daemon=True, name="console").start()

    def _read(self) -> None:
        for line in sys.stdin:
            self._lines.put(line.strip())
        self._lines.put("stop")  # input closed

    def push(self, line: str) -> None:
        self._lines.put(line)

    def poll(self) -> str | None:
        try:
            return self._lines.get_nowait()
        except queue.Empty:
            return None

    def ask(self, prompt: str) -> str:
        print(prompt, end="", flush=True)
        return self._lines.get()

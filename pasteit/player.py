"""What the dock is doing. The browser owns the audio element. This is the shared state.

A control() call stores a command with a rising seq. The open tab
applies that command to its <audio> element and reports the result
back with report(). The server never plays sound itself.
"""

from __future__ import annotations

import threading

from pasteit.errors import PasteItError

# Closed set so a companion tool cannot set an arbitrary playback speed.
RATES = (0.8, 1.0, 1.25, 1.5)
ACTIONS = {"play", "pause", "seek", "back", "forward", "rate", "loop", "previous", "next"}


class Player:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seq = 0
        self._state = {
            "scene_id": None,
            "playing": False,
            "time": 0.0,
            "duration": 0.0,
            "rate": 1.0,
            "loop": False,
            "volume": 1.0,
            "muted": False,
            "follow": False,
            "assembly": "scene",
            "chapter_id": None,
        }
        self._command: dict | None = None

    def snapshot(self) -> dict:
        with self._lock:
            return {**self._state, "command": self._command}

    def report(self, **fields) -> dict:
        with self._lock:
            for key, value in fields.items():
                if key in self._state and value is not None:
                    self._state[key] = value
            return {**self._state}

    def control(self, action: str, **extra) -> dict:
        """Queue one dock command. seq lets the tab ignore a command it already applied."""
        name = (action or "").strip().lower()
        if name not in ACTIONS:
            raise PasteItError("Player action is play, pause, seek, back, forward, rate, loop, previous, or next")
        if name == "rate":
            rate = float(extra.get("rate") or 0)
            if rate not in RATES:
                raise PasteItError("Speed is 0.8, 1.0, 1.25, or 1.5")
            extra["rate"] = rate
        with self._lock:
            self._seq += 1
            command = {"type": "player", "seq": self._seq, "action": name, **_plain(extra)}
            self._command = command
            if name == "play":
                self._state["playing"] = True
            elif name == "pause":
                self._state["playing"] = False
            elif name == "rate":
                self._state["rate"] = extra["rate"]
            elif name == "loop":
                self._state["loop"] = bool(extra.get("loop"))
            elif name == "seek" and extra.get("time") is not None:
                self._state["time"] = float(extra["time"])
            elif name in {"previous", "next"} and extra.get("scene_id"):
                self._state["scene_id"] = extra["scene_id"]
                self._state["playing"] = True
                self._state["time"] = 0.0
            elif name in {"previous", "next"} and extra.get("time") is not None:
                self._state["time"] = float(extra["time"])
            elif name in {"previous", "next"} and extra.get("chapter_id"):
                self._state["chapter_id"] = extra["chapter_id"]
                self._state["playing"] = True
                self._state["time"] = 0.0
            return dict(command)


def _plain(extra: dict) -> dict:
    clean = {}
    for key, value in extra.items():
        if value is not None:
            clean[key] = value
    return clean

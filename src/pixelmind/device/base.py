"""Device controller interface. This is the only platform-dependent part of PixelMind (spec 1.2)."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod

import numpy as np


class Device(ABC):
    @abstractmethod
    def screenshot(self) -> np.ndarray:
        """Current screen as an RGB uint8 array (H, W, 3)."""

    @abstractmethod
    def tap(self, x: int, y: int) -> None: ...

    @abstractmethod
    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_s: float = 0.3) -> None: ...

    @abstractmethod
    def back(self) -> None: ...

    @abstractmethod
    def type_text(self, text: str) -> None: ...

    @abstractmethod
    def start_app(self) -> None: ...

    @abstractmethod
    def stop_app(self) -> None: ...

    @abstractmethod
    def is_app_running(self) -> bool: ...

    @abstractmethod
    def read_new_logs(self) -> list[str]:
        """Log lines written since the previous call (logcat on Android)."""

    def now(self) -> float:
        """Clock used by time-based oracles. The fake device overrides it with a virtual clock."""
        return time.monotonic()

    def stalled_seconds(self) -> float | None:
        """The longest time the game's main thread stood still since the last call, when the game can tell
        (Unity Bridge). None = unknown, the freeze oracle then works from the screen."""
        return None

    def frame_counter(self) -> int | None:
        """Frames the game has drawn so far, if the device can ask the game (Unity Bridge). None = unknown."""
        return None

    def in_app(self) -> bool:
        """Is the game the app in front? (an ad or store page may have opened on top of it)"""
        return True

    def foreground(self) -> str:
        return ""

    def wait(self, seconds: float) -> None:
        time.sleep(seconds)

    def restart_app(self) -> None:
        self.stop_app()
        self.start_app()

    def close(self) -> None:
        pass

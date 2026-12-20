"""Android device controller over adb (emulator or physical device).

Uses `adbutils` (MIT, pure Python). Screenshots go through `screencap`, which is slow
(~0.3-0.8 s). If that becomes the bottleneck, switch the screenshot call to Airtest's
minicap/javacap or scrcpy behind this same class.
"""

from __future__ import annotations

import io

import numpy as np
from PIL import Image

from .base import Device


class AndroidDevice(Device):
    def __init__(self, package: str, serial: str | None = None, apk: str | None = None):
        import adbutils

        self.package = package
        self.dev = adbutils.adb.device(serial=serial)
        if not self.dev.shell(f"pm path {package}").strip():
            raise RuntimeError(f"{package} is not installed on the phone. Install it from the Play Store first.")
        if apk:
            self.dev.install(apk, nolaunch=True)
        self.dev.shell("logcat -c")
        self._log_seen = 0

    def screenshot(self) -> np.ndarray:
        png = self.dev.shell("screencap -p", encoding=None)
        return np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))

    def tap(self, x: int, y: int) -> None:
        self.dev.shell(f"input tap {x} {y}")

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_s: float = 0.3) -> None:
        self.dev.shell(f"input swipe {x1} {y1} {x2} {y2} {int(duration_s * 1000)}")

    def back(self) -> None:
        self.dev.shell("input keyevent KEYCODE_BACK")

    def type_text(self, text: str) -> None:
        self.dev.shell(["input", "text", text.replace(" ", "%s")])

    def start_app(self) -> None:
        self.dev.app_start(self.package)

    def stop_app(self) -> None:
        self.dev.app_stop(self.package)

    def is_app_running(self) -> bool:
        return bool(self.dev.shell(f"pidof {self.package}").strip())

    def foreground(self) -> str:
        try:
            return self.dev.app_current().package
        except Exception:  # noqa: BLE001 - lock screen / no focused window
            return ""

    def in_app(self) -> bool:
        return self.foreground() == self.package

    def read_new_logs(self) -> list[str]:
        # only the tags the crash oracle reads: a real phone logs thousands of lines a minute
        lines = self.dev.shell(
            "logcat -d -v brief -b main,system,crash AndroidRuntime:E ActivityManager:E libc:F DEBUG:F CRASH:* *:S"
        ).splitlines()
        if len(lines) < self._log_seen:  # buffer rotated
            self._log_seen = 0
        new = lines[self._log_seen :]
        self._log_seen = len(lines)
        return new

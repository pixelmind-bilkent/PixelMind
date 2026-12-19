"""A tiny fake "mobile game" that runs in-process.

It lets the whole agent loop (perception, decision, oracles, reporting) run on any laptop
or CI machine without an emulator, and it has the same kinds of injectable bugs that we
will put into the real Unity test games. It is a development tool, not an evaluation target.

Bugs (turn on with `device.bugs` in the profile):
  crash_level2        entering Level 2 kills the app (FATAL EXCEPTION in the log)
  freeze_shop         buying in the shop freezes the UI; an ANR follows after a few inputs
  softlock_settings   Back does nothing on the settings screen
  missing_texture     Level 1 draws a magenta placeholder tile
  free_purchase       buying a gem does not take coins (invariant violation)
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .base import Device

W, H = 720, 1280
BG = (32, 42, 72)
BUTTON = (240, 180, 40)
KNOWN_BUGS = {"crash_level2", "freeze_shop", "softlock_settings", "missing_texture", "free_purchase"}
TILE_COLORS = [(70, 160, 230), (90, 200, 120), (230, 90, 90), (170, 110, 220)]


@dataclass
class _Button:
    label: str
    box: tuple[int, int, int, int]
    action: str


class FakeGameDevice(Device):
    def __init__(self, bugs: list[str] | None = None, seed: int = 0):
        unknown = set(bugs or []) - KNOWN_BUGS
        if unknown:
            raise ValueError(f"unknown fake bugs: {sorted(unknown)}")
        self.bugs = set(bugs or [])
        self.font = ImageFont.load_default(size=40)
        self.small = ImageFont.load_default(size=30)
        self.clock = 0.0
        self.running = False
        self.frozen = False
        self.ignored_inputs = 0
        self.logs: list[str] = []
        self.coins, self.gems, self.sound = 100, 0, True
        self.screen = "home"
        self.tiles = [i % 4 for i in range(16)]
        self.buttons: list[_Button] = []

    # ---- Device API -------------------------------------------------------------------------------
    def now(self) -> float:
        return self.clock

    def wait(self, seconds: float) -> None:
        self.clock += seconds

    def screenshot(self) -> np.ndarray:
        return np.asarray(self._render())

    def tap(self, x: int, y: int) -> None:
        self._input()
        if not self._accepts_input():
            return
        self._render()  # make sure button boxes match the current screen
        for b in self.buttons:
            x1, y1, x2, y2 = b.box
            if x1 <= x <= x2 and y1 <= y <= y2:
                self._handle(b.action)
                return

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_s: float = 0.3) -> None:
        self._input()

    def back(self) -> None:
        self._input()
        if not self._accepts_input():
            return
        parent = {"levels": "menu", "shop": "menu", "settings": "menu", "pause": "level1", "win": "menu"}
        if self.screen == "settings" and "softlock_settings" in self.bugs:
            return
        if self.screen in parent:
            self.screen = parent[self.screen]

    def type_text(self, text: str) -> None:
        self._input()

    def start_app(self) -> None:
        self.running, self.frozen, self.ignored_inputs = True, False, 0
        self.screen = "menu"
        self.clock += 2.0
        self.logs.append("I/Unity: Game started")

    def stop_app(self) -> None:
        self.running = False
        self.screen = "home"

    def is_app_running(self) -> bool:
        return self.running

    def read_new_logs(self) -> list[str]:
        new, self.logs = self.logs, []
        return new

    # ---- game logic ---------------------------------------------------------------------------------
    def _input(self) -> None:
        self.clock += 1.0

    def _accepts_input(self) -> bool:
        if not self.running:
            return False
        if self.frozen:
            self.ignored_inputs += 1
            if self.ignored_inputs == 5:
                self.logs.append("E/ActivityManager: ANR in com.pixelmind.fakegame (Input dispatching timed out)")
            return False
        return True

    def _handle(self, action: str) -> None:
        if action.startswith("goto:"):
            target = action[5:]
            if target == "level2" and "crash_level2" in self.bugs:
                self.running = False
                self.screen = "home"
                self.logs += [
                    "E/AndroidRuntime: FATAL EXCEPTION: UnityMain",
                    "E/AndroidRuntime: java.lang.NullPointerException: Level2Loader.board is null",
                ]
                return
            self.screen = target
        elif action == "buy":
            if self.coins >= 30:
                self.gems += 1
                if "free_purchase" not in self.bugs:
                    self.coins -= 30
                if "freeze_shop" in self.bugs:
                    self.frozen = True
        elif action == "win":
            self.coins += 50
            self.screen = "win"
        elif action == "sound":
            self.sound = not self.sound
        elif action.startswith("tile:"):
            i = int(action[5:])
            self.tiles[i] = (self.tiles[i] + 1) % 4

    # ---- rendering ----------------------------------------------------------------------------------
    def _render(self) -> Image.Image:
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        self.buttons = []
        s = self.screen
        if s == "home":
            img.paste((15, 15, 15), (0, 0, W, H))
            d.text((W // 2, 300), "Android Home", font=self.font, fill=(200, 200, 200), anchor="mm")
            return img
        if self.frozen:
            s = "shop"  # frozen frame: the shop as it was when it froze
        if s == "menu":
            self._title(d, "PixelMind Demo")
            self._label(d, f"Coins: {self.coins}", 220)
            self._button(d, "PLAY", 520, "goto:levels")
            self._button(d, "SHOP", 680, "goto:shop")
            self._button(d, "SETTINGS", 840, "goto:settings")
        elif s == "levels":
            self._title(d, "Select Level")
            self._button(d, "LEVEL 1", 520, "goto:level1")
            self._button(d, "LEVEL 2", 680, "goto:level2")
            self._button(d, "BACK", 1100, "goto:menu")
        elif s in ("level1", "level2"):
            self._title(d, "Level 1" if s == "level1" else "Level 2")
            self._board(d, magenta=(s == "level1" and "missing_texture" in self.bugs))
            self._button(d, "WIN", 1000, "win", width=220, x=200)
            self._button(d, "PAUSE", 1000, "goto:pause", width=220, x=520)
        elif s == "pause":
            self._title(d, "Paused")
            self._button(d, "RESUME", 600, "goto:level1")
            self._button(d, "QUIT", 760, "goto:menu")
        elif s == "win":
            self._title(d, "You Win!")
            self._label(d, "+50 coins", 400)
            self._button(d, "CONTINUE", 700, "goto:menu")
        elif s == "shop":
            self._title(d, "Shop")
            self._label(d, f"Coins: {self.coins}", 260)
            self._label(d, f"Gems: {self.gems}", 330)
            self._button(d, "BUY GEM", 600, "buy")
            self._button(d, "BACK", 1100, "goto:menu")
        elif s == "settings":
            self._title(d, "Settings")
            self._button(d, f"SOUND {'ON' if self.sound else 'OFF'}", 600, "sound")
            self._button(d, "BACK", 1100, "noop" if "softlock_settings" in self.bugs else "goto:menu")
        return img

    def _title(self, d: ImageDraw.ImageDraw, text: str) -> None:
        d.text((W // 2, 120), text, font=self.font, fill=(255, 255, 255), anchor="mm")

    def _label(self, d: ImageDraw.ImageDraw, text: str, y: int) -> None:
        d.text((W // 2, y), text, font=self.small, fill=(230, 230, 230), anchor="mm")

    def _button(self, d, label: str, y: int, action: str, width: int = 340, x: int = W // 2) -> None:
        box = (x - width // 2, y - 50, x + width // 2, y + 50)
        d.rounded_rectangle(box, 24, fill=BUTTON)
        d.text((x, y), label, font=self.font, fill=(25, 25, 25), anchor="mm")
        self.buttons.append(_Button(label, box, action))

    def _board(self, d: ImageDraw.ImageDraw, magenta: bool) -> None:
        size, gap, x0, y0 = 120, 16, (W - 4 * 120 - 3 * 16) // 2, 260
        for i, c in enumerate(self.tiles):
            r, k = divmod(i, 4)
            box = (x0 + k * (size + gap), y0 + r * (size + gap))
            box = (*box, box[0] + size, box[1] + size)
            color = (255, 0, 255) if magenta and i == 5 else TILE_COLORS[c]
            d.rounded_rectangle(box, 16, fill=color)
            self.buttons.append(_Button("", box, f"tile:{i}"))

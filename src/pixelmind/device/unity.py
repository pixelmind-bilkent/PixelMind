"""A Unity game with the PixelMind Bridge package inside (unity/PixelMindBridge).

No screenshots are needed to see the game: the Bridge reports the buttons and texts on screen, the game's own
counters (read by reflection) and the tile board. Input goes in through the game's Input System, like a finger.
Screenshots are still taken for the live view, frame change and the rendering oracle.

Two ways to run the game:
- in the Unity Editor (press Play): `app` is empty and "restart" reloads the first scene;
- as a desktop build: `app` is the .app / .exe, which this class starts, stops and restarts itself.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np

from .base import Device

log = logging.getLogger(__name__)


class BridgeError(ConnectionError):
    pass


def restore_data(folders: dict[str, str]) -> None:
    """Copy each clean save folder over the folder the game writes (Unity .meta files are left out)."""
    for clean, used in folders.items():
        src, dst = Path(clean).expanduser(), Path(used).expanduser()
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.meta"))
        else:
            log.warning("fresh_data: %s is not a folder, the game keeps its old save", src)


class UnityBridgeDevice(Device):
    def __init__(self, port: int = 8790, app: str | None = None, bugs: list[str] | None = None,
                 host: str = "127.0.0.1", timeout_s: float = 8.0, fresh_data: dict[str, str] | None = None):
        self.host, self.port, self.timeout_s = host, port, timeout_s
        self.app = app
        self.bugs = bugs or []
        self.fresh_data = fresh_data or {}
        self.restored = False  # the clean save goes in once per run, not at every restart
        self.proc: subprocess.Popen | None = None
        self.sock: socket.socket | None = None
        self.buf = b""
        self.last_frame = np.zeros((960, 540, 3), np.uint8)
        self.snapshot: dict = {}  # last ui/state/board reply, for perception
        self.frozen = False
        self.stall_ms: float | None = None  # longest stall the Bridge reported since stalled_seconds() was read

    # ---- protocol -------------------------------------------------------------------------------------------

    def call(self, line: str, timeout_s: float | None = None) -> dict:
        """Send one command, return its JSON reply. Reconnects once if the game was restarted."""
        for attempt in (1, 2):
            try:
                if self.sock is None:
                    self.sock = socket.create_connection((self.host, self.port), timeout=2.0)
                    self.buf = b""
                self.sock.settimeout(timeout_s or self.timeout_s)
                self.sock.sendall(line.encode() + b"\n")
                while b"\n" not in self.buf:
                    chunk = self.sock.recv(1 << 20)
                    if not chunk:
                        raise BridgeError("the game closed the connection")
                    self.buf += chunk
                raw, self.buf = self.buf.split(b"\n", 1)
                return json.loads(raw)
            except (OSError, ValueError) as e:
                self._drop()
                if attempt == 2:
                    raise BridgeError(f"PixelMind Bridge not reachable on port {self.port}: {e}") from e
        raise AssertionError("unreachable")

    def _drop(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock, self.buf = None, b""

    def ping(self) -> dict | None:
        try:
            reply = self.call("ping", timeout_s=2.0)
        except BridgeError:
            return None
        stalled = reply.get("stalled_ms")  # the Bridge forgets a stall once it has told us: keep the longest
        if isinstance(stalled, (int, float)):
            self.stall_ms = max(self.stall_ms or 0.0, float(stalled))
        return reply

    def stalled_seconds(self) -> float | None:
        """The Bridge measures the gap between two frames inside the game, so a short freeze between two of our
        looks is not missed. An older Bridge does not send it."""
        self.ping()
        stalled, self.stall_ms = self.stall_ms, None
        return stalled / 1000.0 if stalled is not None else None

    def frame_counter(self) -> int | None:
        """The Bridge answers `ping` from its own thread: the frame number stops when the main thread hangs."""
        reply = self.ping()
        frame = reply.get("frame") if reply else None
        return int(frame) if isinstance(frame, (int, float)) else None

    def wait_for_board(self, seconds: float, every: float = 0.15) -> None:
        """Wait until the board takes a move again, at most `seconds`. The game says when its tiles stopped
        falling, so a short cascade does not cost a whole wait. With no board on screen, a popup over it or a
        freeze this waits the whole time, as a plain wait does."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            time.sleep(min(every, left))
            try:
                reply = self.call("board")
            except BridgeError:
                continue
            if reply.get("ok") and (reply.get("board") or {}).get("accepts_input"):
                return

    # ---- what is on screen ----------------------------------------------------------------------------------

    def observe(self) -> dict:
        """ui + state + board in one go. During a freeze the main thread cannot answer: keep the last view."""
        out = {}
        for cmd in ("ui", "state", "board"):
            try:
                reply = self.call(cmd)
            except BridgeError:
                return self.snapshot
            if not reply.get("ok"):
                self.frozen = reply.get("code") == "frozen"
                return self.snapshot
            out[cmd] = reply
        self.frozen = False
        self.snapshot = out
        return out

    def screenshot(self) -> np.ndarray:
        try:
            reply = self.call("shot")
        except BridgeError:
            return self.last_frame
        if reply.get("ok"):
            img = cv2.imdecode(np.frombuffer(base64.b64decode(reply["jpg"]), np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                self.last_frame = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        return self.last_frame

    # ---- input ----------------------------------------------------------------------------------------------

    def _input(self, line: str) -> None:
        try:
            reply = self.call(line)
            if not reply.get("ok"):
                log.info("bridge refused %r: %s", line, reply.get("error"))
        except BridgeError as e:
            log.info("input lost: %s", e)

    def tap(self, x: int, y: int) -> None:
        self._input(f"tap {x} {y}")

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_s: float = 0.3) -> None:
        self._input(f"swipe {x1} {y1} {x2} {y2}")

    def back(self) -> None:
        self._input("back")

    def type_text(self, text: str) -> None:
        log.info("type_text is not supported by the bridge yet")

    def read_new_logs(self) -> list[str]:
        try:
            reply = self.call("logs", timeout_s=2.0)
        except BridgeError:
            return []
        return list(reply.get("logs", []))

    # ---- app lifecycle --------------------------------------------------------------------------------------

    def _binary(self) -> list[str]:
        p = Path(self.app).expanduser()
        if not p.exists():
            # One profile for every laptop: it names the macOS build, a Windows or Linux build sits next to it.
            p = next((q for q in (p.with_suffix(".exe"), p.with_suffix(".x86_64")) if q.exists()), p)
        if p.suffix == ".app":  # macOS bundle: run the executable inside so we own the process
            exe = next((p / "Contents" / "MacOS").iterdir())
            return [str(exe)]
        return [str(p)]

    def start_app(self) -> None:
        if self.app:
            if not self.restored:  # the first start of this run: same save as every other run
                restore_data(self.fresh_data)
                self.restored = True
            # Not at a restart: stop_app() clears self.proc, and restoring there threw away every level the agent
            # had won (Gem-Match3 writes the level to its save as soon as it is won), so it never reached level 2.
            if self.proc is None or self.proc.poll() is not None:
                env = dict(os.environ, PIXELMIND_BRIDGE_PORT=str(self.port), PIXELMIND_BUGS=",".join(self.bugs))
                self.proc = subprocess.Popen(
                    [*self._binary(), "-screen-fullscreen", "0", "-screen-width", "540", "-screen-height", "960"],
                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._wait_ready(60)
        else:
            if self.ping() is None:
                raise BridgeError("Unity game not reachable: open the project in Unity and press Play")
            self._input("restart")  # every run starts from the first scene
            self._wait_ready(20)

    def _wait_ready(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.ping() is not None:
                time.sleep(1.0)  # let the scene finish loading
                self.ping()
                self.stall_ms = None  # loading the first scene is not a freeze
                return
            time.sleep(0.5)
        raise BridgeError(f"the game did not open the bridge port {self.port} in {seconds:.0f} s")

    def stop_app(self) -> None:
        self._drop()
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def restart_app(self) -> None:
        if self.app:
            self.stop_app()
            self.start_app()
        else:
            self._input("restart")
            self._wait_ready(20)

    def clean_restart(self) -> None:
        """Restart from the clean save (device.fresh_data). For test cases: each one must start from the same
        state, not from the levels an earlier case or agent run won."""
        if self.app:
            self.stop_app()
            restore_data(self.fresh_data)
            self.start_app()
        else:
            self.restart_app()  # the editor keeps its save in memory; nothing to copy while it runs

    def is_app_running(self) -> bool:
        if self.proc is not None and self.proc.poll() is not None:
            return False
        return self.ping() is not None or self.frozen  # a frozen game still answers ping; a dead one does not

    def close(self) -> None:
        if self.app:
            self.stop_app()
        else:
            self._drop()

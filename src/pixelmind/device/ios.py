"""iPhone controller over WebDriverAgent (WDA), the XCTest server Appium uses (BSD-3).

WDA runs on the phone (built once with Xcode, see docs/ios-setup.md) and listens on port 8100;
`iproxy 8100 8100` forwards it over USB. We talk to it with plain HTTP (W3C WebDriver + WDA routes).

Screenshots come in pixels, taps go in points: scale = screenshot width / window width in points.
iOS has no Back key: back() is the left-edge swipe UIKit uses for "back"; in a Unity game it usually
does nothing, which the agent learns like any other unresponsive input.
"""

from __future__ import annotations

import base64
import io

import httpx
import numpy as np
from PIL import Image

from .base import Device

FOREGROUND, NOT_RUNNING = 4, 1  # XCUIApplicationState values returned by /wda/apps/state


class IOSDevice(Device):
    def __init__(self, bundle_id: str, wda_url: str = "http://127.0.0.1:8100", transport=None):
        self.bundle_id = bundle_id
        self.http = httpx.Client(base_url=wda_url.rstrip("/"), timeout=30, transport=transport)
        try:
            self.http.get("/status").raise_for_status()
        except httpx.HTTPError as e:
            raise RuntimeError(
                f"Cannot reach WebDriverAgent at {wda_url}. Start it on the iPhone (scripts/ios_wda.sh) "
                "and keep the phone unlocked."
            ) from e
        self._new_session()
        size = self._get("/window/size")
        self.points = (size["width"], size["height"])
        self.scale = 1.0

    # ---- WDA plumbing ----------------------------------------------------------------------------
    def _url(self, path: str, session: bool) -> str:
        return f"/session/{self.sid}{path}" if session else path

    def _new_session(self) -> None:
        r = self._post("/session", {"capabilities": {"alwaysMatch": {}}}, session=False)
        self.sid = r.get("sessionId") or r["value"]["sessionId"]

    def _send(self, method: str, path: str, session: bool, body: dict | None = None) -> httpx.Response:
        r = self.http.request(method, self._url(path, session), json=body if method == "POST" else None)
        if r.status_code == 404 and session:
            # WDA keeps one session: another client (a second tool, a WDA restart) replaced ours.
            # Open a new one and retry once instead of ending the run.
            self._new_session()
            r = self.http.request(method, self._url(path, session), json=body if method == "POST" else None)
        r.raise_for_status()
        return r

    def _post(self, path: str, body: dict | None = None, session: bool = True):
        data = self._send("POST", path, session, body or {}).json()
        return data if path == "/session" else data.get("value")

    def _get(self, path: str, session: bool = True):
        return self._send("GET", path, session).json().get("value")

    def _pointer(self, steps: list[dict]) -> None:
        self._post("/actions", {"actions": [{
            "type": "pointer", "id": "finger", "parameters": {"pointerType": "touch"}, "actions": steps}]})

    def _pt(self, x: int, y: int) -> tuple[int, int]:
        return round(x / self.scale), round(y / self.scale)

    # ---- Device ----------------------------------------------------------------------------------
    def screenshot(self) -> np.ndarray:
        png = base64.b64decode(self._get("/screenshot", session=False))
        img = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
        self.scale = img.shape[1] / self.points[0]
        return img

    def tap(self, x: int, y: int) -> None:
        px, py = self._pt(x, y)
        self._pointer([{"type": "pointerMove", "duration": 0, "x": px, "y": py},
                       {"type": "pointerDown", "button": 0}, {"type": "pause", "duration": 60},
                       {"type": "pointerUp", "button": 0}])

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_s: float = 0.3) -> None:
        (a, b), (c, d) = self._pt(x1, y1), self._pt(x2, y2)
        self._pointer([{"type": "pointerMove", "duration": 0, "x": a, "y": b},
                       {"type": "pointerDown", "button": 0},
                       {"type": "pointerMove", "duration": int(duration_s * 1000), "x": c, "y": d},
                       {"type": "pointerUp", "button": 0}])

    def back(self) -> None:
        w, h = self.points
        self._pointer([{"type": "pointerMove", "duration": 0, "x": 2, "y": h // 2},
                       {"type": "pointerDown", "button": 0},
                       {"type": "pointerMove", "duration": 250, "x": int(w * 0.7), "y": h // 2},
                       {"type": "pointerUp", "button": 0}])

    def type_text(self, text: str) -> None:
        self._post("/wda/keys", {"value": list(text)})

    def start_app(self) -> None:
        self._post("/wda/apps/launch", {"bundleId": self.bundle_id})

    def stop_app(self) -> None:
        self._post("/wda/apps/terminate", {"bundleId": self.bundle_id})

    def _state(self) -> int:
        return int(self._post("/wda/apps/state", {"bundleId": self.bundle_id}))

    def is_app_running(self) -> bool:
        return self._state() != NOT_RUNNING

    def in_app(self) -> bool:
        return self._state() == FOREGROUND

    def foreground(self) -> str:
        try:
            return self._get("/wda/activeAppInfo", session=False).get("bundleId", "")
        except httpx.HTTPError:
            return ""

    def read_new_logs(self) -> list[str]:
        # No logcat on iOS. A crash shows up as the app process being gone (CrashOracle handles it).
        return []

    def close(self) -> None:
        try:
            self.http.delete(f"/session/{self.sid}")
        finally:
            self.http.close()

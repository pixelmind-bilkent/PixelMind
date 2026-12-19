"""IOSDevice against a stand-in WebDriverAgent: pixels -> points, app state, W3C tap actions."""

import base64
import io
import json

import httpx
import numpy as np
from PIL import Image

from pixelmind.device.ios import IOSDevice


def fake_wda(calls):
    png = io.BytesIO()
    Image.fromarray(np.zeros((2532, 1170, 3), np.uint8)).save(png, "PNG")  # iPhone 13: 3x pixels
    shot = base64.b64encode(png.getvalue()).decode()
    states = {"com.dreamgames.royalmatch": 4}

    def handle(req: httpx.Request) -> httpx.Response:
        path, body = req.url.path, json.loads(req.content or b"{}")
        calls.append((req.method, path, body))
        value = {
            "/status": {"ready": True},
            "/session/S/window/size": {"width": 390, "height": 844},
            "/screenshot": shot,
            "/session/S/wda/apps/state": states.get(body.get("bundleId"), 1),
        }.get(path)
        if path == "/session":
            return httpx.Response(200, json={"sessionId": "S", "value": {"sessionId": "S"}})
        return httpx.Response(200, json={"value": value})

    return httpx.MockTransport(handle)


def test_ios_device_taps_in_points_and_reads_app_state():
    calls = []
    dev = IOSDevice("com.dreamgames.royalmatch", transport=fake_wda(calls))
    assert dev.screenshot().shape == (2532, 1170, 3)
    dev.tap(585, 1266)  # screen centre in pixels
    actions = calls[-1][2]["actions"][0]["actions"]
    assert calls[-1][1] == "/session/S/actions" and (actions[0]["x"], actions[0]["y"]) == (195, 422)
    assert dev.in_app() and dev.is_app_running()
    assert dev.read_new_logs() == []

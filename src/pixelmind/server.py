"""Local web console: start a test, watch the agent play live, browse past runs.

    pixelmind ui      -> http://127.0.0.1:8765

One test runs at a time, in a background thread. The page polls /api/live a few times a second.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import explain
from .config import Profile
from .report_html import short_title
from .screen_names import screen_name

WEB = Path(__file__).parent / "web"
PROFILES = Path("profiles")
RUNS = Path("runs")
MAX_COUNTERS = 40  # the Bridge reflects hundreds of numbers: the page shows the ones that moved last


def _short_path(path: str) -> str:
    """'Canvas/Main Menu/Top Bar/Coin Button' -> 'Top Bar/Coin Button': enough to tell two buttons apart."""
    return "/".join(path.split("/")[-2:])


def _cell_at(x: float, y: float, positions: list, cols: int, reach: float) -> list[int] | None:
    """The board cell whose centre is nearest to a screen point, as [row, col], or None if none is close."""
    if not positions:
        return None
    i = min(range(len(positions)), key=lambda k: (positions[k][0] - x) ** 2 + (positions[k][1] - y) ** 2)
    if (positions[i][0] - x) ** 2 + (positions[i][1] - y) ** 2 > reach**2:
        return None
    return [i // cols, i % cols]


def bridge_summary(state, action=None) -> dict | None:
    """What the game itself reported for this step (PixelMind Bridge), in the shape the page draws.

    None for devices without the Bridge: the page then hides the panel. The swap the agent chose is marked on
    the board, so a viewer sees the move in the game's own data and not only as a line on the screenshot.
    """
    snap = getattr(state, "bridge", None)
    if not snap:
        return None
    ui = snap.get("ui", {})
    out = {
        "scene": ui.get("scene"),
        "screens": [s.rsplit("/", 1)[-1] for s in ui.get("screens", [])],
        "elements": [{"label": e.get("label") or "", "path": _short_path(e.get("path", "")),
                      "kind": e.get("kind", ""), "interactable": bool(e.get("interactable", True)),
                      "covered_by": _short_path(e["covered_by"]) if e.get("covered_by") else None}
                     for e in ui.get("elements", [])[:60]],
        "board": None,
    }
    b = (snap.get("board") or {}).get("board")
    if b and b.get("cells"):
        board = {"rows": b["rows"], "cols": b["cols"], "cells": b["cells"],
                 "accepts_input": bool(b.get("accepts_input", True)), "moves_left": b.get("moves_left", -1),
                 "swap": None}
        pos = b.get("positions") or []
        if action is not None and action.kind == "swipe" and len(pos) > 1:
            sx, sy = getattr(state, "bridge_scale", (1.0, 1.0))
            pitch = abs(pos[1][0] - pos[0][0]) or abs(pos[-1][1] - pos[0][1]) or 1.0
            ends = [_cell_at(x / sx, y / sy, pos, b["cols"], 0.6 * pitch)
                    for x, y in ((action.x, action.y), (action.x2, action.y2))]
            if all(ends):
                board["swap"] = ends
        out["board"] = board
    return out


class Live:
    """What the page needs to draw the current moment. Written by the agent thread, read by requests."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reset(None)

    def reset(self, profile: Profile | None, file: str | None = None):
        self.running = profile is not None
        self.profile_file = file
        self.profile = profile.name if profile else None
        self.strategy = profile.decision.strategy if profile else None
        self.threshold = profile.decision.confidence_threshold if profile else None  # Jev asks Qwen-VL below it
        self.frame_jpeg: bytes | None = None
        self.frame_id = 0
        # A Unity game can show itself live: the Bridge takes a second connection next to the agent's.
        self.stream_port = profile.device.bridge_port if profile and profile.device.type == "unity" else None
        self.profile_obj = profile  # says which checks apply and which bugs we added ourselves
        self.event: dict = {}
        self.log: list[dict] = []
        self.findings: list[dict] = []
        self.run_dir: str | None = None
        self.error: str | None = None
        self.agent = None
        self.started = time.time()
        self.layers: dict[str, int] = {}  # decisions per layer so far
        self.counters: dict[str, float] = {}
        self.counter_moved: dict[str, int] = {}  # counter -> last step where its value changed
        self.screens: dict[str, dict] = {}  # the map: every screen seen in this run, in the order it was found
        self.edges: dict[tuple[str, str], int] = {}  # (from, to) -> how often the agent went that way
        self.names: set[str] = set()  # object names seen on them, to name the next one
        self.at: str | None = None  # the screen of the last step, None after a restart

    def update(self, ev: dict) -> None:
        frame, state, d = ev["frame"], ev["state"], ev["decision"]
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (540, int(h * 540 / w)), interpolation=cv2.INTER_AREA)
        # The frame was a JPEG once already (Bridge, adb). A second low quality pass makes it look blurred.
        _, buf = cv2.imencode(".jpg", small[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 93])
        target = d.action.target if d else None
        info = {
            "step": ev["step"], "max_steps": ev["max_steps"], "mode": ev["mode"], "screens": ev["screens"],
            "bugs": ev["bugs"], "cost": ev["cost"], "escalation_rate": ev["escalation_rate"],
            "texts": state.texts[:8], "new_screen": state.is_new, "note": ev["note"], "aspect": f"{w} / {h}",
            "elements": [{"id": e.id, "label": e.label, "kind": e.kind, "target": e.id == target,
                          "box": [e.box[0] / w, e.box[1] / h, e.box[2] / w, e.box[3] / h]} for e in state.elements],
            "action": None, "bridge": bridge_summary(state, d.action if d else None),
        }
        if self.profile_obj is not None:
            oracles = [o.name for o in getattr(self.agent, "oracles", [])] or [c[0] for c in explain.CHECKS]
            # A bug that is still on the screen fails its check at every step, not only when it is first found.
            info["checks"] = explain.checks(oracles, ev.get("observed", ev["new_findings"]), self.profile_obj.invariants,
                                            d.action if d else None)
        for name, value in state.counters.items():
            if name in self.counters and self.counters[name] != value:
                self.counter_moved[name] = ev["step"]
        self.counters = dict(state.counters)
        order = sorted(self.counters, key=lambda n: (-self.counter_moved.get(n, -1), n))[:MAX_COUNTERS]
        info["counters"] = [{"name": n, "value": self.counters[n], "moved": self.counter_moved.get(n) == ev["step"]}
                            for n in order]
        if d is not None:
            self.layers[d.layer] = self.layers.get(d.layer, 0) + 1
        info["layers"] = dict(self.layers)
        if d is not None:
            a = d.action
            info["action"] = {
                "text": a.describe(), "kind": a.kind, "layer": d.layer, "confidence": d.confidence,
                "fast_confidence": d.fast_confidence, "reason": d.reason, "cost": d.cost_usd,
                "intent": explain.intent(d.layer, d.reason, ev.get("choices")),
                "latency": d.latency_s, "point": [a.x / w, a.y / h] if a.kind == "tap" else None,
            }
        with self.lock:
            self.frame_jpeg, self.frame_id, self.event, self.run_dir = buf.tobytes(), self.frame_id + 1, info, ev["run_dir"]
            line = {"step": ev["step"], "text": info["action"]["text"] if d else ev["note"],
                    "layer": d.layer if d else "system", "p": d.confidence if d and d.layer == "fast" else None,
                    "new_screen": state.is_new,
                    "why": explain.intent(d.layer, d.reason, ev.get("choices")) if d else ""}
            self.log = (self.log + [line])[-300:]
            sig = state.signature
            name = "" if sig in self.screens else screen_name(state, self.names)
            self.visit(sig, name, ev["step"], len(ev["new_findings"]), restarted=d is None)
            for f in ev["new_findings"]:
                self.findings.append({"title": f.title, "short": explain.headline(f) or short_title(f.title),
                                      "severity": f.severity, "oracle": f.oracle,
                                      "detail": f.detail, "step": f.step, "repro": f.repro_steps,
                                      "clip": f.video, "needs_review": f.needs_review,
                                      "why": explain.reason(f), "origin": explain.origin(f, self.profile_obj),
                                      "seen": 1})
            for f in ev.get("observed", []):  # the same bug again: its card counts up
                for card in self.findings:
                    if card["step"] == f.step and card["title"] == f.title and f.occurrences > card["seen"]:
                        card["seen"], card["last"] = f.occurrences, ev["step"]

    def visit(self, sig: str, name: str, step: int, bugs: int, restarted: bool) -> None:
        if sig not in self.screens:
            name = name or f"Screen {len(self.screens) + 1}"
            same = sum(s["name"].split(" #")[0] == name for s in self.screens.values())
            self.screens[sig] = {"id": sig, "name": f"{name} #{same + 1}" if same else name, "visits": 0, "bugs": 0}
        self.screens[sig]["visits"] += 1
        self.screens[sig]["bugs"] += bugs
        self.screens[sig]["step"] = step  # its picture on the map is the frame of the last visit
        if self.at is not None and self.at != sig:
            self.edges[self.at, sig] = self.edges.get((self.at, sig), 0) + 1
        self.at = None if restarted else sig  # a restart is not a way from one screen to another

    def map(self) -> dict:
        return {"screens": [dict(s) for s in self.screens.values()], "at": self.at,
                "edges": [[a, b, n] for (a, b), n in self.edges.items()]}

    def snapshot(self) -> dict:
        with self.lock:
            return {"running": self.running, "profile": self.profile, "profile_file": self.profile_file,
                    "strategy": self.strategy, "stream": self.running and self.stream_port is not None,
                    "threshold": self.threshold,
                    "frame_id": self.frame_id, "event": self.event, "log": self.log[-60:],
                    "map": self.map(),
                    "findings": self.findings, "run": _run_id(self.run_dir), "error": self.error,
                    "elapsed": time.time() - self.started}


def _run_id(run_dir: str | None) -> str | None:
    return str(Path(run_dir).relative_to(RUNS)) if run_dir else None


live = Live()
app = FastAPI(title="PixelMind")


class StartRequest(BaseModel):
    profile: str
    strategy: str | None = None


@app.get("/")
def index():
    # always ask again: after a `git pull` the browser showed the old page from its cache
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/options")
def options():
    profiles = []
    for f in sorted(PROFILES.glob("*.yaml")):
        try:
            p = Profile.load(f)
        except Exception:  # noqa: BLE001, S112 - a broken profile should not break the page
            continue
        target = p.title or p.device.package or "Android app"
        profiles.append({"file": f.name, "name": p.name, "target": target, "device": p.device.type,
                         "steps": p.budget.max_steps, "strategy": p.decision.strategy, "bugs": p.device.bugs,
                         "problem": _unity_problem(p)})
    devices = []
    try:
        import adbutils

        devices = [{"serial": d.serial, "model": d.prop.model} for d in adbutils.adb.device_list()]
    except Exception:  # noqa: BLE001, S110 - no adb server / no device is normal
        pass
    return {"profiles": profiles, "devices": devices, "has_key": bool(os.environ.get("OPENROUTER_API_KEY"))}


def _unity_problem(profile: Profile) -> str | None:
    """Why a Unity profile cannot start right now, in words for the page. None = ready (or not a Unity profile)."""
    if profile.device.type != "unity":
        return None
    if profile.device.app:
        if not Path(profile.device.app).expanduser().exists():
            return (f"Game build not found at {profile.device.app}. Build the test game first "
                    "(scripts/setup_gemmatch3.sh), then try again.")
        return None
    import socket

    try:
        socket.create_connection(("127.0.0.1", profile.device.bridge_port), timeout=0.5).close()
    except OSError:
        return ("Unity game not reachable. Open the project in Unity and press Play "
                "(the PixelMind Bridge package must be installed), then try again.")
    return None


@app.post("/api/runs")
def start(req: StartRequest):
    if live.running:
        raise HTTPException(409, "A test is already running. Stop it first.")
    path = PROFILES / Path(req.profile).name
    if not path.exists():
        raise HTTPException(404, f"No profile named {req.profile}")
    profile = Profile.load(path)
    if req.strategy:
        profile.decision.strategy = req.strategy
    if profile.decision.strategy in ("hierarchical", "fast_only", "vlm_every_step") and not os.environ.get(
        "OPENROUTER_API_KEY"
    ):
        profile.decision.strategy = "heuristic"
    if profile.device.type == "android":
        import adbutils

        try:
            phones = adbutils.adb.device_list()
        except Exception:  # noqa: BLE001 - adb server not running / not installed
            phones = []
        if not phones:
            raise HTTPException(400, "No Android phone found. Plug it in, turn on USB debugging and "
                                     "tap Allow on the phone, then try again.")
    if profile.device.type == "ios":
        import httpx

        try:
            httpx.get(f"{profile.device.wda_url}/status", timeout=3).raise_for_status()
        except httpx.HTTPError:
            raise HTTPException(400, "iPhone not reachable. Start WebDriverAgent with scripts/ios_wda.sh, "
                                     "keep the phone unlocked, then try again.") from None
    problem = _unity_problem(profile)
    if problem:
        raise HTTPException(400, problem)
    live.reset(profile, path.name)

    def work():
        from .agent import Agent

        try:
            agent = Agent(profile, on_step=live.update)
            live.agent = agent
            agent.run()
            if agent.error and profile.device.type == "unity":
                live.error = ("Lost the connection to the game. The report so far is saved. "
                              "Check that the game is still open and start a new test.")
            elif agent.error:
                live.error = ("Lost the connection to the phone. The report so far is saved. "
                              "Check the cable, unlock the phone and start a new test.")
        except Exception as e:  # noqa: BLE001 - show it on the page instead of killing the thread silently
            live.error = f"The test stopped: {e or type(e).__name__}"
            import traceback

            traceback.print_exc()  # the console's terminal keeps the full stack for debugging
        finally:
            live.running = False

    threading.Thread(target=work, daemon=True).start()
    return {"ok": True, "strategy": profile.decision.strategy}


@app.post("/api/stop")
def stop():
    if live.agent is not None:
        live.agent.stop_requested = True
    return {"ok": True}


@app.get("/api/live")
def live_state():
    return live.snapshot()


@app.get("/api/live/frame.jpg")
def live_frame():
    if live.frame_jpeg is None:
        raise HTTPException(404)
    return Response(live.frame_jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


STREAM_FPS = 30


def _bridge_frames(port: int):
    """JPEG frames of the running game, asked from the Bridge on a connection of our own. The agent keeps its
    connection, so the picture moves between two steps too. A frozen or restarting game gives no frame for a
    while: we wait and connect again, and stop when the test stops."""
    sock, buf = None, b""
    try:
        while live.running and live.stream_port == port:
            began = time.time()
            try:
                if sock is None:
                    sock, buf = socket.create_connection(("127.0.0.1", port), timeout=2.0), b""
                    sock.settimeout(8.0)
                sock.sendall(b"shot\n")
                while b"\n" not in buf:
                    chunk = sock.recv(1 << 20)
                    if not chunk:
                        raise OSError("the game closed the connection")
                    buf += chunk
                raw, buf = buf.split(b"\n", 1)
                jpg = json.loads(raw).get("jpg")
            except (OSError, ValueError):
                if sock is not None:
                    sock.close()
                sock, jpg = None, None
                time.sleep(0.3)
            if jpg:
                yield base64.b64decode(jpg)
            time.sleep(max(0.0, 1 / STREAM_FPS - (time.time() - began)))
    finally:
        if sock is not None:
            sock.close()


@app.get("/api/live/stream")
def live_stream():
    """The game as a moving picture (MJPEG), for the screen of the test bench."""
    port = live.stream_port
    if not live.running or port is None:
        raise HTTPException(404)

    def parts():
        for jpg in _bridge_frames(port):
            yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpg)).encode()
                   + b"\r\n\r\n" + jpg + b"\r\n")

    return StreamingResponse(parts(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})


@app.get("/api/runs")
def runs():
    out = []
    for s in sorted(RUNS.glob("*/summary.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:40]:
        summary = json.loads(s.read_text())
        out.append({"id": s.parent.name, "profile": summary["profile"], "strategy": summary["strategy"],
                    "bugs": summary["findings"], "steps": summary["steps"], "screens": summary["screens"],
                    "cost": summary["cost_usd"]["total"], "escalation_rate": summary["escalation_rate"],
                    "when": s.stat().st_mtime})
    return out


@app.get("/api/runs/{run_id}")
def past_run(run_id: str):
    """A finished test in the shape of /api/live, so the page shows it exactly as it showed the live one."""
    d = RUNS / Path(run_id).name
    if not (d / "summary.json").exists():
        raise HTTPException(404, "This test is not in the runs folder any more.")
    summary = json.loads((d / "summary.json").read_text())
    findings = json.loads((d / "findings.json").read_text())
    rows = [json.loads(line) for line in (d / "actions.jsonl").read_text().splitlines() if line]
    seen, log = Live(), []
    try:  # the profile says which of the bugs we added; a run of a profile that is gone shows none of that
        profile = Profile.load(PROFILES / f"{summary['profile']}.yaml")
    except Exception:  # noqa: BLE001 - any unreadable profile
        profile = None
    for r in rows:
        # Runs from before 22 Dec 2026 have no screen names in the file: a text on the screen has to do.
        name = r.get("name") or screen_name(SimpleNamespace(texts=r["texts"]), set())
        seen.visit(r["screen"], name, r["step"], sum(f["step"] == r["step"] for f in findings), "layer" not in r)
        layer = r.get("layer", "system")
        if layer != "system":
            seen.layers[layer] = seen.layers.get(layer, 0) + 1
        log.append({"step": r["step"], "text": r.get("action") or r["note"], "layer": layer,
                    "p": r["confidence"] if layer == "fast" else None, "new_screen": r["new_screen"],
                    "why": explain.intent(layer, r.get("reason", ""))})
    event = {"step": rows[-1]["step"] if rows else 0, "max_steps": summary["steps"], "screens": summary["screens"],
             "cost": summary["cost_usd"]["total"], "escalation_rate": summary["escalation_rate"],
             "elements": [], "action": None, "note": "", "bridge": None, "layers": seen.layers}
    return {"running": False, "profile": summary["profile"], "profile_file": None, "strategy": summary["strategy"],
            "frame_id": 1, "event": event, "log": log, "map": seen.map(), "run": d.name, "error": None,
            "elapsed": summary["duration_s"], "when": (d / "summary.json").stat().st_mtime,
            "threshold": summary.get("threshold"),
            "findings": [{"title": f["title"], "short": explain.headline(f) or short_title(f["title"]),
                          "severity": f["severity"],
                          "oracle": f["oracle"], "detail": f["detail"], "step": f["step"], "repro": f["repro_steps"],
                          "clip": f["video"], "needs_review": f["needs_review"],
                          "why": explain.reason(f), "origin": explain.origin(f, profile),
                          "seen": f["occurrences"]} for f in findings]}


RUNS.mkdir(exist_ok=True)
app.mount("/runs", StaticFiles(directory=RUNS), name="runs")
app.mount("/static", StaticFiles(directory=WEB), name="static")

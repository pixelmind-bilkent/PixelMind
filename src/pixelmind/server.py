"""Local web console: start a test, watch the agent play live, browse past runs.

    pixelmind ui      -> http://127.0.0.1:8765

One test runs at a time, in a background thread. The page polls /api/live a few times a second.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import cv2
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import Profile

WEB = Path(__file__).parent / "web"
PROFILES = Path("profiles")
RUNS = Path("runs")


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
        self.frame_jpeg: bytes | None = None
        self.frame_id = 0
        self.event: dict = {}
        self.log: list[dict] = []
        self.findings: list[dict] = []
        self.run_dir: str | None = None
        self.error: str | None = None
        self.agent = None
        self.started = time.time()

    def update(self, ev: dict) -> None:
        frame, state, d = ev["frame"], ev["state"], ev["decision"]
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (540, int(h * 540 / w)), interpolation=cv2.INTER_AREA)
        _, buf = cv2.imencode(".jpg", small[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 82])
        target = d.action.target if d else None
        info = {
            "step": ev["step"], "max_steps": ev["max_steps"], "mode": ev["mode"], "screens": ev["screens"],
            "bugs": ev["bugs"], "cost": ev["cost"], "escalation_rate": ev["escalation_rate"],
            "texts": state.texts[:8], "new_screen": state.is_new, "note": ev["note"], "aspect": f"{w} / {h}",
            "elements": [{"id": e.id, "label": e.label, "kind": e.kind, "target": e.id == target,
                          "box": [e.box[0] / w, e.box[1] / h, e.box[2] / w, e.box[3] / h]} for e in state.elements],
            "action": None,
        }
        if d is not None:
            a = d.action
            info["action"] = {
                "text": a.describe(), "kind": a.kind, "layer": d.layer, "confidence": d.confidence,
                "fast_confidence": d.fast_confidence, "reason": d.reason, "cost": d.cost_usd,
                "latency": d.latency_s, "point": [a.x / w, a.y / h] if a.kind == "tap" else None,
            }
        with self.lock:
            self.frame_jpeg, self.frame_id, self.event, self.run_dir = buf.tobytes(), self.frame_id + 1, info, ev["run_dir"]
            line = {"step": ev["step"], "text": info["action"]["text"] if d else ev["note"],
                    "layer": d.layer if d else "system", "p": d.confidence if d and d.layer == "fast" else None,
                    "new_screen": state.is_new}
            self.log = (self.log + [line])[-300:]
            for f in ev["new_findings"]:
                self.findings.append({"title": f.title, "severity": f.severity, "oracle": f.oracle,
                                      "detail": f.detail, "step": f.step, "repro": f.repro_steps,
                                      "clip": f.video, "needs_review": f.needs_review})

    def snapshot(self) -> dict:
        with self.lock:
            return {"running": self.running, "profile": self.profile, "profile_file": self.profile_file,
                    "strategy": self.strategy,
                    "frame_id": self.frame_id, "event": self.event, "log": self.log[-60:],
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
    return FileResponse(WEB / "index.html")


@app.get("/api/options")
def options():
    profiles = []
    for f in sorted(PROFILES.glob("*.yaml")):
        try:
            p = Profile.load(f)
        except Exception:  # noqa: BLE001, S112 - a broken profile should not break the page
            continue
        target = p.title or ("Built-in sample game" if p.device.type == "fake" else (p.device.package or "Android app"))
        profiles.append({"file": f.name, "name": p.name, "target": target, "device": p.device.type,
                         "steps": p.budget.max_steps, "strategy": p.decision.strategy, "bugs": p.device.bugs})
    devices = []
    try:
        import adbutils

        devices = [{"serial": d.serial, "model": d.prop.model} for d in adbutils.adb.device_list()]
    except Exception:  # noqa: BLE001, S110 - no adb server / no device is normal
        pass
    return {"profiles": profiles, "devices": devices, "has_key": bool(os.environ.get("OPENROUTER_API_KEY"))}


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
    if profile.device.type == "unity" and not profile.device.app:
        import socket

        try:
            socket.create_connection(("127.0.0.1", profile.device.bridge_port), timeout=2).close()
        except OSError:
            raise HTTPException(400, "Unity game not reachable. Open the project in Unity and press Play "
                                     "(the PixelMind Bridge package must be installed), then try again.") from None
    live.reset(profile, path.name)

    def work():
        from .agent import Agent

        try:
            agent = Agent(profile, on_step=live.update)
            live.agent = agent
            agent.run()
            if agent.error:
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
def run_detail(run_id: str):
    d = RUNS / Path(run_id).name
    if not (d / "summary.json").exists():
        raise HTTPException(404)
    findings = json.loads((d / "findings.json").read_text())
    return {"summary": json.loads((d / "summary.json").read_text()),
            "findings": [{"title": f["title"], "severity": f["severity"], "oracle": f["oracle"],
                          "detail": f["detail"], "step": f["step"], "repro": f["repro_steps"],
                          "clip": f["video"], "needs_review": f["needs_review"]} for f in findings]}


RUNS.mkdir(exist_ok=True)
app.mount("/runs", StaticFiles(directory=RUNS), name="runs")
app.mount("/static", StaticFiles(directory=WEB), name="static")

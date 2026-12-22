"""Run recording and reports (FR-19 .. FR-22, spec 2.2.2 reproducibility).

Every run gets a folder:
  runs/<profile>-<time>/
    actions.jsonl     one line per step: state signature, decision layer, action, confidence, cost
    findings.json     deduplicated findings with repro steps, video path and log excerpt
    findings/         one .mp4 clip and one .png per finding
    summary.json      coverage, escalation rate, cost split by layer, stop reason, seed, models
    report.md         human readable report
    report.html       visual report: findings with clips, discovered screens, step timeline
    junit.xml         for CI systems
"""

from __future__ import annotations

import json
import time
from collections import deque
from pathlib import Path
from xml.sax.saxutils import escape

import cv2
import numpy as np
from PIL import Image

from .screen_names import screen_name
from .types import Decision, Finding, ScreenState


class RunRecorder:
    def __init__(self, out_root: str, profile_name: str, clip_frames: int = 30):
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.dir = Path(out_root) / f"{profile_name}-{stamp}"
        (self.dir / "findings").mkdir(parents=True, exist_ok=True)
        (self.dir / "frames").mkdir(exist_ok=True)
        self._actions = (self.dir / "actions.jsonl").open("w")
        self.frames: deque[np.ndarray] = deque(maxlen=clip_frames)
        self.findings: dict[tuple, Finding] = {}
        self.rows: list[dict] = []  # for the HTML report
        self.screens: dict[str, dict] = {}  # signature -> first thumbnail + texts
        self._thumb = ""
        self._names: set[str] = set()  # object names seen so far, to name the next new screen

    def frame(self, rgb: np.ndarray) -> None:
        h, w = rgb.shape[:2]
        small = cv2.resize(rgb, (360, int(h * 360 / w)), interpolation=cv2.INTER_AREA)
        self.frames.append(small)
        self._thumb = f"frames/{len(self.rows):04d}.jpg"
        thumb = cv2.resize(small, (180, int(small.shape[0] / 2)), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(self.dir / self._thumb), thumb[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 70])

    def step(self, state: ScreenState, decision: Decision | None, mode: str, note: str = "") -> None:
        row = {"step": state.step, "mode": mode, "screen": state.signature, "new_screen": state.is_new,
               "texts": state.texts[:6], "note": note}
        if state.signature not in self.screens:
            row["name"] = screen_name(state, self._names)
        if decision is not None:
            row |= {"layer": decision.layer, "action": decision.action.describe(),
                    "confidence": round(decision.confidence, 3), "cost_usd": decision.cost_usd,
                    "latency_s": round(decision.latency_s, 3), "reason": decision.reason,
                    "fast_confidence": decision.fast_confidence}
        self._actions.write(json.dumps(row, ensure_ascii=False) + "\n")
        self._actions.flush()
        self.rows.append(row | {"thumb": self._thumb})
        self.screens.setdefault(state.signature, {"thumb": self._thumb, "texts": state.texts[:4], "step": state.step,
                                                    "name": row.get("name", "")})

    def add(self, finding: Finding, repro_steps: list[str]) -> bool:
        """Returns True if this is a new finding (duplicates in a run are merged, FR-20)."""
        if finding.key in self.findings:
            self.findings[finding.key].occurrences += 1
            return False
        n = len(self.findings) + 1
        finding.repro_steps = list(repro_steps)
        finding.video = self._write_clip(self.dir / "findings" / f"{n:02d}-{finding.oracle}.gif")
        if self.frames:
            cv2.imwrite(str(self.dir / "findings" / f"{n:02d}-{finding.oracle}.png"), self.frames[-1][:, :, ::-1])
        self.findings[finding.key] = finding
        return True

    def _write_clip(self, path: Path) -> str | None:
        if not self.frames:
            return None
        # GIF instead of mp4: plays in every browser, PR comment and markdown viewer without codecs
        shape = self.frames[-1].shape
        imgs = [Image.fromarray(f) for f in self.frames if f.shape == shape]
        imgs[0].save(path, save_all=True, append_images=imgs[1:], duration=500, loop=0)
        return str(path.relative_to(self.dir))

    def finish(self, summary: dict) -> None:
        self._actions.close()
        findings = [f.to_dict() for f in self.findings.values()]
        (self.dir / "findings.json").write_text(json.dumps(findings, indent=2, ensure_ascii=False))
        (self.dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
        (self.dir / "report.md").write_text(render_markdown(summary, list(self.findings.values())))
        (self.dir / "junit.xml").write_text(render_junit(summary, list(self.findings.values())))
        from .report_html import render_html

        html = render_html(summary, list(self.findings.values()), self.rows, self.screens)
        (self.dir / "report.html").write_text(html)


def _verdict(findings: list[Finding]) -> str:
    return "FAIL" if any(not f.needs_review for f in findings) else "PASS"


def render_markdown(summary: dict, findings: list[Finding]) -> str:
    cost = summary["cost_usd"]
    lines = [
        f"# PixelMind run: {summary['profile']}",
        "",
        f"- Result: **{_verdict(findings)}** ({len(findings)} findings)",
        f"- Stop reason: {summary['stop_reason']}",
        f"- Steps: {summary['steps']}, screens discovered: {summary['screens']}",
        f"- Escalation rate: {summary['escalation_rate']:.1%}, degraded steps: {summary['degraded_steps']}",
        f"- Model cost: ${cost['total']:.4f} (fast ${cost['fast']:.4f}, slow ${cost['slow']:.4f})",
        f"- Duration: {summary['duration_s']:.0f}s, seed: {summary['seed']}",
        "",
    ]
    for i, f in enumerate(findings, 1):
        review = " _(proposed by the VLM, needs human review)_" if f.needs_review else ""
        lines += [f"## {i}. [{f.severity}] {f.title}{review}", "", f.detail, "",
                  f"Oracle: `{f.oracle}` · step {f.step} · seen {f.occurrences}x · screen `{f.signature}`", ""]
        if f.repro_steps:
            lines += ["**Steps to reproduce**", ""] + [f"{j}. {s}" for j, s in enumerate(f.repro_steps, 1)] + [""]
        if f.video:
            lines += [f"Video: `{f.video}`", ""]
        if f.log_excerpt:
            lines += ["```", *f.log_excerpt[:10], "```", ""]
    return "\n".join(lines)


def render_junit(summary: dict, findings: list[Finding]) -> str:
    cases = []
    for f in findings:
        body = escape("\n".join([f.detail, "", *f.repro_steps]))
        tag = "skipped" if f.needs_review else "failure"
        cases.append(f'  <testcase classname="pixelmind.{f.oracle}" name="{escape(f.title, {chr(34): "&quot;"})}">'
                     f'<{tag} message="{escape(f.severity)}">{body}</{tag}></testcase>')
    if not findings:
        cases.append('  <testcase classname="pixelmind" name="no findings"/>')
    failures = sum(1 for f in findings if not f.needs_review)
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<testsuite name="pixelmind.{escape(summary["profile"])}" '
            f'tests="{max(len(findings), 1)}" failures="{failures}" time="{summary["duration_s"]:.1f}">\n'
            + "\n".join(cases) + "\n</testsuite>\n")

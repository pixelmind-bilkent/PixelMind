"""Run test cases through the PixelMind Bridge and write a pass/fail report (WP2, task 2.3).

Each case starts from the first scene (Bridge `restart`), records the game's state values, runs its steps, then
checks `expect` against the values before the first step. A case also fails when the game logs a CRASH or
freezes, whatever its expectations say: that is the bug the code-derived case was meant to find.

Run folder: runs/testcases-<time>/ with results.json, report.md and junit.xml (same CI shape as agent runs).
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

from ..perception.bridge import counter_name
from .schema import _swipe_arg

log = logging.getLogger(__name__)


class StepFailed(Exception):
    pass


class Blocked(StepFailed):
    """The case could not start: its first button is not on the first screen. A broken test, not a game bug."""


@dataclass
class CaseResult:
    id: str
    title: str
    status: str = "pass"  # pass | fail | blocked (could not start) | error
    reason: str = ""
    steps: list[str] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    duration_s: float = 0.0
    # Every value the game reported, at the start (first settled value per key) and after the last step. Used by
    # testgen/reference.py to take the expectations from a clean build; not written to results.json.
    before: dict = field(default_factory=dict, repr=False)
    after: dict = field(default_factory=dict, repr=False)


# ---- looking at the game ----------------------------------------------------------------------------------------

# Not pressed by rule-based cases or on the way to a button, even in a test build: money, ads, and anything that
# spends a resource.
UNSAFE_LABEL = re.compile(r"\b(buy|purchase|pay|ads?|watch|rate|store|shop|booster|coins?|hearts?|lives|spin|"
                          r"bundle|play on|continue)\b", re.IGNORECASE)

# Words that name the kind of control, not which one: "Settings Opener" in code is "Settings Button" on screen.
GENERIC_WORDS = {"button", "btn", "opener", "closer", "open", "close", "toggle", "panel", "bar", "icon", "the"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", re.sub(r"(?<=[a-z])([A-Z])", r" \1", text).lower())
            if w not in GENERIC_WORDS}


def _norm_path(path: str) -> str:
    return "/".join(p.replace("(Clone)", "").replace(" ", "").lower() for p in path.split("/"))


def find_button(ui: dict, label: str) -> dict | None:
    """A label with a "/" ("Play Button/Button", from the scene files) is the end of the object's path. Otherwise
    exact label first, then a label that contains it, then the last part of the path ('Canvas/Home/Play'),
    then the label's meaningful words all inside the button's label or path name, then inside the name of the
    button and its parent ('Music Setting/Button' is the code's 'Music' button)."""
    want = label.strip().lower()
    buttons = [e for e in ui.get("elements", [])
               if e.get("kind") == "button" and e.get("interactable", True) and not e.get("covered_by")]
    if "/" in want:
        tail = _norm_path(want)
        return next((e for e in buttons if ("/" + _norm_path(e.get("path", ""))).endswith("/" + tail)), None)
    for test in (lambda e: (e.get("label") or "").strip().lower() == want,
                 lambda e: want in (e.get("label") or "").lower(),
                 lambda e: want.replace(" ", "") in e.get("path", "").rsplit("/", 1)[-1].lower().replace(" ", ""),
                 lambda e: bool(_words(label)) and _words(label) <= _words(
                     (e.get("label") or "") + " " + e.get("path", "").rsplit("/", 1)[-1]),
                 lambda e: bool(_words(label)) and _words(label) <= _words(
                     " ".join(e.get("path", "").rsplit("/", 2)[-2:]))):
        hit = next((e for e in buttons if test(e)), None)
        if hit:
            return hit
    return None


def _plain(kind: str | None) -> str | None:
    return kind if kind and ":" not in kind else None  # specials and blockers do not make a normal match


def find_swap(board: dict) -> tuple[int, int, int, int] | None:
    """The first adjacent swap of two coloured tiles that makes three in a row. Specials are left alone so the
    case tests the plain move rule, not a booster."""
    rows, cols, cells = board["rows"], board["cols"], board["cells"]

    def at(g, r, c):
        return _plain(g[r][c]) if 0 <= r < rows and 0 <= c < cols else None

    def line(g, r, c):
        k = at(g, r, c)
        if k is None:
            return False
        for dr, dc in ((0, 1), (1, 0)):
            n = 1
            for s in (1, -1):
                i = 1
                while at(g, r + s * dr * i, c + s * dc * i) == k:
                    n, i = n + 1, i + 1
            if n >= 3:
                return True
        return False

    for r in range(rows):
        for c in range(cols):
            for dr, dc in ((0, 1), (1, 0)):
                r2, c2 = r + dr, c + dc
                if r2 >= rows or c2 >= cols or not (_plain(cells[r][c]) and _plain(cells[r2][c2])):
                    continue
                g = [row[:] for row in cells]
                g[r][c], g[r2][c2] = g[r2][c2], g[r][c]
                if line(g, r, c) or line(g, r2, c2):
                    return r, c, dr, dc
    return None


def resolve_key(values: dict, key: str) -> str | None:
    """'LevelManager._moveCount' as written, else a reported key with the same counter name ('move_count')."""
    if key in values:
        return key
    name = counter_name(key)
    return next((k for k in values if counter_name(k) == name), None)


def check(expect: dict, before: dict, after: dict, texts: list[str]) -> dict:
    out = dict(expect)
    if "text" in expect:
        seen = any(expect["text"].lower() in t.lower() for t in texts)
        out["ok"] = seen if expect["op"] == "visible" else not seen
        out["actual"] = "on screen" if seen else "not on screen"
        return out
    key = resolve_key(after, expect["state"])
    if key is None:
        out |= {"ok": False, "actual": "the game does not report this value"}
        return out
    a, b, op = after.get(key), before.get(key), expect["op"]
    out |= {"key": key, "before": b, "after": a}
    if b is None and op in ("increases", "decreases", "unchanged", "changes"):
        # Without this, "changes" would pass on None -> 20 and hide a broken counter.
        out |= {"ok": False, "actual": "the game reported this value only after the last step: nothing to compare"}
        return out
    try:
        if op == "increases":
            ok = b is not None and a > b
        elif op == "decreases":
            ok = b is not None and a < b
        elif op == "unchanged":
            ok = a == b
        elif op == "changes":
            ok = a != b
        elif op == "equals":
            ok = a == expect["value"]
        elif op == "at_least":
            ok = a >= expect["value"]
        else:
            ok = a <= expect["value"]
    except TypeError:  # comparing a string with a number: the case named the wrong kind of value
        ok = False
    out["ok"] = bool(ok)
    return out


# ---- running ----------------------------------------------------------------------------------------------------

class CaseRunner:
    def __init__(self, device, settle_s: float = 0.4):
        self.device, self.settle_s = device, settle_s

    def _observe(self) -> dict:
        snap = self.device.observe()
        if self.device.frozen:
            raise StepFailed("the game froze (Bridge: main thread not answering)")
        return snap

    def _reset(self) -> None:
        getattr(self.device, "clean_restart", self.device.restart_app)()
        time.sleep(self.settle_s)
        self.device.read_new_logs()  # logs from before this case belong to someone else

    def _settled(self, keys: list[str], gap_s: float = 0.6, timeout_s: float = 6.0) -> dict:
        """Observe until the values the case checks stop changing (two reads `gap_s` apart agree). Only those
        keys: timers and animation counters elsewhere in the state never settle."""
        snap = self._observe()
        if not keys:
            return snap
        end = time.monotonic() + timeout_s

        def pick(sn: dict) -> list:
            values = sn.get("state", {}).get("values", {})
            return [values.get(resolve_key(values, k) or "") for k in keys]

        while time.monotonic() < end:
            time.sleep(gap_s if self.settle_s else 0)
            nxt = self._observe()
            if pick(nxt) == pick(snap):
                return nxt
            snap = nxt
        return snap

    def _ready_board(self, timeout_s: float = 5.0) -> dict:
        """The board once the game accepts input: a swap during a cascade or popup is refused by the game."""
        end = time.monotonic() + timeout_s
        while True:
            board = (self._observe().get("board") or {}).get("board")
            if board and board.get("accepts_input", True):
                return board
            if time.monotonic() >= end:
                raise StepFailed("no board on screen" if not board else f"board still busy after {timeout_s:.0f}s")
            time.sleep(0.25)

    def _open_the_way(self, label: str, ui: dict, hint: set[str]) -> tuple[dict | None, dict, str]:
        """The button is not on this screen. The class it comes from often names the panel it lives in
        (SettingsCanvasManager.soundToggle), so press a button on screen that shares a word with that class and
        look again. At most two tries. A button with a spending word is left alone."""
        def name(e: dict) -> str:
            return (e.get("label") or "") + " " + e.get("path", "").rsplit("/", 1)[-1]

        openers = [e for e in ui.get("elements", [])
                   if e.get("kind") == "button" and e.get("interactable", True) and not e.get("covered_by")
                   and _words(name(e)) & hint and not UNSAFE_LABEL.search(name(e))]
        openers.sort(key=lambda e: -len(_words(name(e)) & hint))
        for e in openers[:2]:
            x1, y1, x2, y2 = e["box"]
            self.device.tap((x1 + x2) // 2, (y1 + y2) // 2)
            time.sleep(max(self.settle_s, 0.05))
            ui = self._observe().get("ui", {})
            hit = find_button(ui, label)
            if hit is not None and hit.get("path") != e.get("path"):
                return hit, ui, f"tap '{e.get('label')}' to reach it, "
        return None, ui, ""

    def step(self, s: dict, first: bool = False, hint: set[str] | None = None) -> str:
        action, arg = s["action"], s.get("arg")
        if action == "tap_label":
            ui = self._observe().get("ui", {})
            hit, way = find_button(ui, str(arg)), ""
            if hit is None and hint:
                hit, ui, way = self._open_the_way(str(arg), ui, hint)
            if hit is None:
                labels = [e.get("label") for e in ui.get("elements", []) if e.get("kind") == "button"]
                msg = f"no button '{arg}' on screen (buttons: {', '.join(map(str, labels)) or 'none'})"
                raise Blocked(msg) if first else StepFailed(msg)
            x1, y1, x2, y2 = hit["box"]
            self.device.tap((x1 + x2) // 2, (y1 + y2) // 2)
            done = f"{way}tap '{hit.get('label')}'"
        elif action == "swipe_board":
            board = self._ready_board()
            move = find_swap(board) if arg in (None, "auto") else _swipe_arg(arg)
            if move is None:
                raise StepFailed("no legal swap on the board")
            r, c, dr, dc = move
            pos, cols = board["positions"], board["cols"]
            (x1, y1), (x2, y2) = pos[r * cols + c][:2], pos[(r + dr) * cols + c + dc][:2]
            self.device.swipe(int(x1), int(y1), int(x2), int(y2))
            done = f"swap ({r},{c}) with ({r + dr},{c + dc})"
        elif action == "wait":
            time.sleep(float(arg) if arg is not None else 1.0)
            done = f"wait {arg or 1}s"
        else:
            self.device.back()
            done = "back"
        time.sleep(self.settle_s)
        return done

    def run(self, case: dict) -> CaseResult:
        res = CaseResult(case["id"], case["title"])
        t0 = time.monotonic()
        try:
            self._reset()
            # Baseline = the first *settled* value seen for each key, not only the values on the first screen:
            # the Bridge reports active objects only, so LevelManager._moveCount appears once the level scene is
            # open, and while the scene loads it passes through defaults (0, 20) before the level's real 30.
            keys = [e["state"] for e in case["expect"] if "state" in e]
            before = dict(self._settled(keys).get("state", {}).get("values", {}))
            steps = case["steps"]
            hint = _words(case.get("source", "").split("->")[0])
            for i, s in enumerate(steps):
                res.steps.append(self.step(s, first=i == 0, hint=hint))
                if i < len(steps) - 1:
                    for k, v in self._settled(keys).get("state", {}).get("values", {}).items():
                        before.setdefault(k, v)
            snap = self._settled(keys)
            after = snap.get("state", {}).get("values", {})
            texts = snap.get("ui", {}).get("texts", [])
            res.before, res.after = before, dict(after)
            res.checks = [check(e, before, after, texts) for e in case["expect"]]
            failed = [c for c in res.checks if not c["ok"]]
            if failed:
                res.status, res.reason = "fail", "; ".join(_describe(c) for c in failed)
        except Blocked as e:
            res.status, res.reason = "blocked", str(e)
        except StepFailed as e:
            res.status, res.reason = "fail", str(e)
        except Exception as e:
            log.exception("case %s", case["id"])
            res.status, res.reason = "error", f"{type(e).__name__}: {e}"
        res.logs = self.device.read_new_logs()
        crashes = [line for line in res.logs if line.startswith("CRASH")]
        if crashes and res.status != "error":
            res.status = "fail"
            res.reason = "; ".join(filter(None, [res.reason, f"game crashed: {crashes[0]}"]))
        res.duration_s = round(time.monotonic() - t0, 2)
        return res


def _describe(c: dict) -> str:
    if "text" in c:
        return f"text '{c['text']}' expected {c['op']}, was {c['actual']}"
    if "actual" in c:
        return f"{c['state']}: {c['actual']}"
    want = c["op"] + (f" {c['value']}" if "value" in c else "")
    return f"{c['key']}: expected {want}, got {c['before']} -> {c['after']}"


def run_cases(device, cases: list[dict], out_root: str = "runs", name: str = "testcases",
              settle_s: float = 0.4) -> tuple[Path, list[CaseResult]]:
    out = Path(out_root) / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    runner = CaseRunner(device, settle_s)
    results = []
    for case in cases:
        r = runner.run(case)
        log.info("%s %s %s", r.status.upper(), r.id, r.reason)
        results.append(r)
    write_report(out, name, results)
    return out, results


def _counts(results: list[CaseResult]) -> dict[str, int]:
    return {k: sum(r.status == k for r in results) for k in ("pass", "fail", "blocked", "error")}


def write_report(out: Path, name: str, results: list[CaseResult]) -> None:
    rows = [{k: v for k, v in asdict(r).items() if k not in ("before", "after")} for r in results]
    (out / "results.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False))
    passed = sum(r.status == "pass" for r in results)
    lines = [f"# PixelMind test cases: {name}", "",
             f"- Result: **{passed}/{len(results)} passed**"
             + "".join(f", {k} {v}" for k, v in _counts(results).items() if k != "pass" and v),
             f"- Duration: {sum(r.duration_s for r in results):.0f}s", "",
             "| Case | Result | Why |", "|---|---|---|"]
    for r in results:
        lines.append(f"| `{r.id}` {r.title} | {r.status.upper()} | {r.reason.replace('|', '/') or '-'} |")
    for r in results:
        if r.status != "pass":
            lines += ["", f"## {r.id}: {r.status}", "", r.reason, "", "Steps run:", ""]
            lines += [f"{i}. {s}" for i, s in enumerate(r.steps, 1)] or ["(none)"]
            if r.logs:
                lines += ["", "```", *r.logs[:10], "```"]
    (out / "report.md").write_text("\n".join(lines) + "\n")
    cases = []
    for r in results:
        attr = f'classname="pixelmind.testcase" name="{escape(r.id)}" time="{r.duration_s}"'
        if r.status == "pass":
            cases.append(f"  <testcase {attr}/>")
        else:
            tag = {"fail": "failure", "blocked": "skipped"}.get(r.status, "error")
            body = escape("\n".join([r.reason, "", *r.steps, *r.logs]))
            cases.append(f'  <testcase {attr}><{tag} message="{escape(r.reason[:200], {chr(34): "&quot;"})}">'
                         f"{body}</{tag}></testcase>")
    n = _counts(results)
    (out / "junit.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<testsuite name="pixelmind.{escape(name)}" '
        f'tests="{len(results)}" failures="{n["fail"]}" errors="{n["error"]}" skipped="{n["blocked"]}">\n' + "\n".join(cases) + "\n</testsuite>\n")

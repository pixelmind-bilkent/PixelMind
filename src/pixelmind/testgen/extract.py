"""Read a Unity project's C# and list what a tester can poke at (WP2, task 2.1).

The innovation expert's idea: instead of guessing from pixels, read the game's code and derive test cases from
it. This module does the reading part. It is deliberately a light regex scan, not a C# parser: game code is
messy, partial and full of `#if`, and we only need names, not semantics.

What it finds, per file:
- buttons:   `[SerializeField] Button _playButton;` and public `Button` fields
- handlers:  `_playButton.onClick.AddListener(OnPlay)` (method or lambda), `IPointerClickHandler` classes
- events:    `GameEvents.LevelWon`, `EventManager.Raise(GameEvent.X)`, C# `event Action OnX`
- counters:  numeric fields whose names look like game counters (`_moveCount`, `coins`, `lives`, ...),
             named `Class.field` like the Bridge's `state` reply, so test cases can check them directly.

Then, from the scenes and prefabs (scene.py): the object each button field points at ("Play Button/Button" for
`LevelPanel._startLevelButton`) and the scenes each class is in, so a case can tap the right object and knows
when it has to open a level first.

The result is a `CodeSummary`; `to_prompt()` is what the LLM in generate.py sees.
"""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

# Third-party and generated folders: not the game's own logic, and huge (DOTween, TextMesh Pro, ...).
SKIP_DIRS = {"Plugins", "Library", "Temp", "obj", "Packages", "ThirdParty", "TextMesh Pro", "Samples", "Editor"}

COUNTER_WORDS = ("move", "coin", "gold", "gem", "diamond", "score", "life", "lives", "heart", "star", "level",
                 "booster", "count", "goal", "target", "health", "energy", "ticket", "key")
NUMERIC = r"(?:int|long|float|double|short|uint|ulong|byte)"

_CLASS = re.compile(r"\bclass\s+(\w+)(?:\s*:\s*([\w\s,.<>]+?))?\s*(?:where\b[^{]*)?\{")
_BUTTON_FIELD = re.compile(r"(?:\[SerializeField\][^;\n]*?|\bpublic\s+)(?:Unity\w*\.)?Button\s+(\w+)\s*[;=]")
_LISTENER = re.compile(r"(\w+)\s*\.\s*onClick\s*\.\s*AddListener\s*\(\s*(\(\)\s*=>)?\s*([\w.]+)?")
_EVENT_USE = re.compile(r"\b(\w*Events?)\s*\.\s*([A-Z]\w+)")
_EVENT_DECL = re.compile(r"\bevent\s+[\w<>,\s]+?\s+(\w+)\s*;")
_NUM_FIELD = re.compile(
    rf"^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|private|protected|internal|static|readonly)\s+)*{NUMERIC}\s+(\w+)\s*[;=]",
    re.MULTILINE)
_PROP = re.compile(rf"\bpublic\s+{NUMERIC}\s+(\w+)\s*(?:\{{|=>)")
_SHOWS = re.compile(r"\b(\w+)(?:\s*\.\s*gameObject)?\s*\.\s*SetActive\s*\(\s*true\s*\)")
_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)
_STRING = re.compile(r'"(?:\\.|[^"\\])*"')


@dataclass
class ClassInfo:
    name: str
    file: str
    bases: list[str] = field(default_factory=list)
    buttons: list[str] = field(default_factory=list)  # field names, e.g. "_playButton"
    handlers: dict[str, str] = field(default_factory=dict)  # button field -> handler ("OnPlay" or "lambda")
    opens: dict[str, list[str]] = field(default_factory=dict)  # button field -> fields its handler shows
    clickable: bool = False  # implements IPointerClickHandler / IPointerDownHandler
    events: list[str] = field(default_factory=list)  # "GameEvents.LevelWon", "OnMoveMade"
    counters: list[str] = field(default_factory=list)  # "LevelManager._moveCount"


@dataclass
class CodeSummary:
    root: str
    files: int
    classes: list[ClassInfo]
    objects: dict[str, str] = field(default_factory=dict)  # "Class.field" -> "Parent/Name" on screen
    scenes: dict[str, list[str]] = field(default_factory=dict)  # class -> scenes it is in
    routes: dict[str, list[str]] = field(default_factory=dict)  # "Class.field" -> buttons to press before it

    @property
    def buttons(self) -> list[dict]:
        out = []
        for c in self.classes:
            for b in c.buttons:
                item = {"class": c.name, "field": b, "label": button_label(b), "handler": c.handlers.get(b)}
                if f"{c.name}.{b}" in self.objects:
                    item["on_screen"] = self.objects[f"{c.name}.{b}"]
                if c.name in self.scenes:
                    item["scenes"] = self.scenes[c.name]
                if f"{c.name}.{b}" in self.routes:
                    item["after"] = self.routes[f"{c.name}.{b}"]
                out.append(item)
        return out

    @property
    def counters(self) -> list[str]:
        return sorted({k for c in self.classes for k in c.counters})

    @property
    def events(self) -> list[str]:
        return sorted({e for c in self.classes for e in c.events})

    def to_dict(self) -> dict:
        return {"root": self.root, "files": self.files, "classes": [asdict(c) for c in self.classes],
                "objects": self.objects, "scenes": self.scenes, "routes": self.routes}

    def to_prompt(self, max_items: int = 80) -> dict:
        """Compact view for the LLM: only classes that have something testable."""
        return {
            "buttons": self.buttons[:max_items],
            "clickable_classes": [c.name for c in self.classes if c.clickable][:max_items],
            "events": self.events[:max_items],
            "counters": self.counters[:max_items],
        }


def button_label(field_name: str) -> str:
    """'_playButton' -> 'Play', 'm_settingsBtn' -> 'Settings', 'buyGemButton' -> 'Buy Gem'."""
    name = re.sub(r"^(m_|_+)", "", field_name)
    name = re.sub(r"(Button|Btn|_button|_btn)$", "", name, flags=re.IGNORECASE) or name
    words = re.sub(r"(?<=[a-z0-9])([A-Z])", r" \1", name).replace("_", " ").split()
    return " ".join(w[:1].upper() + w[1:] for w in words)


def is_counter(name: str) -> bool:
    low = name.lower()
    return any(w in low for w in COUNTER_WORDS)


def _class_spans(code: str) -> list[tuple[str, list[str], int, int]]:
    """(name, bases, start, end) per class; end = start of the next class (good enough for flat game code)."""
    found = [(m.group(1), [b.strip() for b in (m.group(2) or "").split(",") if b.strip()], m.start())
             for m in _CLASS.finditer(code)]
    return [(n, b, s, found[i + 1][2] if i + 1 < len(found) else len(code)) for i, (n, b, s) in enumerate(found)]


def scan_source(code: str, file: str = "<memory>") -> list[ClassInfo]:
    code = _STRING.sub('""', _COMMENT.sub("", code))  # names inside comments and strings are not code
    out = []
    for name, bases, start, end in _class_spans(code):
        body = code[start:end]
        info = ClassInfo(name=name, file=file, bases=bases)
        info.clickable = any(b in ("IPointerClickHandler", "IPointerDownHandler") for b in bases)
        info.buttons = list(dict.fromkeys(_BUTTON_FIELD.findall(body)))
        for m in _LISTENER.finditer(body):
            target, lam, handler = m.groups()
            info.handlers.setdefault(target, "lambda" if lam or not handler else handler.rsplit(".", 1)[-1])
            if target not in info.buttons and target != "onClick":
                info.buttons.append(target)  # a button found through its listener (e.g. GetComponent<Button>)
            shown = [f for f in _SHOWS.findall(_handler_body(body, m)) if f != "gameObject"]
            if shown:
                info.opens.setdefault(target, list(dict.fromkeys(shown)))
        events = [f"{a}.{b}" for a, b in _EVENT_USE.findall(body)] + _EVENT_DECL.findall(body)
        info.events = list(dict.fromkeys(events))
        members = _NUM_FIELD.findall(body) + _PROP.findall(body)
        info.counters = [f"{name}.{m}" for m in dict.fromkeys(members) if is_counter(m)]
        if info.buttons or info.clickable or info.events or info.counters:
            out.append(info)
    return out


def _braces(code: str, start: int) -> str:
    """The text from the "{" at `start` to its matching "}"."""
    depth = 0
    for i in range(start, len(code)):
        depth += {"{": 1, "}": -1}.get(code[i], 0)
        if depth == 0:
            return code[start:i + 1]
    return code[start:]


def _handler_body(body: str, m: re.Match) -> str:
    """What a click runs: the lambda's block (or its one expression), or the named method's body."""
    if m.group(2):  # () => ...
        rest = body[m.end() - len(m.group(3) or ""):]
        j = len(rest) - len(rest.lstrip())
        return _braces(rest, j) if rest[j:j + 1] == "{" else rest.split(";", 1)[0]
    name = (m.group(3) or "").rsplit(".", 1)[-1]
    d = re.search(rf"\b{re.escape(name)}\s*\([^)]*\)\s*\{{", body) if name else None
    return _braces(body, d.end() - 1) if d else ""


def csharp_files(root: Path) -> list[Path]:
    base = root / "Assets" if (root / "Assets").is_dir() else root
    return sorted(p for p in base.rglob("*.cs") if not SKIP_DIRS.intersection(p.relative_to(base).parts[:-1]))


def scan_project(root: str | Path) -> CodeSummary:
    root = Path(root).expanduser()
    files = csharp_files(root)
    classes: list[ClassInfo] = []
    for p in files:
        classes += scan_source(p.read_text(encoding="utf-8", errors="replace"), str(p.relative_to(root)))
    summary = CodeSummary(root=str(root), files=len(files), classes=classes)
    try:
        from .scene import Project

        project = Project.load(root)
        summary.objects = project.bindings({f"{b['class']}.{b['field']}" for b in summary.buttons})
        in_scenes = project.scenes_of()
        summary.scenes = {c.name: in_scenes[c.name] for c in classes if c.name in in_scenes}
        opens = {f"{c.name}.{b}": shown for c in classes for b, shown in c.opens.items()}
        summary.routes = project.routes(opens, {f"{b['class']}.{b['field']}" for b in summary.buttons})
    except (OSError, ValueError) as e:  # a folder of loose .cs files has no scenes; the names still work
        log.warning("could not read the scenes: %s", e)
    return summary

"""Which object on screen a button field in the code is (WP2).

The code says `LevelPanel._startLevelButton`; the screen says "Play". Guessing from the field name fails here,
but Unity writes the link down: the scene or prefab that holds a `LevelPanel` stores
`_startLevelButton: {fileID: N}`, and N is a Button on a GameObject with a name and a parent. This module reads
those YAML files (no Unity, no parser library: the format is regular) and returns, per `Class.field`, the
object's place in the hierarchy as "Parent/Name". The Bridge reports the same names in each element's `path`, so a
test case can tap exactly that object (`find_button` matches a label with a "/" against the end of the path).

Followed: references inside one file, prefab instances in a scene or prefab that set a field
(`m_Modifications` with an `objectReference`), and stripped objects that stand for a part of a nested prefab.
Not followed: arrays of buttons, buttons created from code, renames made by a script at run time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

_HEADER = re.compile(r"^--- !u!(\d+) &(-?\d+)( stripped)?\s*$", re.MULTILINE)
_REF = re.compile(r"\{fileID: (-?\d+)(?:, guid: (\w+))?")
_FIELD = re.compile(r"^  (\w+): (.*)$", re.MULTILINE)
_MOD = re.compile(r"- target: \{fileID: (-?\d+), guid: (\w+), type: \d+\}\s*\n\s*propertyPath: (.+?)\s*\n"
                  r"\s*value: ?(.*?)\s*\n\s*objectReference: \{fileID: (-?\d+)(?:, guid: (\w+))?")
_SOURCE = re.compile(r"m_SourcePrefab: \{fileID: -?\d+, guid: (\w+)")
_TPARENT = re.compile(r"m_TransformParent: \{fileID: -?\d+")
GAME_OBJECT, TRANSFORM, MONO, RECT, PREFAB_INSTANCE = 1, 4, 114, 224, 1001
SKIP_DIRS = {"Plugins", "TextMesh Pro", "Samples", "ThirdParty", "Editor"}


@dataclass
class Doc:
    cls: int
    stripped: bool
    fields: dict[str, str]
    body: str


@dataclass
class _File:
    path: Path
    docs: dict[str, Doc] = field(default_factory=dict)
    transform_of: dict[str, str] = field(default_factory=dict)  # GameObject id -> its Transform id


def _ref(text: str | None) -> tuple[str, str | None] | None:
    m = _REF.search(text or "")
    return (m.group(1), m.group(2)) if m and m.group(1) != "0" else None


def parse(text: str, path: Path = Path("<memory>")) -> _File:
    f = _File(path)
    heads = list(_HEADER.finditer(text))
    for i, h in enumerate(heads):
        body = text[h.end(): heads[i + 1].start() if i + 1 < len(heads) else len(text)]
        doc = Doc(int(h.group(1)), bool(h.group(3)), dict(_FIELD.findall(body)), body)
        f.docs[h.group(2)] = doc
        if doc.cls in (TRANSFORM, RECT) and (go := _ref(doc.fields.get("m_GameObject"))):
            f.transform_of[go[0]] = h.group(2)
    return f


class Project:
    """All scenes and prefabs of a Unity project, and the script and prefab GUIDs that link them."""

    def __init__(self, files: dict[str, _File], scripts: dict[str, str]):
        self.files = files  # asset guid (scenes and prefabs) -> parsed file
        self.scripts = scripts  # script guid -> class name (Unity: the file is named after the class)

    @classmethod
    def load(cls, root: str | Path) -> Project:
        root = Path(root).expanduser()
        base = root / "Assets" if (root / "Assets").is_dir() else root
        files, scripts = {}, {}
        for meta in base.rglob("*.meta"):
            if SKIP_DIRS.intersection(meta.relative_to(base).parts[:-1]):
                continue
            asset = meta.with_suffix("")
            if asset.suffix not in (".cs", ".prefab", ".unity"):
                continue
            m = re.search(r"^guid: (\w+)", meta.read_text(errors="replace"), re.MULTILINE)
            if not m or not asset.is_file():
                continue
            if asset.suffix == ".cs":
                scripts[m.group(1)] = asset.stem
            else:
                files[m.group(1)] = parse(asset.read_text(encoding="utf-8", errors="replace"), asset)
        return cls(files, scripts)

    # ---- following references -----------------------------------------------------------------------------

    def _game_object(self, f: _File, ident: str, depth: int = 0,
                     via: tuple[_File, str] | None = None) -> tuple[_File, str, tuple[_File, str] | None] | None:
        """(file, GameObject id, via): via = (outer file, prefab instance id) when the object is a part of a
        prefab placed in another file; that instance can rename it and gives the parent of the prefab's root."""
        doc = f.docs.get(ident)
        if depth > 8:
            return None
        if doc is None:
            return self._inside_instance(f, ident, depth)
        if doc.stripped:  # a part of a nested prefab: look in that prefab
            src = _ref(doc.fields.get("m_CorrespondingSourceObject"))
            inst = _ref(doc.fields.get("m_PrefabInstance"))
            if src and src[1] in self.files:
                return self._game_object(self.files[src[1]], src[0], depth + 1, (f, inst[0]) if inst else via)
            return None
        if doc.cls == GAME_OBJECT:
            return f, ident, via
        go = _ref(doc.fields.get("m_GameObject"))
        return self._game_object(f, go[0], depth + 1, via) if go else None

    def _inside_instance(self, f: _File, ident: str, depth: int):
        """An object of a nested prefab that no file writes out. Unity gives it the id
        (prefab instance id XOR its id in the source prefab), so undo that for each instance in this file."""
        for inst_id, inst in f.docs.items():
            src = _SOURCE.search(inst.body) if inst.cls == PREFAB_INSTANCE else None
            prefab = self.files.get(src.group(1)) if src else None
            if prefab is None:
                continue
            want = (int(ident) ^ int(inst_id)) & ((1 << 63) - 1)
            for cand in (str(want), str(want - (1 << 63))):
                if cand in prefab.docs and (hit := self._game_object(prefab, cand, depth + 1, (f, inst_id))):
                    return hit
        return None

    def _name(self, f: _File, go: str, via: tuple[_File, str] | None) -> str:
        if via and (inst := via[0].docs.get(via[1])):
            for target, _guid, prop, value, _obj, _og in _MOD.findall(inst.body):
                if target == go and prop == "m_Name" and value:
                    return value.strip()
        return f.docs[go].fields.get("m_Name", "").strip()

    def _parent(self, f: _File, go: str, via: tuple[_File, str] | None) -> str:
        t = f.docs.get(f.transform_of.get(go, ""))
        father = _ref(t.fields.get("m_Father")) if t else None
        if father:
            hit = self._game_object(f, father[0], via=via)
        elif via and (inst := via[0].docs.get(via[1])) and (m := _TPARENT.search(inst.body)) and (up := _ref(m[0])):
            hit = self._game_object(via[0], up[0])  # the prefab's root: its parent is in the outer file
        else:
            hit = None
        return self._name(*hit) if hit else ""

    def place(self, f: _File, ident: str) -> str | None:
        """'Parent/Name' of the object that `ident` (a component or a GameObject in file f) belongs to."""
        hit = self._game_object(f, ident)
        if hit is None:
            return None
        name = self._name(*hit)
        if not name:
            return None
        pname = self._parent(*hit)
        return f"{pname}/{name}" if pname else name

    def _class_of(self, f: _File, ident: str) -> str | None:
        doc = f.docs.get(ident)
        script = _ref(doc.fields.get("m_Script")) if doc and doc.cls == MONO else None
        return self.scripts.get(script[1]) if script and script[1] else None

    # ---- the answer ---------------------------------------------------------------------------------------

    def _references(self):
        """(Class.field, file, object id) for every serialized reference to a single object, prefab instance
        overrides included."""
        for f in self.files.values():
            for ident, doc in f.docs.items():
                if doc.cls == MONO and not doc.stripped and (cls := self._class_of(f, ident)):
                    for name, value in doc.fields.items():
                        r = _ref(value)
                        if r and not r[1] and not name.startswith("m_"):  # a guid points at an asset, not an object
                            yield f"{cls}.{name}", f, r[0]
                elif doc.cls == PREFAB_INSTANCE:
                    for target, guid, prop, _value, obj, obj_guid in _MOD.findall(doc.body):
                        src = self.files.get(guid)
                        if obj == "0" or obj_guid or src is None or "." in prop:
                            continue
                        if cls := self._class_of(src, target):
                            yield f"{cls}.{prop}", f, obj

    def _chain(self, hit) -> list[tuple[str, str]]:
        """The object and its parents, as (file, GameObject id), up through prefab instances."""
        out, depth = [], 0
        while hit and depth < 40:
            f, go, via = hit
            out.append((str(f.path), go))
            t = f.docs.get(f.transform_of.get(go, ""))
            father = _ref(t.fields.get("m_Father")) if t else None
            if father:
                hit = self._game_object(f, father[0], via=via)
            elif via and (inst := via[0].docs.get(via[1])) and (m := _TPARENT.search(inst.body)) and (up := _ref(m[0])):
                hit = self._game_object(via[0], up[0])
            else:
                hit = None
            depth += 1
        return out

    def routes(self, opens: dict[str, list[str]], buttons: set[str], depth: int = 4) -> dict[str, list[str]]:
        """Which buttons must be pressed first so that a button is on screen.

        `opens`: button 'Class.field' -> fields of the same class that its click shows (`x.SetActive(true)`).
        A button lies inside an object that another button shows (QuitLevelPanel._quitButton is inside the
        object that InGameSettingsButton._exitButton shows), so that button comes first, and so on up.
        Returns button -> the buttons to press before it, in order."""
        objects: dict[str, list[tuple[str, str]]] = {}
        for key, f, ident in self._references():
            if key not in objects and (hit := self._game_object(f, ident)):
                objects[key] = self._chain(hit)
        shows = {b: {objects[f"{b.split('.')[0]}.{x}"][0] for x in fields if f"{b.split('.')[0]}.{x}" in objects}
                 for b, fields in opens.items()}
        opener = {}
        for b in buttons:
            chain = objects.get(b, [])
            # nested panels: the button that shows the closest object around this one is pressed last
            hits = [(min(chain.index(o) for o in shown & set(chain)), other)
                    for other, shown in shows.items() if other != b and shown & set(chain)]
            if hits:
                opener[b] = min(hits)[1]
        out = {}
        for b in buttons:
            path, cur = [], b
            while cur in opener and opener[cur] not in path and opener[cur] != b and len(path) < depth:
                cur = opener[cur]
                path.insert(0, cur)
            if path:
                out[b] = path
        return out

    def bindings(self, fields: set[str] | None = None) -> dict[str, str]:
        """'Class.field' -> 'Parent/Name' for every serialized reference to a single object. With `fields`,
        only those keys."""
        out: dict[str, str] = {}

        def add(key: str, f: _File, ident: str) -> None:
            if key in out or (fields is not None and key not in fields):
                return
            where = self.place(f, ident)
            if where:
                out[key] = where

        for key, f, ident in self._references():
            add(key, f, ident)
        return out

    def scenes_of(self) -> dict[str, list[str]]:
        """Class -> the scenes it is in, directly or inside a prefab placed in the scene (at any depth).
        A prefab that code instantiates at run time is in no scene and its classes are left out."""
        direct: dict[str, set[str]] = {}
        nested: dict[str, set[str]] = {}
        for key, f in self.files.items():
            direct[key] = {c for i, d in f.docs.items() if d.cls == MONO and (c := self._class_of(f, i))}
            nested[key] = {m.group(1) for d in f.docs.values() if d.cls == PREFAB_INSTANCE
                           and (m := _SOURCE.search(d.body))}
        out: dict[str, set[str]] = {}
        for key, f in self.files.items():
            if f.path.suffix != ".unity":
                continue
            seen, todo = set(), [key]
            while todo:
                k = todo.pop()
                if k in seen or k not in self.files:
                    continue
                seen.add(k)
                for c in direct[k]:
                    out.setdefault(c, set()).add(f.path.stem)
                todo += nested[k]
        return {c: sorted(v) for c, v in out.items()}


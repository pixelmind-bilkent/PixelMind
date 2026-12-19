"""Adapter: Markdown or text files in a folder (team notes, a game design document export)."""

from __future__ import annotations

from pathlib import Path

from . import Doc


class FileSource:
    def __init__(self, folder: str | Path):
        self.folder = Path(folder)

    def load(self) -> list[Doc]:
        docs = []
        for f in sorted(self.folder.glob("**/*")):
            if f.suffix.lower() in (".md", ".txt") and f.is_file():
                text = f.read_text(errors="replace")
                first = text.strip().splitlines()[0] if text.strip() else f.stem
                docs.append(Doc(first.lstrip("# ").strip() or f.stem, text, str(f), f.parent.name))
        return docs

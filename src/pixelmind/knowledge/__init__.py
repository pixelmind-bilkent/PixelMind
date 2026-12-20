"""Knowledge port: facts about the game under test, from its public documentation.

The port is `KnowledgeSource.load() -> list[Doc]`; adapters fetch from one kind of place
(a Helpshift help center, local Markdown files). `KnowledgeBase` indexes the docs and answers
`search(query)` with the best-matching passages, which the slow decision layer gets as "game notes".
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..config import KnowledgeConfig


@dataclass(frozen=True)
class Doc:
    title: str
    text: str
    url: str = ""
    section: str = ""


@dataclass(frozen=True)
class Passage:
    doc: Doc
    text: str
    score: float


class KnowledgeSource(Protocol):
    def load(self) -> list[Doc]: ...


_WORD = re.compile(r"[a-z0-9]+")
FOLD = str.maketrans("çğıöşüâî", "cgiosuai")
STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "are", "be", "by", "with",
    "you", "your", "it", "its", "this", "that", "can", "as", "at", "from", "if", "when", "how", "what",
    "which", "into", "all", "any", "more", "not", "do", "does", "will",
}


def words(text: str) -> list[str]:
    """Lower-case word stems. Cutting at 5 letters is a crude stemmer that works for English and for
    Turkish suffixes alike: "hamleler" and "hamleniz" both become "hamle"."""
    out = []
    # fold Turkish letters: OCR often reads "ı" as "i" and drops cedillas, so "Richard'ın" == "Richard'in"
    folded = text.replace("İ", "i").replace("I", "i").lower().translate(FOLD)
    for w in _WORD.findall(folded):
        if w not in STOP and len(w) > 1:
            out.append(w[:5])
    return out


class KnowledgeBase:
    """BM25 over short passages (a few sentences each): small, dependency-free, good enough for a few
    hundred help articles."""

    def __init__(self, docs: list[Doc], passage_words: int = 80, min_score: float = 7.0):
        self.docs = docs
        self.min_score = min_score
        self.passages: list[tuple[Doc, str, Counter]] = []
        for d in docs:
            sentences = re.split(r"(?<=[.!?])\s+", d.text)
            chunk: list[str] = []
            for s in sentences:
                chunk.append(s)
                if sum(len(c.split()) for c in chunk) >= passage_words:
                    self._add(d, " ".join(chunk))
                    chunk = []
            if chunk:
                self._add(d, " ".join(chunk))
        n = len(self.passages) or 1
        df: Counter = Counter()
        for *_, tf in self.passages:
            df.update(tf.keys())
        self.idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}
        self.avg = sum(sum(tf.values()) for *_, tf in self.passages) / n

    def _add(self, doc: Doc, text: str) -> None:
        # the title counts as part of every passage: "TNT" in the title matters for each chunk
        self.passages.append((doc, text, Counter(words(doc.title + " " + text))))

    def search(self, query: str, k: int = 3) -> list[Passage]:
        q = set(words(query))
        scored = []
        for doc, text, tf in self.passages:
            length = sum(tf.values())
            s = sum(self.idf.get(w, 0) * tf[w] * 2.2 / (tf[w] + 1.2 * (0.25 + 0.75 * length / self.avg))
                    for w in q if w in tf)
            if s > 0:
                scored.append(Passage(doc, text, s))
        scored.sort(key=lambda p: -p.score)
        if not scored or scored[0].score < self.min_score:
            return []  # only weak, accidental overlaps: better no notes than misleading ones
        return [p for p in scored[:k] if p.score >= scored[0].score * 0.5]

    def notes(self, query: str, k: int = 3, max_chars: int = 900) -> str:
        """Passages as a prompt block, or "" when nothing matches."""
        out, used = [], 0
        for p in self.search(query, k):
            line = f"- {p.doc.title}: {p.text}"
            if used + len(line) > max_chars:
                break
            out.append(line)
            used += len(line)
        return "\n".join(out)


def make_knowledge(cfgs: list[KnowledgeConfig], cache_dir: str | Path = ".cache/knowledge",
                   offline: bool = False) -> KnowledgeBase | None:
    if not cfgs:
        return None
    docs: list[Doc] = []
    for c in cfgs:
        if c.type == "helpshift":
            from .helpshift import HelpshiftSource

            docs += HelpshiftSource(c.url, c.sections, Path(cache_dir), offline=offline).load()
        elif c.type == "files":
            from .files import FileSource

            docs += FileSource(c.url).load()
    return KnowledgeBase(docs) if docs else None


__all__ = ["Doc", "KnowledgeBase", "KnowledgeSource", "Passage", "make_knowledge", "words"]

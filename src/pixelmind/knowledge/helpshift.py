"""Adapter: a public Helpshift help center (Dream Games uses one per game).

Fetches the home page, follows the section pages it links to, then every FAQ article in those sections.
Articles are cached as JSON so runs never depend on the network, and the site is fetched politely
(one request at a time, a short pause, a plain user agent). Only links on the same help center are
followed.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx

from . import Doc

UA = "PixelMind-QA-research/0.1 (+https://github.com/; reads public help pages)"


def _text(fragment: str) -> str:
    fragment = re.sub(r"<(script|style)\b.*?</\1>", " ", fragment, flags=re.DOTALL | re.IGNORECASE)
    fragment = re.sub(r"<(br|/p|/li|/h\d|/div)\b[^>]*>", "\n", fragment, flags=re.IGNORECASE)
    fragment = html.unescape(re.sub(r"<[^>]+>", " ", fragment))
    lines = (re.sub(r"[ \t]+", " ", ln).strip() for ln in fragment.splitlines())
    return "\n".join(ln for ln in lines if ln)


def parse_article(page: str) -> tuple[str, str, str]:
    """(title, section, body text) of a Helpshift FAQ page."""
    title = re.search(r"<title[^>]*>(.*?)</title>", page, re.DOTALL)
    crumbs = re.findall(r'class="link faq-breadcrumb-link"[^>]*>(.*?)</a>', page, re.DOTALL)
    start = page.find("js-faq-details-article-body")
    ends = [page.find(m, start) for m in ('<div class="faq-feedback', '<div class="related-articles')]
    end = min((i for i in ends if i > 0), default=len(page))
    body = page[page.find(">", start) + 1:end] if start >= 0 else ""
    section = _text(crumbs[-1]) if crumbs else ""
    name = _text(title.group(1)).split(" — ")[0] if title else ""
    return name, section, _text(body)


class HelpshiftSource:
    def __init__(self, home: str, sections: list[str] | None, cache: Path, offline: bool = False,
                 client: httpx.Client | None = None, pause: float = 0.4):
        self.home = home if home.endswith("/") else home + "/"
        self.root = urlparse(self.home).path  # e.g. /hc/en/6-royal-kingdom-1676903479/
        self.sections = [s.lower() for s in sections or []]
        self.cache = cache / hashlib.sha1(self.home.encode()).hexdigest()[:12]
        self.offline = offline
        self.client = client
        self.pause = pause

    def _get(self, url: str) -> str:
        client = self.client or httpx.Client(headers={"User-Agent": UA}, timeout=20, follow_redirects=True)
        try:
            r = client.get(url)
            r.raise_for_status()
            return r.text
        finally:
            if self.client is None:
                client.close()
            time.sleep(self.pause)

    def _links(self, page: str, kind: str) -> list[str]:
        found = re.findall(rf'href=["\']?({re.escape(self.root)}{kind}/[^"\'\s<>?#]+)', page)
        return list(dict.fromkeys(urljoin(self.home, f) for f in found))

    def load(self) -> list[Doc]:
        index = self.cache / "index.json"
        if index.exists():
            return [Doc(**d) for d in json.loads(index.read_text())]
        if self.offline:
            return []
        home = self._get(self.home)
        sections = [s for s in self._links(home, "section")
                    if not self.sections or any(k in s.lower() for k in self.sections)]
        articles: list[str] = []
        for s in sections:
            articles += self._links(self._get(s), "faq")
        docs = []
        for url in dict.fromkeys(articles):
            title, section, body = parse_article(self._get(url))
            if body:
                docs.append(Doc(title, body, url, section))
        self.cache.mkdir(parents=True, exist_ok=True)
        index.write_text(json.dumps([d.__dict__ for d in docs], ensure_ascii=False, indent=1))
        return docs

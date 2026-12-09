"""
title: Offline Library (Kiwix)
author: OfflineKit
description: Search the offline Kiwix library (Wikipedia, WikiMed, prepper packs, Stack Exchange, iFixit...) served by kiwix-serve at http://localhost:8090 and return article text.
version: 1.0
"""
import re, html, urllib.parse, urllib.request
from pydantic import BaseModel, Field


def _get(url: str, timeout: int = 20) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _text(h: str) -> str:
    h = re.sub(r"(?is)<(script|style|nav|footer|header)[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</(p|div|h\d|li|tr)>", "\n", h)
    h = html.unescape(re.sub(r"<[^>]+>", " ", h))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", h)).strip()


class Tools:
    class Valves(BaseModel):
        base_url: str = Field("http://localhost:8090", description="kiwix-serve URL")
        max_results: int = Field(5, description="Search hits to list")
        max_chars: int = Field(6000, description="Max characters of article text returned")

    def __init__(self):
        self.valves = self.Valves()

    def _books(self):
        x = _get(self.valves.base_url + "/catalog/v2/entries?count=200")
        return list(dict.fromkeys(re.findall(r'type="text/html" href="/content/([^"/]+)"', x)))

    def search_offline_library(self, query: str, book: str = "") -> str:
        """
        Search the offline reference library (Wikipedia, medicine, survival/prepper guides, cooking, gardening, repair) for a topic.
        Returns a list of matching articles with snippets and their paths. Use read_offline_article with a path to get full text.
        :param query: what to look for, e.g. "water purification bleach" or "edible plants cattail"
        :param book: optional book name to restrict the search (leave empty to search all books)
        """
        b = self.valves.base_url
        try:
            books = [book] if book else self._books()
        except Exception as e:
            return f"Offline library not reachable at {b}: {e}"
        out = []
        for bk in books:
            try:
                q = urllib.parse.urlencode({"books.name": bk, "pattern": query, "pageLength": self.valves.max_results})
                h = _get(f"{b}/search?{q}")
            except Exception:
                continue
            for m in re.finditer(r'(?is)<li>\s*<a href="([^"]+)">(.*?)</a>(.*?)</li>', h):
                href, title, rest = m.groups()
                snip = _text(rest)[:300]
                out.append(f"- [{bk}] {_text(title)} | path: {href}\n  {snip}")
                if sum(1 for o in out if o.startswith(f"- [{bk}]")) >= self.valves.max_results:
                    break
        if not out:
            return f"No results for '{query}'. Books available: {', '.join(books)}"
        return "Results (call read_offline_article with a path):\n" + "\n".join(out[:30])

    def read_offline_article(self, path: str) -> str:
        """
        Read the text of an article from the offline library.
        :param path: the article path returned by search_offline_library, e.g. /content/wikipedia_en_all_nopic_2026-06/A/Water_purification
        """
        b = self.valves.base_url
        url = path if path.startswith("http") else b + (path if path.startswith("/") else "/" + path)
        try:
            t = _text(_get(url))
        except Exception as e:
            return f"Could not read {url}: {e}"
        return f"Source: {url}\n\n" + t[: self.valves.max_chars]


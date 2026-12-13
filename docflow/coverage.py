"""Compare documentation stories with what SmartTouch already documents.

Uses the SmartTouch RAG API when RAG_URL is set; otherwise a local BM25 index over the
published pages (web channel, reuse resolved), so the interface works offline too.
Each acceptance criterion is classed as covered, partial, or gap by how many of its key
words the best matching section contains.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import reuse
from .common import read_front_matter
from .maintain import published_pages
from .rag import RagClient, RagError

STOP = {"the", "and", "for", "with", "your", "you", "how", "this", "that", "from", "into", "are", "can", "use",
        "page", "docs", "about", "when", "what", "will", "should", "must", "able", "want", "need", "using"}
COVERED, PARTIAL = 0.7, 0.4


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9][a-z0-9_.-]{2,}", text.lower()) if w not in STOP]


@dataclass
class Chunk:
    page: str
    heading: str
    text: str


class LocalIndex:
    def __init__(self, root: Path):
        self.chunks: list[Chunk] = []
        for path in published_pages(root):
            page = path.relative_to(root).as_posix()
            try:
                text = reuse.resolve(path.read_text(encoding="utf-8"), root, channel="web", page=page, strict=False)
            except reuse.ReuseError:
                text = path.read_text(encoding="utf-8")
            _, body = read_front_matter(text)
            title = (re.search(r"^#\s+(.+)$", body, re.M) or [None, Path(page).stem])[1]
            parts = re.split(r"^##\s+(.+)$", body, flags=re.M)
            self.chunks.append(Chunk(page, title, parts[0]))
            for i in range(1, len(parts), 2):
                self.chunks.append(Chunk(page, f"{title} > {parts[i].strip()}", parts[i + 1] if i + 1 < len(parts) else ""))
        self.docs = [Counter(tokens(c.heading + " " + c.text)) for c in self.chunks]
        self.avg = sum(sum(d.values()) for d in self.docs) / max(len(self.docs), 1)
        df = Counter(w for d in self.docs for w in d)
        n = len(self.docs)
        self.idf = {w: math.log(1 + (n - f + 0.5) / (f + 0.5)) for w, f in df.items()}

    def search(self, query: str, limit: int = 5) -> list[dict]:
        q = tokens(query)
        scored = []
        for chunk, doc in zip(self.chunks, self.docs):
            length = sum(doc.values()) or 1
            score = sum(self.idf.get(w, 0) * doc[w] * 2.2 / (doc[w] + 1.2 * (0.25 + 0.75 * length / self.avg)) for w in q if w in doc)
            if score > 0:
                scored.append((score, chunk))
        scored.sort(key=lambda x: -x[0])
        return [{"source_path": c.page, "heading": c.heading, "content": c.text.strip()[:1200], "score": round(s, 2)}
                for s, c in scored[:limit]]


def overlap(criterion: str, text: str) -> float:
    want = set(tokens(criterion))
    return len(want & set(tokens(text))) / len(want) if want else 0.0


def status_for(score: float) -> str:
    return "covered" if score >= COVERED else "partial" if score >= PARTIAL else "gap"


def check(root: Path, stories: list[dict], rag_url: str | None = None) -> dict:
    source, searcher = "local", None
    if rag_url:
        try:
            client = RagClient(rag_url)
            client.search("health check", limit=1)
            searcher, source = client.search, "rag"
        except RagError:
            source = "local (RAG unreachable)"
    if searcher is None:
        searcher = LocalIndex(root).search
    results = {}
    for story in stories:
        # The page suggestion comes from what the story is about; criteria are checked one by one below.
        query = " ".join([story["summary"].removeprefix("Docs: "), story.get("i_want", "")])
        matches = searcher(query, 5)
        criteria = []
        for criterion in story.get("acceptance_criteria") or []:
            hits = searcher(criterion, 3)
            best = max(hits, key=lambda h: overlap(criterion, h.get("heading", "") + " " + h.get("content", "")), default=None)
            score = overlap(criterion, (best or {}).get("heading", "") + " " + (best or {}).get("content", "")) if best else 0.0
            criteria.append({"criterion": criterion, "status": status_for(score), "score": round(score, 2),
                             "page": (best or {}).get("source_path", ""), "heading": (best or {}).get("heading", "")})
        statuses = [c["status"] for c in criteria]
        top_page = matches[0]["source_path"] if matches else ""
        if statuses and all(s == "covered" for s in statuses):
            story_status = "covered"
        elif any(s != "gap" for s in statuses) or (matches and overlap(query, matches[0]["heading"] + " " + matches[0]["content"]) >= PARTIAL):
            story_status = "partial"
        else:
            story_status = "gap"
        page = top_page if story_status != "gap" and top_page else ""
        if page and not page.startswith("docs/"):
            page = "docs/" + page.lstrip("./")
        results[story["id"]] = {
            "status": story_status,
            "suggested_page": page,
            "suggested_action": "update" if page else "create",
            "matches": [{k: m.get(k) for k in ("source_path", "heading", "score")} for m in matches],
            "criteria": criteria,
        }
    return {"source": source, "stories": results}

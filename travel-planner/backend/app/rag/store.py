"""Knowledge base: markdown documents -> chunks -> FAISS vector index -> search.

Everything returned from here is tagged source="knowledge_base" so it can never be confused
with live API data.
"""
import re
from pathlib import Path

import numpy as np

from ..domain import KnowledgeSnippet
from .embeddings import get_embedder

try:
    import faiss  # type: ignore
except ImportError:  # keeps the app usable if faiss is not installed
    faiss = None

KNOWLEDGE_DIR = Path(__file__).resolve().parent.parent / "knowledge"
MIN_SCORE = 0.05


def _parse_document(path: Path) -> list[dict]:
    """Document = small header block (kind, destination) + '## Section' parts."""
    text = path.read_text(encoding="utf-8")
    meta, body = {}, text
    if text.startswith("---"):
        _, header, body = text.split("---", 2)
        for line in header.strip().splitlines():
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()
    chunks = []
    for part in body.split("\n## ")[1:] if "\n## " in body else [body]:
        title, _, content = part.partition("\n")
        content = content.strip()
        if content:
            chunks.append({"text": f"{title.strip()}: {content}", "doc": path.name, "section": title.strip(),
                           "kind": meta.get("kind", "general"), "destination": meta.get("destination", "")})
    return chunks


class KnowledgeIndex:
    def __init__(self, folder: Path = KNOWLEDGE_DIR, embedder=None):
        self.embedder = embedder or get_embedder()
        self.chunks: list[dict] = []
        for path in sorted(folder.glob("*.md")):
            self.chunks.extend(_parse_document(path))
        texts = [c["text"] for c in self.chunks]
        self.embedder.fit(texts)
        vectors = self.embedder.embed(texts) if self.chunks else np.zeros((0, 1), "float32")
        self.vectors = vectors
        self.index = None
        if faiss is not None and len(self.chunks):
            self.index = faiss.IndexFlatIP(vectors.shape[1])  # inner product == cosine (vectors are normalised)
            self.index.add(vectors)

    def search(self, query: str, top_k: int = 3, kind: str | None = None,
               destination: str | None = None) -> list[KnowledgeSnippet]:
        if not self.chunks:
            return []
        if destination:  # the city is already a filter; keeping its name in the query only adds noise
            query = re.sub(re.escape(destination), " ", query, flags=re.IGNORECASE)
        q = self.embedder.embed([query])
        wanted = min(len(self.chunks), max(top_k * 8, 20))
        if self.index is not None:
            scores, ids = self.index.search(q, wanted)
            ranked = zip(ids[0].tolist(), scores[0].tolist())
        else:
            all_scores = (self.vectors @ q[0]).tolist()
            ranked = sorted(enumerate(all_scores), key=lambda p: -p[1])[:wanted]
        results = []
        for idx, score in ranked:
            chunk = self.chunks[idx]
            if idx < 0 or score < MIN_SCORE:
                continue
            if kind and chunk["kind"] != kind:
                continue
            if destination and chunk["destination"].lower() != destination.lower():
                continue
            results.append(KnowledgeSnippet(score=round(float(score), 3), **chunk))
            if len(results) == top_k:
                break
        return results

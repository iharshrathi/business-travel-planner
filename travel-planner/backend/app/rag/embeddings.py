"""Text -> vectors.

Default: a small, dependency-free "hashing" embedder. It works offline, is deterministic, and is good
enough for a few dozen short documents (it matches words, word stems and word pairs, weighted by how
rare they are). It does NOT understand synonyms. For true semantic search set
EMBEDDING_BACKEND=sentence-transformers and install sentence-transformers; nothing else changes.
"""
import math
import os
import re
import zlib

import numpy as np

STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "is", "are", "be", "by", "with", "at",
    "as", "it", "this", "that", "from", "you", "your", "we", "our", "can", "do", "does", "what", "how",
    "i", "me", "my", "should", "would", "when", "need", "get", "much",
}
# A few business-travel synonyms so common questions match the right document.
SYNONYMS = {"fly": "flight", "plane": "flight", "airfare": "flight", "tip": "tipping", "gratuity": "tipping",
            "socket": "plug", "adapter": "plug", "charger": "plug", "claim": "expense", "reimburse": "expense",
            "unsafe": "safety", "safe": "safety", "dangerous": "safety", "taxi": "transport", "metro": "transport",
            "subway": "transport", "limit": "maximum", "cap": "maximum", "boss": "manager", "approve": "approval",
            "approved": "approval"}


def stem(word: str) -> str:
    word = SYNONYMS.get(word, word)
    if len(word) > 4 and word.endswith("ies"):
        word = word[:-3] + "y"
    elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    for suffix in ("ing", "ed"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            word = word[: -len(suffix)]
            if len(word) > 2 and word[-1] == word[-2] and word[-1] not in "lsz":
                word = word[:-1]
            break
    if len(word) > 4 and word.endswith("e"):
        word = word[:-1]
    return SYNONYMS.get(word, word)


class HashingEmbedder:
    dim = 2048

    def __init__(self):
        self.idf: dict = {}
        self.default_idf = 1.0

    def _features(self, text: str) -> dict:
        """feature -> weight: stemmed words (1.0) and word pairs (0.5)."""
        words = [stem(w) for w in re.findall(r"[a-z0-9']+", text.lower()) if w not in STOPWORDS]
        weights: dict = {}
        for w in words:
            weights[w] = weights.get(w, 0) + 1.0
        for a, b in zip(words, words[1:]):
            weights[f"{a}_{b}"] = weights.get(f"{a}_{b}", 0) + 0.5
        return weights

    def fit(self, texts: list[str]) -> None:
        """Learn how rare each word is across the documents (rare words matter more)."""
        counts: dict = {}
        for text in texts:
            for feature in self._features(text):
                counts[feature] = counts.get(feature, 0) + 1
        n = len(texts)
        self.idf = {f: math.log((n + 1) / (c + 1)) + 1 for f, c in counts.items()}
        self.default_idf = math.log(n + 1) + 1

    def embed(self, texts: list[str]) -> np.ndarray:
        matrix = np.zeros((len(texts), self.dim), dtype="float32")
        for row, text in enumerate(texts):
            for feature, weight in self._features(text).items():
                h = zlib.crc32(feature.encode())
                sign = 1.0 if (h >> 16) & 1 else -1.0
                matrix[row, h % self.dim] += sign * (1 + math.log(weight)) * self.idf.get(feature, self.default_idf)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return matrix / norms


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer  # optional dependency

        self.model = SentenceTransformer(model_name)

    def fit(self, texts: list[str]) -> None:  # nothing to learn: the model is pre-trained
        pass

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.model.encode(texts, normalize_embeddings=True), dtype="float32")


def get_embedder():
    if os.environ.get("EMBEDDING_BACKEND", "hashing") == "sentence-transformers":
        return SentenceTransformerEmbedder(os.environ.get("EMBEDDING_MODEL", "all-MiniLM-L6-v2"))
    return HashingEmbedder()

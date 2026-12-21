from __future__ import annotations

import hashlib
import math
import re

import httpx

from app.config import settings
from app.rag.loader import normalize_text

_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_SKU_RE = re.compile(r"[a-zA-Z]+(?:-[a-zA-Z0-9]+)+")
_WORD_RE = re.compile(r"[0-9a-zA-Z\u0600-\u06FF]+")


def tokenize_for_search(text: str) -> list[str]:
    """Normalize Persian/English text and tokenize while preserving hyphenated SKUs."""
    norm = normalize_text(text).translate(_DIGIT_MAP).lower()
    tokens: list[str] = []
    for sku in _SKU_RE.findall(norm):
        tokens.append(sku)
    for word in _WORD_RE.findall(norm):
        if len(word) >= 1:
            tokens.append(word)
    return tokens


class LocalHashEmbedder:
    """Deterministic, offline L2-normalized dense embedder using word + char n-gram hashing."""

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim

    def _hash_bucket(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(digest, "little")
        idx = val % self.dim
        sign = 1.0 if ((val >> 1) & 1) == 0 else -1.0
        return idx, sign

    def embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = tokenize_for_search(text)
        if not tokens:
            return vec

        for tok in tokens:
            idx, sign = self._hash_bucket(f"w:{tok}")
            vec[idx] += sign * 1.5
            if len(tok) >= 3:
                padded = f"^{tok}$"
                for i in range(len(padded) - 2):
                    ngram = padded[i : i + 3]
                    g_idx, g_sign = self._hash_bucket(f"g:{ngram}")
                    vec[g_idx] += g_sign * 0.5

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0.0:
            vec = [v / norm for v in vec]
        return vec

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_one(t) for t in texts]


def _embed_gemini(texts: list[str]) -> list[list[float]]:
    api_key = settings.GEMINI_API_KEY.strip()
    if not api_key:
        raise ValueError("GEMINI_API_KEY is not set.")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-embedding-001:embedContent?key={api_key}"
    )
    vectors: list[list[float]] = []
    with httpx.Client(timeout=20.0) as client:
        for text in texts:
            resp = client.post(
                url,
                json={"content": {"parts": [{"text": text}]}},
            )
            resp.raise_for_status()
            vectors.append(resp.json()["embedding"]["values"])
    return vectors


def _embed_openai(texts: list[str]) -> list[list[float]]:
    api_key = settings.OPENAI_API_KEY.strip()
    if not api_key:
        raise ValueError("OPENAI_API_KEY is not set.")
    with httpx.Client(timeout=20.0) as client:
        resp = client.post(
            "https://api.openai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": "text-embedding-3-small", "input": texts},
        )
        resp.raise_for_status()
        data = resp.json()["data"]
        return [item["embedding"] for item in data]


def _embed_ollama(texts: list[str]) -> list[list[float]]:
    base = settings.OLLAMA_BASE_URL.rstrip("/")
    vectors: list[list[float]] = []
    with httpx.Client(timeout=20.0) as client:
        for text in texts:
            resp = client.post(
                f"{base}/api/embeddings",
                json={"model": "nomic-embed-text", "prompt": text},
            )
            resp.raise_for_status()
            vectors.append(resp.json()["embedding"])
    return vectors


def embed_texts(texts: list[str], provider: str | None = None) -> list[list[float]]:
    """Compute dense embeddings using the configured provider, falling back safely to local."""
    if not texts:
        return []
    selected = (provider or settings.EMBEDDING_PROVIDER or "local").strip().lower()
    try:
        if selected == "gemini" and settings.GEMINI_API_KEY.strip():
            return _embed_gemini(texts)
        if selected == "openai" and settings.OPENAI_API_KEY.strip():
            return _embed_openai(texts)
        if selected == "ollama":
            return _embed_ollama(texts)
    except Exception:
        pass
    return LocalHashEmbedder().embed_batch(texts)

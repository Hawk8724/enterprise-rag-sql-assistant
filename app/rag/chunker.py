from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class TextChunk:
    chunk_id: str
    doc_id: str
    chunk_index: int
    text: str
    char_start: int
    char_end: int


def make_chunk_id(doc_id: str, chunk_index: int) -> str:
    """Generate a deterministic hash ID so re-indexing replaces cleanly without duplicates."""
    digest = hashlib.sha256(f"{doc_id}:{chunk_index}".encode("utf-8")).hexdigest()
    return digest[:24]


def _find_split_point(text: str, start: int, hard_end: int) -> int:
    if hard_end >= len(text):
        return len(text)
    min_pos = start + max(1, (hard_end - start) // 2)
    for sep in ("\n\n", "\n", ".", "؟", "!", " "):
        idx = text.rfind(sep, min_pos, hard_end)
        if idx != -1:
            return idx + len(sep)
    return hard_end


def chunk_text(
    doc_id: str,
    text: str,
    chunk_size: int = 450,
    overlap: int = 80,
) -> list[TextChunk]:
    """Split normalized text into deterministic overlapping chunks along natural boundaries."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive.")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must satisfy 0 <= overlap < chunk_size.")

    cleaned = (text or "").strip()
    if not cleaned:
        return []

    chunks: list[TextChunk] = []
    start = 0
    chunk_idx = 0
    n = len(cleaned)

    while start < n:
        hard_end = min(n, start + chunk_size)
        end = _find_split_point(cleaned, start, hard_end)
        if end <= start:
            end = hard_end

        segment = cleaned[start:end].strip()
        if segment:
            chunks.append(
                TextChunk(
                    chunk_id=make_chunk_id(doc_id, chunk_idx),
                    doc_id=doc_id,
                    chunk_index=chunk_idx,
                    text=segment,
                    char_start=start,
                    char_end=end,
                )
            )
            chunk_idx += 1

        if end >= n:
            break

        next_start = max(start + 1, end - overlap)
        start = next_start

    return chunks

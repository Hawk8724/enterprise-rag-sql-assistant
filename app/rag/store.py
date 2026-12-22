from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import threading
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import settings
from app.rag.chunker import chunk_text
from app.rag.embeddings import embed_texts, tokenize_for_search
from app.rag.loader import load_document_bytes, load_document_file, normalize_text

_RAG_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    chunk_count INTEGER NOT NULL,
    department TEXT NOT NULL DEFAULT 'public',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    text TEXT NOT NULL,
    tokens_json TEXT NOT NULL,
    embedding_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chunks_doc_id ON chunks(doc_id, chunk_index);
"""


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


class HybridRAGStore:
    """SQLite-backed Hybrid Search store combining Okapi BM25, Dense Vectors, and RRF."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else settings.rag_db_file_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(_RAG_SCHEMA_SQL)
                # Backwards-compatible migration for existing indexes without `department`
                cols = {
                    row["name"]
                    for row in conn.execute("PRAGMA table_info(documents)").fetchall()
                }
                if "department" not in cols:
                    conn.execute(
                        "ALTER TABLE documents ADD COLUMN department TEXT NOT NULL DEFAULT 'public'"
                    )
                conn.commit()
            finally:
                conn.close()

    def ingest_text(
        self,
        doc_id: str,
        filename: str,
        raw_text: str,
        chunk_size: int | None = None,
        overlap: int | None = None,
        department: str = "public",
    ) -> dict[str, Any]:
        normalized = normalize_text(raw_text)
        if not normalized:
            raise ValueError("Cannot ingest empty document text.")

        dept = (department or "public").strip().lower() or "public"
        c_size = chunk_size if chunk_size is not None else settings.RAG_CHUNK_SIZE
        c_overlap = overlap if overlap is not None else settings.RAG_CHUNK_OVERLAP
        chunks = chunk_text(doc_id=doc_id, text=normalized, chunk_size=c_size, overlap=c_overlap)
        if not chunks:
            raise ValueError("Document produced zero chunks.")

        vectors = embed_texts([c.text for c in chunks])
        content_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
        created_at = datetime.now(timezone.utc).isoformat()

        with self._lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
                conn.execute(
                    """
                    INSERT INTO documents (doc_id, filename, content_hash, chunk_count, department, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(doc_id) DO UPDATE SET
                        filename = excluded.filename,
                        content_hash = excluded.content_hash,
                        chunk_count = excluded.chunk_count,
                        department = excluded.department,
                        created_at = excluded.created_at
                    """,
                    (doc_id, filename, content_hash, len(chunks), dept, created_at),
                )
                rows = [
                    (
                        chunk.chunk_id,
                        doc_id,
                        chunk.chunk_index,
                        chunk.text,
                        json.dumps(tokenize_for_search(chunk.text), ensure_ascii=False),
                        json.dumps(vec),
                    )
                    for chunk, vec in zip(chunks, vectors)
                ]
                conn.executemany(
                    """
                    INSERT INTO chunks (chunk_id, doc_id, chunk_index, text, tokens_json, embedding_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    rows,
                )
                conn.commit()
            finally:
                conn.close()

        return {
            "doc_id": doc_id,
            "filename": filename,
            "chunk_count": len(chunks),
            "content_hash": content_hash,
            "department": dept,
        }

    def ingest_bytes(
        self,
        filename: str,
        content: bytes,
        doc_id: str | None = None,
        department: str = "public",
    ) -> dict[str, Any]:
        extracted = load_document_bytes(filename, content)
        resolved_id = doc_id or Path(filename).stem
        return self.ingest_text(
            doc_id=resolved_id,
            filename=filename,
            raw_text=extracted,
            department=department,
        )

    def ingest_file(
        self,
        path: Path,
        doc_id: str | None = None,
        department: str = "public",
    ) -> dict[str, Any]:
        file_path = Path(path)
        extracted = load_document_file(file_path)
        resolved_id = doc_id or file_path.stem
        return self.ingest_text(
            doc_id=resolved_id,
            filename=file_path.name,
            raw_text=extracted,
            department=department,
        )

    def list_documents(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT doc_id, filename, content_hash, chunk_count, department, created_at FROM documents ORDER BY created_at DESC"
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def delete_document(self, doc_id: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def search(
        self,
        query: str,
        top_k: int = 5,
        rrf_k: int = 60,
        allowed_departments: list[str] | None = None,
        search_mode: str = "hybrid_rrf",
    ) -> list[dict[str, Any]]:
        if top_k <= 0:
            return []
        q_tokens = tokenize_for_search(query)
        if not q_tokens:
            return []
        q_vec = embed_texts([query])[0]

        with self._lock:
            conn = self._connect()
            try:
                if allowed_departments is not None:
                    normalized_depts = [
                        d.strip().lower() for d in allowed_departments if d and d.strip()
                    ]
                    if not normalized_depts:
                        return []
                    placeholders = ",".join("?" for _ in normalized_depts)
                    rows = conn.execute(
                        f"""
                        SELECT c.chunk_id, c.doc_id, d.filename, d.department, c.chunk_index, c.text, c.tokens_json, c.embedding_json
                        FROM chunks c
                        JOIN documents d ON d.doc_id = c.doc_id
                        WHERE LOWER(d.department) IN ({placeholders})
                        """,
                        normalized_depts,
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT c.chunk_id, c.doc_id, d.filename, d.department, c.chunk_index, c.text, c.tokens_json, c.embedding_json
                        FROM chunks c
                        JOIN documents d ON d.doc_id = c.doc_id
                        """
                    ).fetchall()
            finally:
                conn.close()

        if not rows:
            return []

        docs_tokens: list[list[str]] = []
        docs_vecs: list[list[float]] = []
        for r in rows:
            docs_tokens.append(json.loads(r["tokens_json"]))
            docs_vecs.append(json.loads(r["embedding_json"]))

        # --- 1. Okapi BM25 Scoring ---
        num_docs = len(docs_tokens)
        avg_dl = sum(len(t) for t in docs_tokens) / max(1, num_docs)
        df: Counter[str] = Counter()
        for toks in docs_tokens:
            for unique_tok in set(toks):
                df[unique_tok] += 1

        k1 = 1.5
        b = 0.75
        bm25_scores: list[float] = []
        unique_q = list(dict.fromkeys(q_tokens))
        for toks in docs_tokens:
            tf = Counter(toks)
            dl = len(toks)
            score = 0.0
            for qt in unique_q:
                freq = tf.get(qt, 0)
                if freq == 0:
                    continue
                n_qi = df.get(qt, 0)
                idf = math.log((num_docs - n_qi + 0.5) / (n_qi + 0.5) + 1.0)
                denom = freq + k1 * (1.0 - b + b * (dl / max(1.0, avg_dl)))
                score += idf * ((freq * (k1 + 1.0)) / denom)
            bm25_scores.append(score)

        # --- 2. Dense Cosine Similarity ---
        dense_scores = [_cosine_similarity(q_vec, vec) for vec in docs_vecs]

        # --- 3. Reciprocal Rank Fusion (RRF) ---
        bm25_order = sorted(range(num_docs), key=lambda i: bm25_scores[i], reverse=True)
        dense_order = sorted(range(num_docs), key=lambda i: dense_scores[i], reverse=True)

        bm25_ranks = {idx: rank + 1 for rank, idx in enumerate(bm25_order)}
        dense_ranks = {idx: rank + 1 for rank, idx in enumerate(dense_order)}

        scored_items: list[dict[str, Any]] = []
        for idx, row in enumerate(rows):
            rrf = 0.0
            if bm25_scores[idx] > 0.0:
                rrf += 1.0 / (rrf_k + bm25_ranks[idx])
            if dense_scores[idx] > 0.0:
                rrf += 1.0 / (rrf_k + dense_ranks[idx])

            scored_items.append(
                {
                    "chunk_id": row["chunk_id"],
                    "doc_id": row["doc_id"],
                    "filename": row["filename"],
                    "department": row["department"],
                    "chunk_index": row["chunk_index"],
                    "text": row["text"],
                    "rrf_score": round(rrf, 6),
                    "bm25_score": round(bm25_scores[idx], 4),
                    "dense_score": round(dense_scores[idx], 4),
                }
            )

        if search_mode == "bm25_only":
            scored_items.sort(key=lambda item: item["bm25_score"], reverse=True)
        elif search_mode == "vector_only":
            scored_items.sort(key=lambda item: item["dense_score"], reverse=True)
        else:
            scored_items.sort(key=lambda item: item["rrf_score"], reverse=True)
        return scored_items[:top_k]

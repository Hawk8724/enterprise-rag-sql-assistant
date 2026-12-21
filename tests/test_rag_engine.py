from __future__ import annotations

from pathlib import Path

import pytest

from app.rag.chunker import chunk_text, make_chunk_id
from app.rag.loader import load_document_bytes, normalize_text
from app.rag.sample_docs import seed_sample_documents
from app.rag.store import HybridRAGStore


def _make_minimal_pdf(text: str) -> bytes:
    """Build a minimal valid single-page PDF containing ASCII text for pypdf testing."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        ),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        (
            f"5 0 obj << /Length {len(stream)} >>\nstream\n".encode("latin-1")
            + stream
            + b"\nendstream\nendobj\n"
        ),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(out)


def test_persian_normalization() -> None:
    raw = "كالاهاي ديجي كالا و آيين نامه ي  جديد\r\n\r\n\r\nبخش دوم"
    norm = normalize_text(raw)
    assert "ي" not in norm
    assert "ك" not in norm
    assert "کالاهای دیجی کالا و آیین نامه ی جدید" in norm
    assert "\n\nبخش دوم" in norm


def test_deterministic_chunking_with_overlap() -> None:
    text = ("بند اول درباره قوانین قیمت‌گذاری است. " * 25).strip()
    c1 = chunk_text("policy", text, chunk_size=200, overlap=40)
    c2 = chunk_text("policy", text, chunk_size=200, overlap=40)
    assert len(c1) > 2
    assert c1 == c2
    assert c1[0].chunk_id == make_chunk_id("policy", 0)
    assert all(len(c.text) <= 220 for c in c1)


def test_idempotent_reingestion_no_duplicates(tmp_path: Path) -> None:
    store = HybridRAGStore(db_path=tmp_path / "rag.db")
    seed_sample_documents(store)
    first_docs = store.list_documents()
    first_total_chunks = sum(d["chunk_count"] for d in first_docs)

    seed_sample_documents(store)
    second_docs = store.list_documents()
    second_total_chunks = sum(d["chunk_count"] for d in second_docs)

    assert len(first_docs) == len(second_docs) == 2
    assert first_total_chunks == second_total_chunks


def test_hybrid_search_exact_sku_rank_1(tmp_path: Path) -> None:
    store = HybridRAGStore(db_path=tmp_path / "rag.db")
    seed_sample_documents(store)

    results = store.search("مشخصات فنی پاور TS-PW-404 چیست؟", top_k=3)
    assert len(results) > 0
    assert results[0]["doc_id"] == "product_catalog_guide"
    assert "TS-PW-404" in results[0]["text"]
    assert results[0]["bm25_score"] > 0


def test_hybrid_search_persian_policy_rank_1(tmp_path: Path) -> None:
    store = HybridRAGStore(db_path=tmp_path / "rag.db")
    seed_sample_documents(store)

    results = store.search("حداکثر تخفیف همکار و مدت گارانتی چقدر است؟", top_k=3)
    assert len(results) > 0
    assert results[0]["doc_id"] == "pricing_and_warranty_policy"
    assert ("۸ درصد" in results[0]["text"]) or ("۱۸ ماه" in results[0]["text"])


def test_pdf_ingestion_and_delete_cascade(tmp_path: Path) -> None:
    pdf_bytes = _make_minimal_pdf("Enterprise Warranty SLA 24 Months TS-X900")
    extracted = load_document_bytes("warranty_sla.pdf", pdf_bytes)
    assert "TS-X900" in extracted

    store = HybridRAGStore(db_path=tmp_path / "rag.db")
    info = store.ingest_bytes("warranty_sla.pdf", pdf_bytes, doc_id="sla_pdf")
    assert info["chunk_count"] >= 1

    hits = store.search("TS-X900", top_k=2)
    assert len(hits) == 1
    assert hits[0]["doc_id"] == "sla_pdf"

    assert store.delete_document("sla_pdf") is True
    assert store.delete_document("sla_pdf") is False
    assert store.search("TS-X900", top_k=2) == []


def test_unsupported_extension_raises() -> None:
    with pytest.raises(ValueError):
        load_document_bytes("malware.exe", b"MZ...")

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.rag.store import HybridRAGStore
from eval.evaluate_rag import run_evaluation


def test_retrieval_time_access_control_prevents_leak(tmp_path: Path) -> None:
    store = HybridRAGStore(db_path=tmp_path / "acl_rag.db")
    store.ingest_text(
        doc_id="public_faq",
        filename="public_faq.md",
        raw_text="ساعات کاری پشتیبانی شرکت شنبه تا چهارشنبه ۹ تا ۱۷ است.",
        department="public",
    )
    store.ingest_text(
        doc_id="finance_payroll",
        filename="finance_payroll.md",
        raw_text="گزارش محرمانه بودجه و پاداش سالانه واحد مالی: کد SECRET-FIN-999",
        department="finance",
    )

    # Sales user must NEVER retrieve chunks from `finance`
    sales_hits = store.search(
        "SECRET-FIN-999 بودجه مالی",
        top_k=5,
        allowed_departments=["public", "sales"],
    )
    assert all(h["doc_id"] != "finance_payroll" for h in sales_hits)
    assert all(h["department"] in {"public", "sales"} for h in sales_hits)

    # Finance user MUST retrieve the `finance` document at rank #1
    finance_hits = store.search(
        "SECRET-FIN-999 بودجه مالی",
        top_k=5,
        allowed_departments=["public", "finance"],
    )
    assert len(finance_hits) >= 1
    assert finance_hits[0]["doc_id"] == "finance_payroll"
    assert finance_hits[0]["department"] == "finance"

    # Empty allowed_departments returns no documents
    assert store.search("SECRET-FIN-999", top_k=5, allowed_departments=[]) == []


def test_legacy_documents_table_migrates_department(tmp_path: Path) -> None:
    legacy_db = tmp_path / "legacy_rag.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.executescript(
        """
        CREATE TABLE documents (
            doc_id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            chunk_count INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        INSERT INTO documents VALUES ('old_doc', 'old.md', 'abc', 1, '2026-01-01T00:00:00+00:00');
        """
    )
    conn.commit()
    conn.close()

    store = HybridRAGStore(db_path=legacy_db)
    docs = store.list_documents()
    assert len(docs) == 1
    assert docs[0]["department"] == "public"


def test_api_upload_and_chat_enforce_department_acl(tmp_path: Path) -> None:
    app = create_app(
        db_path=tmp_path / "api_demo.db",
        rag_db_path=tmp_path / "api_rag.db",
    )
    with TestClient(app) as tc:
        up = tc.post(
            "/api/documents/upload",
            data={"department": "hr"},
            files={
                "file": (
                    "hr_policy.txt",
                    "سند محرمانه منابع انسانی کد HR-CONF-777".encode("utf-8"),
                    "text/plain",
                )
            },
        )
        assert up.status_code == 201
        assert up.json()["department"] == "hr"

        public_chat = tc.post(
            "/api/chat",
            json={
                "question": "HR-CONF-777",
                "mode": "rag",
                "allowed_departments": ["public"],
            },
        )
        assert public_chat.status_code == 200
        assert all(s["doc_id"] != "hr_policy" for s in public_chat.json()["sources"])

        hr_chat = tc.post(
            "/api/chat",
            json={
                "question": "HR-CONF-777",
                "mode": "rag",
                "allowed_departments": ["public", "hr"],
            },
        )
        assert hr_chat.status_code == 200
        assert any(s["doc_id"] == "hr_policy" for s in hr_chat.json()["sources"])


def test_rag_evaluation_benchmark_meets_threshold() -> None:
    summary = run_evaluation(top_k=5)
    assert set(summary.keys()) == {"bm25_only", "vector_only", "hybrid_rrf"}
    assert summary["hybrid_rrf"]["recall_at_k"] >= 0.8
    assert summary["hybrid_rrf"]["mrr"] >= 0.7
    assert summary["hybrid_rrf"]["avg_latency_ms"] >= 0.0

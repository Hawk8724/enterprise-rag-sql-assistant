from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    app = create_app(
        db_path=tmp_path / "api_demo.db",
        rag_db_path=tmp_path / "api_rag.db",
    )
    with TestClient(app) as tc:
        yield tc


def test_health_and_ui_root(client: TestClient) -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert "provider" in body

    root = client.get("/")
    assert root.status_code == 200
    assert "Enterprise AI Assistant" in root.text


def test_chat_rag_mode(client: TestClient) -> None:
    res = client.post(
        "/api/chat",
        json={"question": "مدت گارانتی و سقف تخفیف همکار چقدر است؟", "mode": "rag"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["mode"] == "rag"
    assert len(data["sources"]) > 0
    assert ("۱۸ ماه" in data["answer"]) or ("۸ درصد" in data["answer"])


def test_chat_sql_mode_underpricing(client: TestClient) -> None:
    res = client.post(
        "/api/chat",
        json={"question": "کدام کالاها زیرفروشی دارند؟", "mode": "sql"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["mode"] == "sql"
    assert data["row_count"] > 0
    assert "SELECT" in data["sql"].upper()
    assert all(r["observed_price"] < r["approved_price"] for r in data["rows"])


def test_chat_auto_routing(client: TestClient) -> None:
    rag_res = client.post(
        "/api/chat",
        json={"question": "آیین‌نامه گارانتی و مشخصات TS-PW-404 چیست؟", "mode": "auto"},
    )
    assert rag_res.status_code == 200
    assert rag_res.json()["mode"] == "rag"

    sql_res = client.post(
        "/api/chat",
        json={"question": "پرفروش‌ترین محصولات در فروش ماه قبل کدامند؟", "mode": "auto"},
    )
    assert sql_res.status_code == 200
    assert sql_res.json()["mode"] == "sql"


def test_sql_execute_blocks_attacks_with_400(client: TestClient) -> None:
    for bad_sql in (
        "DROP TABLE products",
        "SELECT * FROM internal_audit_secrets",
        "SELECT * FROM products; DELETE FROM sales;",
    ):
        res = client.post("/api/sql/execute", json={"sql": bad_sql})
        assert res.status_code == 400


def test_document_upload_list_and_delete(client: TestClient) -> None:
    upload = client.post(
        "/api/documents/upload",
        files={"file": ("sla_notes.txt", "سند جدید گارانتی طلایی ۲۴ ماهه کد TS-GOLD-99".encode("utf-8"), "text/plain")},
    )
    assert upload.status_code == 201
    assert upload.json()["doc_id"] == "sla_notes"

    listed = client.get("/api/documents")
    assert listed.status_code == 200
    doc_ids = [d["doc_id"] for d in listed.json()["documents"]]
    assert "sla_notes" in doc_ids

    rag_hit = client.post(
        "/api/chat",
        json={"question": "TS-GOLD-99", "mode": "rag"},
    )
    assert rag_hit.status_code == 200
    assert any(s["doc_id"] == "sla_notes" for s in rag_hit.json()["sources"])

    deleted = client.delete("/api/documents/sla_notes")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True


def test_gemini_provider_payload_and_response(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gemini-key")

    captured_calls: list[dict[str, Any]] = []

    class _FakeResp:
        def __init__(self, text: str) -> None:
            self._text = text

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"candidates": [{"content": {"parts": [{"text": self._text}]}}]}

    def _fake_post(url: str, **kwargs: Any) -> _FakeResp:
        captured_calls.append({"url": url, "json": kwargs.get("json")})
        if "SELECT" in (kwargs.get("json", {}).get("system_instruction", {}).get("parts", [{}])[0].get("text", "")):
            return _FakeResp("SELECT sku, name, stock_qty FROM products ORDER BY stock_qty ASC")
        return _FakeResp("خلاصه پاسخ تولیدشده توسط Gemini")

    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> "_FakeClient":
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def post(self, url: str, **kwargs: Any) -> _FakeResp:
            return _fake_post(url, **kwargs)

    import app.llm.provider as llm_provider

    monkeypatch.setattr(llm_provider.httpx, "Client", _FakeClient)

    res = client.post(
        "/api/chat",
        json={"question": "موجودی کالاها چطور است؟", "mode": "sql"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["provider"] == "gemini"
    assert data["answer"] == "خلاصه پاسخ تولیدشده توسط Gemini"
    assert len(captured_calls) == 2
    assert "generativelanguage.googleapis.com" in captured_calls[0]["url"]
    assert "system_instruction" in captured_calls[0]["json"]


def test_admin_rbac_blocks_unauthorized_upload_and_delete(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "super-secret-admin")

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["admin_protected"] is True

    # Regular chat stays accessible without admin key
    chat_res = client.post("/api/chat", json={"question": "مدت گارانتی چقدر است؟", "mode": "rag"})
    assert chat_res.status_code == 200

    # Upload without or with wrong key -> 403
    no_key_up = client.post(
        "/api/documents/upload",
        files={"file": ("rbac_test.txt", b"RBAC test document", "text/plain")},
    )
    assert no_key_up.status_code == 403

    bad_key_up = client.post(
        "/api/documents/upload",
        headers={"X-Admin-Key": "wrong"},
        files={"file": ("rbac_test.txt", b"RBAC test document", "text/plain")},
    )
    assert bad_key_up.status_code == 403

    # Upload with valid key -> 201
    ok_up = client.post(
        "/api/documents/upload",
        headers={"X-Admin-Key": "super-secret-admin"},
        files={"file": ("rbac_test.txt", b"RBAC test document", "text/plain")},
    )
    assert ok_up.status_code == 201

    # Delete without / wrong key -> 403
    assert client.delete("/api/documents/rbac_test").status_code == 403
    assert client.delete("/api/documents/rbac_test", headers={"X-Admin-Key": "wrong"}).status_code == 403

    # Delete with valid key -> 200
    ok_del = client.delete(
        "/api/documents/rbac_test",
        headers={"X-Admin-Key": "super-secret-admin"},
    )
    assert ok_del.status_code == 200
    assert ok_del.json()["deleted"] is True


def test_schema_endpoint_masks_internal_tables(client: TestClient) -> None:
    res = client.get("/api/schema")
    assert res.status_code == 200
    data = res.json()
    names = {t["name"] for t in data["tables"]}
    assert names == {"products", "sales", "price_monitoring"}
    assert "internal_audit_secrets" not in names
    assert all(t["row_count"] > 0 and len(t["columns"]) > 0 for t in data["tables"])


def test_eval_endpoint_returns_retrieval_comparison(client: TestClient) -> None:
    res = client.get("/api/eval?top_k=5")
    assert res.status_code == 200
    data = res.json()
    assert data["top_k"] == 5
    results = data["results"]
    assert set(results.keys()) >= {"bm25_only", "vector_only", "hybrid_rrf"}
    assert 0.0 <= results["hybrid_rrf"]["recall_at_k"] <= 1.0


def test_openai_custom_base_url_for_freeai(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "LLM_PROVIDER", "openai")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-freeai-key")
    monkeypatch.setattr(settings, "OPENAI_BASE_URL", "https://www.freeai.com/api/v1")
    monkeypatch.setattr(settings, "OPENAI_MODEL", "auto/coding:free")

    seen_urls: list[str] = []

    class _FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"choices": [{"message": {"content": "پاسخ تست FreeAI"}}]}

    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> "_FakeClient":
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def post(self, url: str, **kwargs: Any) -> _FakeResp:
            seen_urls.append(url)
            return _FakeResp()

    import app.llm.provider as llm_provider

    monkeypatch.setattr(llm_provider.httpx, "Client", _FakeClient)

    res = client.post(
        "/api/chat",
        json={"question": "مدت گارانتی چقدر است؟", "mode": "rag"},
    )
    assert res.status_code == 200
    assert res.json()["provider"] == "openai"
    assert res.json()["answer"] == "پاسخ تست FreeAI"
    assert seen_urls == ["https://www.freeai.com/api/v1/chat/completions"]


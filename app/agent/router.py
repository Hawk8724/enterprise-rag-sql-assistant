from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import settings
from app.llm.provider import (
    generate_sql_for_question,
    synthesize_rag_answer,
    synthesize_sql_answer,
)
from app.rag.loader import normalize_text
from app.rag.store import HybridRAGStore
from app.sql_engine.executor import execute_readonly_sql, get_safe_schema_ddl

_SQL_HINTS = (
    "فروش",
    "پرفروش",
    "زیرفروشی",
    "موجودی",
    "انبار",
    "قیمت",
    "تعداد",
    "مجموع",
    "شهر",
    "دیجی",
    "ترب",
    "تکنولایف",
    "تکنوسان",
    "sql",
    "sales",
    "stock",
    "price",
    "revenue",
    "underpric",
)

_RAG_HINTS = (
    "آیین",
    "قانون",
    "قوانین",
    "سقف",
    "گارانتی",
    "تخفیف",
    "مشخصات",
    "کاتالوگ",
    "سند",
    "اسناد",
    "pdf",
    "warranty",
    "policy",
    "spec",
)


def route_mode(question: str, requested_mode: str = "auto") -> str:
    """Select execution route (`rag` or `sql`) based on explicit choice or intent hints."""
    norm_mode = (requested_mode or "auto").strip().lower()
    if norm_mode in {"rag", "sql"}:
        return norm_mode

    q = normalize_text(question).lower()
    rag_score = sum(1 for kw in _RAG_HINTS if kw in q)
    sql_score = sum(1 for kw in _SQL_HINTS if kw in q)

    if sql_score > rag_score:
        return "sql"
    return "rag"


def ask_assistant(
    question: str,
    mode: str = "auto",
    top_k: int = 4,
    db_path: Path | None = None,
    rag_store: HybridRAGStore | None = None,
    allowed_departments: list[str] | None = None,
) -> dict[str, Any]:
    """Execute either the Safe SQL pipeline or Hybrid RAG pipeline and return structured results."""
    selected_mode = route_mode(question, mode)

    if selected_mode == "sql":
        ddl = get_safe_schema_ddl()
        raw_sql, gen_provider = generate_sql_for_question(question, ddl)
        exec_res = execute_readonly_sql(
            raw_sql,
            db_path=db_path,
            dialect=settings.SQL_DIALECT,
            max_rows=settings.SQL_MAX_ROWS,
        )
        answer, ans_provider = synthesize_sql_answer(
            question, exec_res["sanitized_sql"], exec_res["rows"]
        )
        provider = ans_provider if ans_provider != "mock" else gen_provider
        return {
            "mode": "sql",
            "provider": provider,
            "answer": answer,
            "sql": exec_res["sanitized_sql"],
            "columns": exec_res["columns"],
            "rows": exec_res["rows"],
            "row_count": exec_res["row_count"],
            "sources": [],
        }

    store = rag_store if rag_store is not None else HybridRAGStore()
    chunks = store.search(
        question,
        top_k=top_k,
        allowed_departments=allowed_departments,
    )
    answer, provider = synthesize_rag_answer(question, chunks)
    return {
        "mode": "rag",
        "provider": provider,
        "answer": answer,
        "sql": None,
        "columns": [],
        "rows": [],
        "row_count": 0,
        "sources": chunks,
    }

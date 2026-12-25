from __future__ import annotations

import json
from typing import Any

import httpx

from app.config import settings
from app.rag.loader import normalize_text


def _call_gemini(system_prompt: str, user_prompt: str) -> str:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.GEMINI_MODEL}:generateContent?key={settings.GEMINI_API_KEY.strip()}"
    )
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {"temperature": 0.1},
    }
    with httpx.Client(timeout=25.0) as client:
        resp = client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"].strip()


def _call_openai(system_prompt: str, user_prompt: str) -> str:
    base = settings.OPENAI_BASE_URL.rstrip("/")
    with httpx.Client(timeout=25.0) as client:
        resp = client.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY.strip()}"},
            json={
                "model": settings.OPENAI_MODEL,
                "temperature": 0.1,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
        )
        resp.raise_for_status()
        data = resp.json()
    return data["choices"][0]["message"]["content"].strip()


def _call_anthropic(system_prompt: str, user_prompt: str) -> str:
    with httpx.Client(timeout=25.0) as client:
        resp = client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": settings.ANTHROPIC_API_KEY.strip(),
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": settings.ANTHROPIC_MODEL,
                "max_tokens": 1024,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            },
        )
        resp.raise_for_status()
        data = resp.json()
    return data["content"][0]["text"].strip()


def _call_ollama(system_prompt: str, user_prompt: str) -> str:
    base = settings.OLLAMA_BASE_URL.rstrip("/")
    with httpx.Client(timeout=30.0) as client:
        resp = client.post(
            f"{base}/api/chat",
            json={
                "model": settings.OLLAMA_MODEL,
                "stream": False,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
        )
        resp.raise_for_status()
        data = resp.json()
    return data["message"]["content"].strip()


def call_llm(system_prompt: str, user_prompt: str) -> tuple[str, str]:
    """Call the configured LLM provider and return `(text, provider_used)`."""
    provider = settings.active_provider
    if provider == "gemini":
        return _call_gemini(system_prompt, user_prompt), "gemini"
    if provider == "openai":
        return _call_openai(system_prompt, user_prompt), "openai"
    if provider == "anthropic":
        return _call_anthropic(system_prompt, user_prompt), "anthropic"
    if provider == "ollama":
        return _call_ollama(system_prompt, user_prompt), "ollama"
    return "", "mock"


def _mock_sql_for_question(question: str) -> str:
    q = normalize_text(question).lower()
    if any(k in q for k in ("زیرفروشی", "کمتر از مصوب", "ارزان", "underpric", "violation")):
        return (
            "SELECT p.sku, p.name, p.approved_price, m.marketplace, m.seller_name, "
            "m.observed_price, (p.approved_price - m.observed_price) AS diff "
            "FROM products p JOIN price_monitoring m ON m.product_id = p.id "
            "WHERE m.observed_price < p.approved_price "
            "ORDER BY diff DESC"
        )
    if any(k in q for k in ("پرفروش", "فروش", "شهر", "درآمد", "sales", "revenue", "top")):
        return (
            "SELECT p.sku, p.name, SUM(s.quantity) AS total_qty, "
            "SUM(s.quantity * s.unit_price) AS total_revenue "
            "FROM sales s JOIN products p ON p.id = s.product_id "
            "GROUP BY p.id, p.sku, p.name "
            "ORDER BY total_qty DESC"
        )
    if any(k in q for k in ("موجودی", "انبار", "stock", "inventory")):
        return (
            "SELECT sku, name, category, stock_qty, approved_price "
            "FROM products ORDER BY stock_qty ASC"
        )
    if any(k in q for k in ("دیجی", "تکنولایف", "ترب", "تکنوسان", "فروشگاه", "marketplace", "قیمت")):
        return (
            "SELECT p.sku, p.name, p.approved_price, m.marketplace, m.seller_name, m.observed_price "
            "FROM price_monitoring m JOIN products p ON p.id = m.product_id "
            "ORDER BY m.observed_price ASC"
        )
    return "SELECT sku, name, category, approved_price, stock_qty FROM products ORDER BY id ASC"


def generate_sql_for_question(question: str, schema_ddl: str) -> tuple[str, str]:
    """Generate a single read-only SQL query for the user's question."""
    if settings.active_provider != "mock":
        system_prompt = (
            f"You are a senior SQL data analyst. Output ONLY a single valid {settings.SQL_DIALECT} "
            "SELECT query with no explanation or markdown. Only use tables in the provided schema."
        )
        user_prompt = f"Schema:\n{schema_ddl}\n\nQuestion:\n{question}"
        try:
            sql_text, used = call_llm(system_prompt, user_prompt)
            if sql_text:
                return sql_text, used
        except Exception:
            pass
    return _mock_sql_for_question(question), "mock"


def synthesize_rag_answer(question: str, chunks: list[dict[str, Any]]) -> tuple[str, str]:
    """Synthesize a grounded answer from retrieved RAG chunks."""
    if not chunks:
        return "مورد مرتبطی در اسناد بارگذاری‌شده یافت نشد.", settings.active_provider

    if settings.active_provider != "mock":
        context = "\n\n".join(
            f"[{c['filename']} | تکه {c['chunk_index'] + 1}]\n{c['text']}" for c in chunks
        )
        system_prompt = (
            "You are a precise enterprise assistant. Answer the question in Persian using ONLY "
            "the provided context snippets and cite the source filenames. If missing, say so."
        )
        user_prompt = f"Context:\n{context}\n\nQuestion: {question}"
        try:
            answer, used = call_llm(system_prompt, user_prompt)
            if answer:
                return answer, used
        except Exception:
            pass

    lines = ["بر اساس اسناد سازمانی، موارد مرتبط زیر یافت شد:"]
    for idx, c in enumerate(chunks[:3], start=1):
        lines.append(f"{idx}. [{c['filename']}]: {c['text']}")
    return "\n".join(lines), "mock"


def synthesize_sql_answer(
    question: str, sql: str, rows: list[dict[str, Any]]
) -> tuple[str, str]:
    """Summarize SQL query results cleanly in Persian."""
    if not rows:
        return "هیچ رکوردی مطابق با پرسش شما در دیتابیس یافت نشد.", settings.active_provider

    if settings.active_provider != "mock":
        preview = json.dumps(rows[:15], ensure_ascii=False)
        system_prompt = (
            "You are a data analyst. Summarize the SQL query results concisely in Persian "
            "based strictly on the returned rows."
        )
        user_prompt = f"Question: {question}\nSQL: {sql}\nRows: {preview}"
        try:
            answer, used = call_llm(system_prompt, user_prompt)
            if answer:
                return answer, used
        except Exception:
            pass

    summary_parts = [f"تعداد {len(rows)} نتیجه از دیتابیس بازیابی شد:"]
    for row in rows[:5]:
        summary_parts.append("• " + " | ".join(f"{k}: {v}" for k, v in row.items()))
    return "\n".join(summary_parts), "mock"

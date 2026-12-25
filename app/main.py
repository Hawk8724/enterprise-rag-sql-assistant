from __future__ import annotations

import secrets
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.agent.router import ask_assistant
from app.config import settings
from app.db.seed import init_demo_db
from app.rag.sample_docs import seed_sample_documents
from app.rag.store import HybridRAGStore
from app.sql_engine.executor import execute_readonly_sql
from app.sql_engine.guard import ALLOWED_TABLES, SQLSecurityError

STATIC_DIR = Path(__file__).resolve().parent / "static"
_EVAL_CACHE: dict[int, dict[str, dict[str, object]]] = {}


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    mode: Literal["auto", "rag", "sql"] = "auto"
    top_k: int = Field(default=4, ge=1, le=20)
    allowed_departments: list[str] | None = None


class SQLRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=5000)


def require_admin(x_admin_key: str | None = Header(default=None, alias="X-Admin-Key")) -> None:
    """Enforce Admin RBAC on document mutations when `ADMIN_API_KEY` is configured."""
    expected = settings.ADMIN_API_KEY.strip()
    if not expected:
        return
    if not secrets.compare_digest(x_admin_key or "", expected):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required.",
        )


def create_app(
    db_path: Path | None = None,
    rag_db_path: Path | None = None,
) -> FastAPI:
    resolved_db = Path(db_path) if db_path is not None else settings.db_file_path
    resolved_rag_db = Path(rag_db_path) if rag_db_path is not None else settings.rag_db_file_path

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        init_demo_db(db_path=resolved_db)
        store = HybridRAGStore(db_path=resolved_rag_db)
        if not store.list_documents():
            seed_sample_documents(store)
        application.state.db_path = resolved_db
        application.state.rag_store = store
        yield

    application = FastAPI(
        title="Enterprise RAG & Safe SQL Assistant",
        version="1.0.0",
        lifespan=lifespan,
    )

    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    application.mount(
        "/static",
        StaticFiles(directory=str(STATIC_DIR), check_dir=False),
        name="static",
    )

    @application.get("/", include_in_schema=False)
    async def index():
        index_file = STATIC_DIR / "index.html"
        if index_file.is_file():
            return FileResponse(index_file)
        return JSONResponse({"status": "ok"})

    @application.get("/api/health")
    async def health() -> dict[str, object]:
        provider = settings.active_provider
        model_map = {
            "gemini": settings.GEMINI_MODEL,
            "openai": settings.OPENAI_MODEL,
            "anthropic": settings.ANTHROPIC_MODEL,
            "ollama": settings.OLLAMA_MODEL,
        }
        return {
            "status": "ok",
            "provider": provider,
            "model": model_map.get(provider, "offline"),
            "sql_dialect": settings.SQL_DIALECT,
            "admin_protected": bool(settings.ADMIN_API_KEY.strip()),
        }

    @application.get("/api/schema")
    async def get_schema() -> dict[str, object]:
        """Expose allowlisted tables, columns, and row counts (read-only, masks internal tables)."""
        target_db: Path = application.state.db_path
        resolved = target_db.resolve()
        if not resolved.is_file():
            raise HTTPException(status_code=404, detail="Database not found.")

        ro_uri = f"{resolved.as_uri()}?mode=ro"
        tables: list[dict[str, object]] = []
        conn = sqlite3.connect(ro_uri, uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            for tbl in sorted(ALLOWED_TABLES):
                cols_raw = conn.execute(f"PRAGMA table_info({tbl})").fetchall()
                row_count = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
                tables.append(
                    {
                        "name": tbl,
                        "row_count": int(row_count),
                        "columns": [
                            {
                                "name": str(c["name"]),
                                "type": str(c["type"]),
                                "pk": bool(c["pk"]),
                            }
                            for c in cols_raw
                        ],
                    }
                )
        finally:
            conn.close()

        return {
            "dialect": settings.SQL_DIALECT,
            "max_rows": settings.SQL_MAX_ROWS,
            "tables": tables,
        }

    @application.get("/api/eval")
    async def get_eval_metrics(top_k: int = 5) -> dict[str, object]:
        """Run and cache golden-set retrieval evaluation (BM25 vs Vector vs Hybrid RRF)."""
        bounded_k = max(1, min(10, int(top_k)))
        if bounded_k not in _EVAL_CACHE:
            from eval.evaluate_rag import run_evaluation

            _EVAL_CACHE[bounded_k] = run_evaluation(top_k=bounded_k)
        return {"top_k": bounded_k, "results": _EVAL_CACHE[bounded_k]}

    @application.post("/api/chat")
    async def chat(req: ChatRequest) -> dict:
        store: HybridRAGStore = application.state.rag_store
        target_db: Path = application.state.db_path
        try:
            return ask_assistant(
                question=req.question,
                mode=req.mode,
                top_k=req.top_k,
                db_path=target_db,
                rag_store=store,
                allowed_departments=req.allowed_departments,
            )
        except SQLSecurityError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/api/sql/execute")
    async def sql_execute(req: SQLRequest) -> dict:
        target_db: Path = application.state.db_path
        try:
            return execute_readonly_sql(
                req.sql,
                db_path=target_db,
                dialect=settings.SQL_DIALECT,
                max_rows=settings.SQL_MAX_ROWS,
            )
        except SQLSecurityError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.get("/api/documents")
    async def list_documents() -> dict:
        store: HybridRAGStore = application.state.rag_store
        return {"documents": store.list_documents()}

    @application.post(
        "/api/documents/upload",
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_admin)],
    )
    async def upload_document(
        file: UploadFile = File(...),
        department: str = Form("public"),
    ) -> dict:
        store: HybridRAGStore = application.state.rag_store
        filename = file.filename or "document.txt"
        content = await file.read()
        try:
            return store.ingest_bytes(
                filename=filename,
                content=content,
                department=department,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.delete("/api/documents/{doc_id}", dependencies=[Depends(require_admin)])
    async def delete_document(doc_id: str) -> dict:
        store: HybridRAGStore = application.state.rag_store
        if not store.delete_document(doc_id):
            raise HTTPException(status_code=404, detail="Document not found.")
        return {"deleted": True, "doc_id": doc_id}

    return application


app = create_app()

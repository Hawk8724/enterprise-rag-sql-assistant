# Enterprise RAG & Safe Text-to-SQL AI Assistant

A production-oriented **Enterprise AI Assistant** built with **Python, FastAPI, SQLGlot, and Hybrid RAG (Okapi BM25 + Dense Embeddings + Reciprocal Rank Fusion)** featuring Defense-in-Depth SQL security, multi-provider LLM support (**Google Gemini, OpenAI, Anthropic Claude, Ollama, and offline Mock mode**), Admin RBAC, and a minimal Persian RTL web interface.

---

## Architecture

```mermaid
flowchart LR
    UI["Minimal RTL Web UI"] --> API["FastAPI Backend"]
    API -->|"Intent Router (auto / rag / sql)"| Router{"Route"}

    Router -->|"Policy & Catalog"| RAG["Hybrid RAG Store"]
    RAG --> BM25["Okapi BM25"]
    RAG --> Vec["Dense Cosine Embeddings"]
    BM25 --> RRF["Reciprocal Rank Fusion (RRF)"]
    Vec --> RRF
    RRF --> LLM["LLM Synthesizer (Gemini / Claude / OpenAI / Ollama / Mock)"]

    Router -->|"Sales & Price Analytics"| SQLGen["LLM Text-to-SQL"]
    SQLGen --> Guard["SQLGlot AST Guard"]
    Guard -->|"SELECT + Allowlist + LIMIT"| RO["Read-Only SQLite (?mode=ro)"]
    RO --> LLM
```

---

## Key Features & Engineering Highlights

- **Hybrid RAG Engine (`app/rag/`):**
  - Supports `.pdf` (`pypdf`), `.md`, and `.txt` ingestion with Persian/Arabic character normalization (`ي/ك/ة` → `ی/ک/ه`).
  - Deterministic boundary-aware chunking with overlap and SHA-256 chunk IDs for idempotent re-indexing (zero duplicate chunks).
  - Combines **Okapi BM25** (exact SKU & keyword matching) with **Dense Vector Cosine Similarity** merged via **Reciprocal Rank Fusion (`rrf_k=60`)**.
- **Defense-in-Depth Safe Text-to-SQL (`app/sql_engine/`):**
  - **Schema Masking:** Sensitive internal tables (`internal_audit_secrets`) are excluded from the DDL exposed to the LLM.
  - **SQLGlot AST Validation:** Rejects non-`SELECT` statements (`DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `CREATE`), stacked queries, `PRAGMA`/`ATTACH`, and any table outside `ALLOWED_TABLES`, while clamping `LIMIT` to `SQL_MAX_ROWS` (`100`). Supports `sqlite` and `tsql` dialects.
  - **Read-Only Connection:** Database queries execute over a strict `?mode=ro` SQLite URI.
- **Admin RBAC (`app/main.py`):**
  - Document upload (`POST /api/documents/upload`) and deletion (`DELETE /api/documents/{doc_id}`) are protected by `X-Admin-Key` constant-time verification when `ADMIN_API_KEY` is configured.
- **Multi-Provider LLM (`app/llm/provider.py`):**
  - Unified adapter for **Google Gemini (`gemini-2.5-flash`)**, **OpenAI**, **Anthropic Claude**, **Ollama**, and deterministic **Mock** fallback for offline testing.

---

## Quick Start

### 1. Local Python Setup

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

Open `http://127.0.0.1:8010` in your browser.

### 2. Using Google Gemini (Optional)

In `.env`:

```env
LLM_PROVIDER=gemini
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-2.5-flash
ADMIN_API_KEY=your_admin_secret
```

### 3. Docker Compose

```bash
cp .env.example .env
docker compose up --build
```

To include a local Ollama container:

```bash
docker compose --profile local-llm up --build
```

---

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Health status, active LLM provider/model, and RBAC flag |
| `GET` | `/api/schema` | Read-only allowlisted schema & row counts (masks internal tables) |
| `GET` | `/api/eval` | Golden-set retrieval benchmark (`bm25_only` vs `vector_only` vs `hybrid_rrf`) |
| `POST` | `/api/chat` | Smart chat (`mode`: `auto` \| `rag` \| `sql`, `allowed_departments`) |
| `POST` | `/api/sql/execute` | Direct read-only SQL execution guarded by `SQLGlot` |
| `GET` | `/api/documents` | List indexed RAG documents |
| `POST` | `/api/documents/upload` | Ingest `.pdf`, `.md`, or `.txt` (Admin RBAC) |
| `DELETE` | `/api/documents/{doc_id}` | Delete document & cascade chunks (Admin RBAC) |

---

## Automated & Red-Team Tests

```powershell
.\.venv\Scripts\python -m pytest -v
```

Covers SQLGlot AST injection/exfiltration Red-Team tests, read-only DB enforcement, Persian normalization, Hybrid BM25 + RRF ranking, PDF ingestion, Gemini API payload/response handling, and Admin RBAC (`403` enforcement).

---

## Contributing

Contributions are welcome! Please open a pull request from a feature branch and ensure tests pass before merging:

```powershell
.\.venv\Scripts\python -m pytest -v
```

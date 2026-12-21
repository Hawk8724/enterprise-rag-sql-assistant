from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from app.config import settings
from app.sql_engine.guard import validate_and_sanitize_sql

_SAFE_SCHEMA_DDL = """-- Allowed tables only (sensitive/internal tables are masked)
CREATE TABLE products (
    id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    approved_price INTEGER NOT NULL,
    cost_price INTEGER NOT NULL,
    stock_qty INTEGER NOT NULL
);

CREATE TABLE sales (
    id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL, -- references products(id)
    channel TEXT NOT NULL,       -- 'B2C_Online' or 'B2B_Partner'
    quantity INTEGER NOT NULL,
    unit_price INTEGER NOT NULL,
    sale_date TEXT NOT NULL,     -- YYYY-MM-DD
    city TEXT NOT NULL
);

CREATE TABLE price_monitoring (
    id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL, -- references products(id)
    marketplace TEXT NOT NULL,   -- 'Digikala', 'Technolife', 'Torob', 'Technosun'
    seller_name TEXT NOT NULL,
    observed_price INTEGER NOT NULL,
    checked_at TEXT NOT NULL
);"""


def get_safe_schema_ddl() -> str:
    """Return DDL for allowlisted tables only, masking internal/sensitive tables."""
    return _SAFE_SCHEMA_DDL


def execute_readonly_sql(
    raw_sql: str,
    db_path: Path | None = None,
    dialect: str = "sqlite",
    max_rows: int = 100,
) -> dict[str, Any]:
    """Validate SQL via SQLGlot guard and execute against a read-only SQLite URI."""
    sanitized_sql = validate_and_sanitize_sql(raw_sql, dialect=dialect, max_rows=max_rows)
    resolved_path = (Path(db_path) if db_path is not None else settings.db_file_path).resolve()

    if not resolved_path.is_file():
        raise FileNotFoundError(f"Database file not found: {resolved_path}")

    ro_uri = f"{resolved_path.as_uri()}?mode=ro"
    conn = sqlite3.connect(ro_uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        cursor = conn.execute(sanitized_sql)
        fetched = cursor.fetchall()
        columns = [desc[0] for desc in (cursor.description or [])]
        rows = [dict(row) for row in fetched]
        return {
            "sanitized_sql": sanitized_sql,
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
        }
    finally:
        conn.close()

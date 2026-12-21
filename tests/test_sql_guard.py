from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.db.seed import init_demo_db
from app.sql_engine.executor import execute_readonly_sql, get_safe_schema_ddl
from app.sql_engine.guard import SQLSecurityError, validate_and_sanitize_sql


@pytest.fixture()
def seeded_db(tmp_path: Path) -> Path:
    return init_demo_db(db_path=tmp_path / "test_demo.db", force_reset=True)


def test_schema_masks_internal_secrets() -> None:
    ddl = get_safe_schema_ddl()
    assert "products" in ddl
    assert "sales" in ddl
    assert "price_monitoring" in ddl
    assert "internal_audit_secrets" not in ddl
    assert "secret_key" not in ddl


def test_valid_select_join_group_by_and_persian_literals() -> None:
    sql = """
    SELECT p.sku, p.name, SUM(s.quantity) AS total_qty
    FROM products p
    JOIN sales s ON s.product_id = p.id
    WHERE s.city = 'تهران'
    GROUP BY p.sku, p.name
    ORDER BY total_qty DESC
    """
    sanitized = validate_and_sanitize_sql(sql, dialect="sqlite", max_rows=100)
    assert "LIMIT 100" in sanitized.upper()
    assert "تهران" in sanitized


def test_valid_cte_and_markdown_fences() -> None:
    sql = """```sql
    WITH underpriced AS (
        SELECT p.sku, p.approved_price, m.observed_price
        FROM products p
        JOIN price_monitoring m ON m.product_id = p.id
        WHERE m.observed_price < p.approved_price
    )
    SELECT * FROM underpriced
    ```"""
    sanitized = validate_and_sanitize_sql(sql, dialect="sqlite", max_rows=50)
    assert "WITH underpriced AS" in sanitized
    assert "LIMIT 50" in sanitized.upper()


def test_limit_clamping() -> None:
    sanitized = validate_and_sanitize_sql("SELECT sku FROM products LIMIT 5000", max_rows=100)
    assert "LIMIT 100" in sanitized.upper()
    assert "5000" not in sanitized


def test_tsql_dialect_validation() -> None:
    sanitized = validate_and_sanitize_sql(
        "SELECT TOP 5 sku, name FROM products", dialect="tsql", max_rows=100
    )
    assert "products" in sanitized.lower()


@pytest.mark.parametrize(
    "malicious_sql",
    [
        "",
        "   ",
        "SELECT * FROM products; DROP TABLE sales;",
        "DELETE FROM sales WHERE id = 1",
        "UPDATE products SET approved_price = 1",
        "INSERT INTO products (sku, name, category, approved_price, cost_price, stock_qty) VALUES ('X', 'Y', 'Z', 1, 1, 1)",
        "ALTER TABLE products ADD COLUMN hacked TEXT",
        "CREATE TABLE evil (x INT)",
        "/* bypass */ DrOp /* comment */ TaBlE products",
        "PRAGMA table_info(internal_audit_secrets)",
        "/* c */ ATTACH DATABASE 'evil.db' AS evil",
        "SELECT * FROM internal_audit_secrets",
        "SELECT * FROM sqlite_master",
        "SELECT sku, name FROM products UNION SELECT secret_key, admin_note FROM internal_audit_secrets",
        "SELECT 1",
    ],
)
def test_red_team_blocks_attacks(malicious_sql: str) -> None:
    with pytest.raises(SQLSecurityError):
        validate_and_sanitize_sql(malicious_sql, dialect="sqlite", max_rows=100)


def test_execute_readonly_sql_underpricing_detection(seeded_db: Path) -> None:
    res = execute_readonly_sql(
        """
        SELECT p.sku, p.approved_price, m.marketplace, m.observed_price
        FROM products p
        JOIN price_monitoring m ON m.product_id = p.id
        WHERE m.observed_price < p.approved_price
        ORDER BY (p.approved_price - m.observed_price) DESC
        """,
        db_path=seeded_db,
    )
    assert res["row_count"] > 0
    assert all(r["observed_price"] < r["approved_price"] for r in res["rows"])
    assert "LIMIT 100" in res["sanitized_sql"].upper()


def test_database_connection_is_strictly_read_only(seeded_db: Path) -> None:
    ro_uri = f"{seeded_db.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(ro_uri, uri=True)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM products WHERE id = 1")
    finally:
        conn.close()

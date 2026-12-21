from __future__ import annotations

import re

import sqlglot
from sqlglot import exp

ALLOWED_TABLES: frozenset[str] = frozenset({"products", "sales", "price_monitoring"})

FORBIDDEN_AST_NODES: tuple[type[exp.Expression], ...] = tuple(
    node
    for node_name in (
        "Drop",
        "Delete",
        "Update",
        "Insert",
        "Alter",
        "Create",
        "Command",
        "Merge",
        "Transaction",
        "Commit",
        "Rollback",
        "Pragma",
        "Attach",
        "Detach",
    )
    if (node := getattr(exp, node_name, None)) is not None
)

_FORBIDDEN_DIRECTIVE_RE = re.compile(
    r"^\s*(?:--[^\n]*\n\s*|/\*.*?\*/\s*)*(PRAGMA|ATTACH|DETACH|VACUUM)\b",
    re.IGNORECASE | re.DOTALL,
)
_FENCE_RE = re.compile(r"^```(?:sql)?\s*(.*?)\s*```$", re.IGNORECASE | re.DOTALL)


class SQLSecurityError(ValueError):
    """Raised when a generated SQL query violates read-only or allowlist rules."""


def _strip_markdown_fences(raw_sql: str) -> str:
    text = (raw_sql or "").strip()
    match = _FENCE_RE.match(text)
    if match:
        text = match.group(1).strip()
    return text


def _clamp_or_set_limit(node: exp.Expression, max_rows: int) -> exp.Expression:
    limit_node = node.args.get("limit")
    if limit_node is None:
        return node.limit(max_rows)  # type: ignore[attr-defined]

    limit_expr = getattr(limit_node, "expression", None)
    if isinstance(limit_expr, exp.Literal) and limit_expr.is_int:
        try:
            requested = int(limit_expr.this)
            if requested <= 0 or requested > max_rows:
                return node.limit(max_rows)  # type: ignore[attr-defined]
        except ValueError:
            return node.limit(max_rows)  # type: ignore[attr-defined]
    else:
        return node.limit(max_rows)  # type: ignore[attr-defined]
    return node


def validate_and_sanitize_sql(
    raw_sql: str,
    dialect: str = "sqlite",
    max_rows: int = 100,
) -> str:
    """Validate LLM-generated SQL via SQLGlot AST inspection and enforce read-only bounds."""
    if max_rows <= 0:
        raise SQLSecurityError("max_rows must be positive.")

    cleaned = _strip_markdown_fences(raw_sql)
    if not cleaned:
        raise SQLSecurityError("Empty SQL query is not permitted.")

    if _FORBIDDEN_DIRECTIVE_RE.match(cleaned):
        raise SQLSecurityError("Security Violation: Administrative SQL directives are forbidden.")

    try:
        expressions = sqlglot.parse(cleaned, read=dialect)
    except Exception as exc:
        raise SQLSecurityError(f"Syntax Error: Failed to parse SQL ({exc}).") from exc

    expressions = [e for e in expressions if e is not None]
    if len(expressions) != 1:
        raise SQLSecurityError("Security Violation: Multiple SQL statements are not allowed.")

    ast = expressions[0]

    for node in ast.walk():
        if isinstance(node, FORBIDDEN_AST_NODES):
            raise SQLSecurityError(
                f"Security Violation: Statement or clause {type(node).__name__} is forbidden."
            )

    if not isinstance(ast, (exp.Select, exp.Union)):
        raise SQLSecurityError(
            f"Security Violation: Only SELECT queries are permitted (got {type(ast).__name__})."
        )

    cte_names = {
        cte.alias_or_name.strip().lower()
        for cte in ast.find_all(exp.CTE)
        if cte.alias_or_name
    }

    referenced_tables: set[str] = set()
    for table in ast.find_all(exp.Table):
        t_name = (table.name or "").strip().strip('"`[]').lower()
        if not t_name or t_name in cte_names:
            continue
        referenced_tables.add(t_name)

    if not referenced_tables:
        raise SQLSecurityError("Security Violation: Query must reference at least one allowed table.")

    unauthorized = referenced_tables - ALLOWED_TABLES
    if unauthorized:
        raise SQLSecurityError(
            f"Security Violation: Access to unauthorized table(s): {sorted(unauthorized)}"
        )

    ast = _clamp_or_set_limit(ast, max_rows)
    return ast.sql(dialect=dialect)

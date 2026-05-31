"""AST-based SQL allowlist validation for LLM-generated queries.

Uses sqlglot to parse into an AST and walk every node. A belt-and-suspenders
regex pre-scan catches forbidden patterns even when sqlglot represents them
as typed Func subclasses rather than exp.Anonymous.

Allowed:
  SELECT, WITH ... SELECT
  JOIN, WHERE, GROUP BY, ORDER BY, LIMIT (≤ MAX_LIMIT)
  Aggregate functions (SUM, COUNT, AVG, MIN, MAX, ...)
  Arithmetic, CASE WHEN, COALESCE, ROUND, CAST
  ST_AsGeoJSON and other spatial functions
  read_parquet(<known URL>) — only the two catalog Parquet files

Forbidden:
  Semicolons (multi-statement)
  INSERT, UPDATE, DELETE, DROP, CREATE, COPY, ATTACH, DETACH, COMMAND
  read_csv, read_json, read_text, read_ndjson, glob, parquet_scan
  read_parquet(<URL not in allowlist>)
  information_schema.*, duckdb_*(), sqlite_*
  LIMIT > MAX_LIMIT
"""

from __future__ import annotations

import re

import sqlglot
import sqlglot.expressions as exp

from generative_geojson.catalog import TABLES

# ── constants ─────────────────────────────────────────────────────────────────

ALLOWED_PARQUET_URLS: frozenset[str] = frozenset(t.url for t in TABLES.values())

MAX_LIMIT = 200

# Functions forbidden by name (matched case-insensitively against the raw SQL
# AND against exp.Anonymous node names).
_FORBIDDEN_FUNC_NAMES: frozenset[str] = frozenset({
    "read_csv", "read_csv_auto",
    "read_json", "read_json_auto",
    "read_text", "read_ndjson",
    "glob",
    "parquet_scan",
    "scan_csv", "scan_json",
    "install", "load",
    "pragma",
    "call",
})

# sqlglot Func subclass types that correspond to forbidden functions.
# read_csv → exp.ReadCSV,  read_parquet → exp.ReadParquet (handled separately)
_FORBIDDEN_FUNC_TYPES: tuple[type, ...] = tuple(
    cls for cls in (
        getattr(exp, "ReadCSV",      None),
        getattr(exp, "ReadCsvAuto",  None),
        getattr(exp, "ReadJSON",     None),
        getattr(exp, "TSOrDSToDate", None),   # unrelated but safe to block
    )
    if cls is not None
)

_FORBIDDEN_STATEMENT_TYPES: tuple[type, ...] = (
    exp.Insert, exp.Update, exp.Delete,
    exp.Drop, exp.Create,
    exp.Copy, exp.Command,
    exp.Transaction, exp.Set, exp.Use, exp.Merge,
)

# Belt+suspenders: regex that catches forbidden function calls even when
# sqlglot doesn't represent them as exp.Anonymous.
_FORBIDDEN_FUNC_RE = re.compile(
    r"\b(" + "|".join(re.escape(f) for f in _FORBIDDEN_FUNC_NAMES) + r")\s*\(",
    re.IGNORECASE,
)

_FORBIDDEN_META_RE = re.compile(
    r"\b(information_schema|duckdb_\w+|sqlite_\w+)\b",
    re.IGNORECASE,
)


# ── public interface ──────────────────────────────────────────────────────────

class SqlGuardError(ValueError):
    """Raised when the SQL fails allowlist validation."""


def validate_sql(sql: str) -> str:
    """Parse and validate SQL against the allowlist.

    Returns the stripped SQL on success.
    Raises SqlGuardError on any violation.
    """
    stripped = sql.strip()
    if not stripped:
        raise SqlGuardError("SQL is empty")

    # ── 1. Raw string checks (fast, before parsing) ────────────────────────

    if ";" in stripped:
        raise SqlGuardError(
            "semicolons are not allowed — use a single SELECT or WITH statement"
        )

    m = _FORBIDDEN_FUNC_RE.search(stripped)
    if m:
        raise SqlGuardError(f"function {m.group(1)!r} is not allowed")

    m2 = _FORBIDDEN_META_RE.search(stripped)
    if m2:
        raise SqlGuardError(f"reference to {m2.group(1)!r} is not allowed")

    # Must begin with SELECT or WITH
    upper = stripped.upper()
    if not (upper.startswith("SELECT") or upper.startswith("WITH")):
        raise SqlGuardError(
            f"only SELECT/WITH statements are allowed; got: {stripped[:40]!r}"
        )

    # ── 2. Parse ────────────────────────────────────────────────────────────

    try:
        statements = sqlglot.parse(
            stripped, dialect="duckdb", error_level=sqlglot.ErrorLevel.RAISE
        )
    except sqlglot.errors.ParseError as exc:
        raise SqlGuardError(f"SQL parse error: {exc}") from exc

    if len(statements) != 1 or statements[0] is None:
        raise SqlGuardError(
            f"exactly one statement is required; got {len(statements)}"
        )

    stmt = statements[0]

    if not isinstance(stmt, (exp.Select, exp.With)):
        raise SqlGuardError(
            f"root statement must be SELECT or WITH, got {type(stmt).__name__}"
        )

    # ── 3. AST walk ──────────────────────────────────────────────────────────

    for node in stmt.walk():
        _check_node(node)

    return stripped


# ── AST node checks ───────────────────────────────────────────────────────────

def _check_node(node: exp.Expression) -> None:
    # Forbidden statement types inside the query
    if isinstance(node, _FORBIDDEN_STATEMENT_TYPES):
        raise SqlGuardError(
            f"statement type {type(node).__name__} is not allowed"
        )

    # Forbidden typed Func subclasses (e.g. exp.ReadCSV)
    if _FORBIDDEN_FUNC_TYPES and isinstance(node, _FORBIDDEN_FUNC_TYPES):
        raise SqlGuardError(
            f"function {type(node).__name__} is not allowed"
        )

    # read_parquet — URL allowlist check (as exp.ReadParquet or exp.Anonymous)
    if isinstance(node, exp.ReadParquet):
        _check_read_parquet_exprs(node.expressions)

    # Anonymous function calls
    if isinstance(node, exp.Anonymous):
        name = (node.name or "").lower()
        if name in _FORBIDDEN_FUNC_NAMES:
            raise SqlGuardError(f"function {name!r} is not allowed")
        if name.startswith("duckdb_") or name.startswith("sqlite_"):
            raise SqlGuardError(f"function {name!r} is not allowed")
        if name == "read_parquet":
            _check_read_parquet_exprs(node.expressions)

    # Table references
    if isinstance(node, exp.Table):
        _check_table(node)

    # LIMIT value cap
    if isinstance(node, exp.Limit):
        _check_limit(node)


def _check_table(node: exp.Table) -> None:
    name = (node.name or "").lower()
    db   = (node.db   or "").lower()
    full = f"{db}.{name}" if db else name
    if full.startswith("information_schema") or name.startswith("information_schema"):
        raise SqlGuardError(f"table {full!r} is not allowed (information_schema)")
    for prefix in ("duckdb_", "sqlite_"):
        if name.startswith(prefix) or full.startswith(prefix):
            raise SqlGuardError(f"table {full!r} is not allowed ({prefix}*)")


def _check_read_parquet_exprs(exprs: list[exp.Expression]) -> None:
    """Ensure every URL passed to read_parquet() is in the allowlist."""
    if not exprs:
        raise SqlGuardError("read_parquet() requires at least one argument")

    first = exprs[0]

    if isinstance(first, (exp.Array, exp.Tuple)):
        literals = [e for e in first.expressions if isinstance(e, exp.Literal)]
    elif isinstance(first, exp.Literal):
        literals = [first]
    else:
        raise SqlGuardError(
            f"read_parquet() first argument must be a string literal or literal array, "
            f"got {type(first).__name__}"
        )

    for lit in literals:
        url = lit.this
        if url not in ALLOWED_PARQUET_URLS:
            raise SqlGuardError(
                f"read_parquet() URL {url!r} is not in the allowlist. "
                f"Allowed: {sorted(ALLOWED_PARQUET_URLS)}"
            )


def _check_limit(node: exp.Limit) -> None:
    expr = node.expression
    if isinstance(expr, exp.Literal) and expr.is_number:
        try:
            value = int(expr.this)
        except (ValueError, TypeError):
            return
        if value > MAX_LIMIT:
            raise SqlGuardError(
                f"LIMIT {value} exceeds maximum allowed value of {MAX_LIMIT}"
            )

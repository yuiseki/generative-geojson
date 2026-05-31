"""Tests for generative_geojson.sql_guard — AST-based SQL allowlist validation."""

from __future__ import annotations

import pytest

from generative_geojson.catalog import TABLES
from generative_geojson.sql_guard import SqlGuardError, validate_sql

WDI_URL  = TABLES["wdi"].url
ADM0_URL = TABLES["adm0"].url

# ── helpers ──────────────────────────────────────────────────────────────────

def _select(body: str) -> str:
    return f"SELECT {body}"

def _with_select(cte: str, body: str) -> str:
    return f"WITH x AS ({cte}) SELECT {body}"


# ── valid queries ─────────────────────────────────────────────────────────────

class TestValidQueries:
    def test_simple_select(self):
        sql = f"SELECT name_ja, ST_AsGeoJSON(geometry) AS geometry FROM read_parquet('{ADM0_URL}')"
        assert validate_sql(sql)

    def test_with_cte(self):
        sql = (
            f"WITH pop AS (SELECT iso3, value FROM read_parquet('{WDI_URL}') WHERE indicator='SP.POP.TOTL')\n"
            f"SELECT a.name_ja, pop.value, ST_AsGeoJSON(a.geometry) AS geometry\n"
            f"FROM pop JOIN read_parquet('{ADM0_URL}') AS a ON a.iso_a3 = pop.iso3\n"
            f"ORDER BY pop.value DESC LIMIT 10"
        )
        assert validate_sql(sql)

    def test_both_urls_allowed(self):
        sql = (
            f"SELECT a.name_ja, ST_AsGeoJSON(a.geometry) AS geometry "
            f"FROM read_parquet('{WDI_URL}') w "
            f"JOIN read_parquet('{ADM0_URL}') a ON a.iso_a3 = w.iso3 LIMIT 5"
        )
        assert validate_sql(sql)

    def test_aggregate_functions_allowed(self):
        sql = (
            f"SELECT a.name_ja, SUM(w.value) AS total, ST_AsGeoJSON(a.geometry) AS geometry "
            f"FROM read_parquet('{WDI_URL}') w "
            f"JOIN read_parquet('{ADM0_URL}') a ON a.iso_a3 = w.iso3 "
            f"GROUP BY a.name_ja, a.geometry LIMIT 20"
        )
        assert validate_sql(sql)

    def test_case_when_allowed(self):
        sql = (
            f"SELECT CASE WHEN value > 1000 THEN 'high' ELSE 'low' END AS level, "
            f"ST_AsGeoJSON(geometry) AS geometry "
            f"FROM read_parquet('{ADM0_URL}') LIMIT 10"
        )
        assert validate_sql(sql)

    def test_leading_whitespace_stripped(self):
        sql = f"  SELECT 1 AS n, ST_AsGeoJSON(geometry) AS geometry FROM read_parquet('{ADM0_URL}') LIMIT 1"
        result = validate_sql(sql)
        assert not result.startswith(" ")


# ── semicolons ────────────────────────────────────────────────────────────────

class TestSemicolons:
    def test_semicolon_rejected(self):
        with pytest.raises(SqlGuardError, match="semicolon"):
            validate_sql("SELECT 1; DROP TABLE x")

    def test_trailing_semicolon_rejected(self):
        with pytest.raises(SqlGuardError, match="semicolon"):
            validate_sql(f"SELECT name_ja FROM read_parquet('{ADM0_URL}');")


# ── non-SELECT statements ─────────────────────────────────────────────────────

class TestNonSelectStatements:
    def test_insert_rejected(self):
        with pytest.raises(SqlGuardError):
            validate_sql("INSERT INTO x VALUES (1)")

    def test_drop_rejected(self):
        with pytest.raises(SqlGuardError):
            validate_sql("DROP TABLE foo")

    def test_create_rejected(self):
        with pytest.raises(SqlGuardError):
            validate_sql("CREATE TABLE t AS SELECT 1")

    def test_copy_rejected(self):
        with pytest.raises(SqlGuardError):
            validate_sql("COPY foo TO '/tmp/out.csv'")

    def test_empty_rejected(self):
        with pytest.raises(SqlGuardError):
            validate_sql("")


# ── forbidden functions ───────────────────────────────────────────────────────

class TestForbiddenFunctions:
    def test_read_csv_rejected(self):
        with pytest.raises(SqlGuardError, match="read_csv"):
            validate_sql("SELECT * FROM read_csv('/etc/passwd') LIMIT 1")

    def test_read_json_rejected(self):
        with pytest.raises(SqlGuardError, match="read_json"):
            validate_sql("SELECT * FROM read_json('http://evil.com/data.json') LIMIT 1")

    def test_glob_rejected(self):
        with pytest.raises(SqlGuardError, match="glob"):
            validate_sql("SELECT * FROM glob('/data/**') LIMIT 1")


# ── read_parquet URL allowlist ────────────────────────────────────────────────

class TestReadParquetUrls:
    def test_unknown_url_rejected(self):
        with pytest.raises(SqlGuardError, match="allowlist"):
            validate_sql("SELECT * FROM read_parquet('https://evil.com/data.parquet') LIMIT 1")

    def test_wdi_url_accepted(self):
        sql = f"SELECT iso3 FROM read_parquet('{WDI_URL}') LIMIT 1"
        assert validate_sql(sql)

    def test_adm0_url_accepted(self):
        sql = f"SELECT name FROM read_parquet('{ADM0_URL}') LIMIT 1"
        assert validate_sql(sql)

    def test_path_traversal_rejected(self):
        with pytest.raises(SqlGuardError, match="allowlist"):
            validate_sql("SELECT * FROM read_parquet('/etc/shadow') LIMIT 1")


# ── forbidden table names ─────────────────────────────────────────────────────

class TestForbiddenTables:
    def test_information_schema_rejected(self):
        with pytest.raises(SqlGuardError, match="information_schema"):
            validate_sql("SELECT * FROM information_schema.tables LIMIT 1")

    def test_duckdb_tables_rejected(self):
        with pytest.raises(SqlGuardError, match="duckdb_"):
            validate_sql("SELECT * FROM duckdb_tables() LIMIT 1")


# ── LIMIT enforcement ─────────────────────────────────────────────────────────

class TestLimitEnforcement:
    def test_no_limit_is_allowed(self):
        # validate_sql does not inject LIMIT; execute_query handles that
        sql = f"SELECT name FROM read_parquet('{ADM0_URL}')"
        assert validate_sql(sql)

    def test_reasonable_limit_passes(self):
        sql = f"SELECT name FROM read_parquet('{ADM0_URL}') LIMIT 10"
        assert validate_sql(sql)

    def test_excessive_limit_rejected(self):
        with pytest.raises(SqlGuardError, match="LIMIT"):
            validate_sql(f"SELECT name FROM read_parquet('{ADM0_URL}') LIMIT 100000")

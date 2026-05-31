"""DuckDB execution layer and GeoJSON conversion."""

from __future__ import annotations

import json
import logging
import os
import threading
import time

import duckdb

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_S = 30.0

_conn: duckdb.DuckDBPyConnection | None = None
_conn_lock = threading.Lock()
_query_lock = threading.Lock()


def get_connection() -> duckdb.DuckDBPyConnection:
    global _conn
    if _conn is not None:
        return _conn
    with _conn_lock:
        if _conn is not None:
            return _conn
        con = duckdb.connect(":memory:")
        con.execute("INSTALL spatial; LOAD spatial;")
        con.execute("INSTALL httpfs;  LOAD httpfs;")
        con.execute("SET s3_region='us-west-2';")
        mem = os.environ.get("DUCKDB_MEMORY_LIMIT")
        if mem:
            con.execute(f"SET memory_limit='{mem}';")
        _conn = con
        logger.info("DuckDB connection initialised")
    return _conn


def find_geometry_column(columns: list[str]) -> str | None:
    """Return the name of the geometry column, or None if absent."""
    for col in columns:
        if col.lower() in ("geometry", "geom"):
            return col
    return None


def rows_to_geojson(
    rows: list[dict],
    geometry_col: str,
) -> dict:
    """Convert DuckDB result rows to a GeoJSON FeatureCollection.

    The geometry column must contain GeoJSON strings (from ST_AsGeoJSON).
    Rows with NULL geometry are skipped.
    """
    features = []
    for row in rows:
        raw_geom = row.get(geometry_col)
        if raw_geom is None:
            continue
        try:
            geom = json.loads(raw_geom) if isinstance(raw_geom, str) else raw_geom
        except (json.JSONDecodeError, TypeError):
            continue
        props = {k: v for k, v in row.items() if k != geometry_col}
        features.append({"type": "Feature", "geometry": geom, "properties": props})
    return {"type": "FeatureCollection", "features": features}


def execute_query(sql: str, limit: int = 20) -> dict:
    """Execute a DuckDB SELECT and return a GeoJSON FeatureCollection.

    If the query already has LIMIT, the caller's `limit` is ignored.
    If not, LIMIT is appended.
    """
    # Append LIMIT only when the query doesn't already have one
    sql_upper = sql.upper()
    if "LIMIT" not in sql_upper:
        sql = f"{sql}\nLIMIT {int(limit)}"

    timeout = float(os.environ.get("DUCKDB_QUERY_TIMEOUT_S", DEFAULT_TIMEOUT_S))
    con = get_connection()
    timer = threading.Timer(timeout, con.interrupt)

    t0 = time.time()
    try:
        timer.start()
        with _query_lock:
            cur = con.cursor()
            try:
                cur.execute(sql)
                raw_rows = cur.fetchall()
                col_names = [d[0] for d in cur.description]
            finally:
                cur.close()
    finally:
        timer.cancel()

    elapsed = time.time() - t0
    logger.info("DuckDB query: %d rows in %.2fs", len(raw_rows), elapsed)

    rows = [dict(zip(col_names, r, strict=False)) for r in raw_rows]
    geom_col = find_geometry_column(col_names)
    if geom_col is None:
        raise ValueError(
            "Query result has no geometry column. "
            "Add ST_AsGeoJSON(geometry) AS geometry to your SELECT."
        )
    return rows_to_geojson(rows, geometry_col=geom_col)

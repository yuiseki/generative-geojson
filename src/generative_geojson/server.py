"""generative-geojson: natural language → DuckDB SQL → GeoJSON.

Endpoints:
    GET /health
    GET /analyze?q=<natural language question>&limit=<int>
    GET /datasets
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from generative_geojson.catalog import TABLES, WDI_INDICATORS
from generative_geojson.llm import (
    LlmTranslationError,
    LlmUnavailable,
    SqlValidationError,
    translate_to_sql,
)
from generative_geojson.query import execute_query, get_connection
from generative_geojson.result_cache import get_default_cache

logger = logging.getLogger("generative-geojson")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        get_connection()
        logger.info("DuckDB ready")
    except Exception:
        logger.exception("startup warmup failed")
    yield


app = FastAPI(
    title="generative-geojson",
    version="0.1.0",
    description=(
        "Natural language → full analytical DuckDB SQL → GeoJSON. "
        "Powered by World Bank WDI + Natural Earth geometry."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "HEAD", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.get("/datasets")
def datasets() -> dict:
    return {
        "tables": [
            {"name": t.name, "description": t.description, "url": t.url}
            for t in TABLES.values()
        ],
        "wdi_indicators": WDI_INDICATORS,
    }


@app.get("/analyze")
async def analyze(
    q: str = Query(..., max_length=512, description="Natural language question"),
    limit: int = Query(default=20, ge=1, le=200),
) -> dict:
    """Translate `q` to DuckDB SQL and return a GeoJSON FeatureCollection.

    Results are cached for up to 10 seconds per query string so repeated
    identical requests skip the LLM call entirely. Empty results are never
    cached — the next request will retry the full pipeline.
    """
    cache = get_default_cache()

    # Cache hit: skip LLM + DuckDB entirely
    cached = cache.get(q)
    if cached is not None:
        logger.info("cache HIT q=%r → %d features", q, len(cached["features"]))
        return cached

    # Translate
    try:
        sql = await asyncio.to_thread(translate_to_sql, q)
    except LlmUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except (LlmTranslationError, SqlValidationError) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    # Execute
    try:
        fc = await asyncio.to_thread(execute_query, sql, limit)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except Exception as e:
        logger.warning("DuckDB error for q=%r sql=%r: %s", q, sql[:120], e)
        raise HTTPException(status_code=502, detail=f"query failed: {e}") from e

    fc["_sql"] = sql
    n = len(fc["features"])
    logger.info("analyze q=%r → %d features (sql=%s...)", q, n, sql[:60])

    if n == 0:
        # Return 404 so the viewer can show a clear error instead of a blank map
        raise HTTPException(
            status_code=404,
            detail="クエリの結果が空でした。質問を言い換えてみてください。",
        )

    cache.put(q, fc)
    return fc


def main() -> None:
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8081"))
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()

"""LLM layer: natural language → full DuckDB SELECT SQL."""

from __future__ import annotations

import itertools
import logging
import os
import threading

from openai import OpenAI
from pydantic import BaseModel, Field

from generative_geojson.catalog import build_system_prompt

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gpt-5.1"
DEFAULT_TIMEOUT_S = 30.0  # full SQL takes longer than a WHERE clause


class LlmUnavailable(RuntimeError):
    pass


class LlmTranslationError(RuntimeError):
    pass


class SqlValidationError(ValueError):
    pass


class SqlTranslation(BaseModel):
    sql: str = Field(
        ...,
        description=(
            "A complete DuckDB SELECT statement that reads from the available "
            "Parquet tables and returns name_ja, value, geometry columns. "
            "Must start with SELECT or WITH."
        ),
    )
    description: str = Field(
        ...,
        description="One-line description of what this query computes (for logging).",
    )


def validate_sql(sql: str) -> str:
    """Raise SqlValidationError if sql is not a SELECT/WITH statement."""
    stripped = sql.strip()
    if not stripped:
        raise SqlValidationError("SQL is empty")
    upper = stripped.upper()
    if not (upper.startswith("SELECT") or upper.startswith("WITH")):
        raise SqlValidationError(
            f"SQL must start with SELECT or WITH, got: {stripped[:40]!r}"
        )
    return stripped


_pool: tuple[OpenAI, ...] | None = None
_pool_lock = threading.Lock()
_rr_counter = itertools.count()


def _get_pool() -> tuple[OpenAI, ...]:
    global _pool
    if _pool is not None:
        return _pool
    with _pool_lock:
        if _pool is not None:
            return _pool
        api_key = os.environ.get("OPENAI_API_KEY")
        urls_csv = os.environ.get("OPENAI_BASE_URLS")
        single_url = os.environ.get("OPENAI_BASE_URL")
        urls: list[str] = []
        if urls_csv:
            urls = [u.strip() for u in urls_csv.split(",") if u.strip()]
        elif single_url:
            urls = [single_url]
        if not urls and not api_key:
            raise LlmUnavailable(
                "None of OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_BASE_URLS is set"
            )
        effective_key = api_key or "dummy"
        if urls:
            _pool = tuple(OpenAI(api_key=effective_key, base_url=u) for u in urls)
        else:
            _pool = (OpenAI(api_key=effective_key),)
        logger.info("LLM pool: %d endpoint(s)", len(_pool))
    return _pool


def _next_client() -> OpenAI:
    pool = _get_pool()
    if len(pool) == 1:
        return pool[0]
    i = next(_rr_counter)
    return pool[i % len(pool)]


def _model() -> str:
    return os.environ.get("OPENAI_MODEL", DEFAULT_MODEL)


def _timeout() -> float:
    return float(os.environ.get("LLM_TIMEOUT_S", DEFAULT_TIMEOUT_S))


def translate_to_sql(q: str) -> str:
    """Translate natural language question to a DuckDB SELECT statement.

    Raises LlmUnavailable if no backend configured.
    Raises LlmTranslationError on failure/refusal/empty output.
    """
    client = _next_client()
    system = build_system_prompt()
    extra_body: dict = {"options": {"think": False}}

    try:
        resp = client.chat.completions.parse(
            model=_model(),
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": q.strip()},
            ],
            response_format=SqlTranslation,
            timeout=_timeout(),
            extra_body=extra_body,
        )
    except Exception as e:
        raise LlmTranslationError(str(e)) from e

    if not resp.choices:
        raise LlmTranslationError("LLM returned no choices")
    choice = resp.choices[0]
    if getattr(choice.message, "refusal", None):
        raise LlmTranslationError(f"LLM refused: {choice.message.refusal}")
    parsed = choice.message.parsed
    if not parsed or not parsed.sql.strip():
        raise LlmTranslationError("LLM returned empty sql")

    logger.info("LLM sql: %s | desc: %s", parsed.sql[:80], parsed.description)
    return validate_sql(parsed.sql)

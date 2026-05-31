"""Tests for generative_geojson.llm — SQL generation with mocked LLM."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from generative_geojson.llm import (
    SqlTranslation,
    SqlValidationError,
    translate_to_sql,
    validate_sql,
)


class TestValidateSql:
    def test_valid_select_passes(self):
        sql = "SELECT name_ja, value, geometry FROM adm0"
        assert validate_sql(sql) == sql.strip()

    def test_leading_whitespace_stripped(self):
        sql = "  SELECT 1  "
        assert validate_sql(sql) == "SELECT 1"

    def test_non_select_raises(self):
        with pytest.raises(SqlValidationError, match="SELECT"):
            validate_sql("DROP TABLE adm0")

    def test_insert_raises(self):
        with pytest.raises(SqlValidationError):
            validate_sql("INSERT INTO x VALUES (1)")

    def test_case_insensitive_select_allowed(self):
        assert validate_sql("select name from adm0").startswith("select")

    def test_empty_raises(self):
        with pytest.raises(SqlValidationError):
            validate_sql("")

    def test_with_cte_allowed(self):
        sql = "WITH pop AS (SELECT iso3, value FROM wdi) SELECT * FROM pop JOIN adm0 USING (iso3)"
        assert validate_sql(sql)


class TestTranslateToSql:
    def _mock_response(self, sql: str, description: str = "test query") -> MagicMock:
        parsed = SqlTranslation(sql=sql, description=description)
        choice = MagicMock()
        choice.message.parsed = parsed
        choice.message.refusal = None
        resp = MagicMock()
        resp.choices = [choice]
        return resp

    def test_calls_openai_chat(self):
        with patch("generative_geojson.llm._next_client") as mock_client_fn:
            client = MagicMock()
            mock_client_fn.return_value = client
            client.chat.completions.parse.return_value = self._mock_response(
                "SELECT name_ja, geometry FROM adm0 LIMIT 1"
            )
            result = translate_to_sql("どこでもいい国を1つ")
        client.chat.completions.parse.assert_called_once()
        assert "SELECT" in result.upper()

    def test_returns_sql_string(self):
        with patch("generative_geojson.llm._next_client") as mock_client_fn:
            client = MagicMock()
            mock_client_fn.return_value = client
            client.chat.completions.parse.return_value = self._mock_response(
                "SELECT iso3, name_ja, geometry FROM adm0 LIMIT 5"
            )
            sql = translate_to_sql("国をいくつか")
        assert isinstance(sql, str)
        assert sql.strip()

    def test_refusal_raises(self):
        with patch("generative_geojson.llm._next_client") as mock_client_fn:
            client = MagicMock()
            mock_client_fn.return_value = client
            choice = MagicMock()
            choice.message.refusal = "I cannot do that"
            choice.message.parsed = None
            resp = MagicMock()
            resp.choices = [choice]
            client.chat.completions.parse.return_value = resp
            from generative_geojson.llm import LlmTranslationError
            with pytest.raises(LlmTranslationError):
                translate_to_sql("something")

    def test_no_choices_raises(self):
        with patch("generative_geojson.llm._next_client") as mock_client_fn:
            client = MagicMock()
            mock_client_fn.return_value = client
            resp = MagicMock()
            resp.choices = []
            client.chat.completions.parse.return_value = resp
            from generative_geojson.llm import LlmTranslationError
            with pytest.raises(LlmTranslationError):
                translate_to_sql("test")

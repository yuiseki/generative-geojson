"""Tests for generative_geojson.catalog — available tables and schema description."""

from __future__ import annotations

from generative_geojson.catalog import (
    TABLES,
    build_system_prompt,
    get_table,
)


class TestTables:
    def test_wdi_registered(self):
        assert "wdi" in TABLES

    def test_adm0_registered(self):
        assert "adm0" in TABLES

    def test_each_table_has_url(self):
        for name, tbl in TABLES.items():
            assert tbl.url, f"{name} missing url"

    def test_each_table_has_columns(self):
        for name, tbl in TABLES.items():
            assert tbl.columns, f"{name} has no columns"

    def test_wdi_has_iso3_year_indicator_value(self):
        wdi = TABLES["wdi"]
        col_names = {c.name for c in wdi.columns}
        assert {"iso3", "year", "indicator", "value"}.issubset(col_names)

    def test_adm0_has_geometry(self):
        adm0 = TABLES["adm0"]
        col_names = {c.name for c in adm0.columns}
        assert "geometry" in col_names

    def test_adm0_has_name_ja(self):
        adm0 = TABLES["adm0"]
        col_names = {c.name for c in adm0.columns}
        assert "name_ja" in col_names


class TestGetTable:
    def test_known_table_returns(self):
        t = get_table("wdi")
        assert t.url

    def test_unknown_raises(self):
        import pytest
        with pytest.raises(KeyError):
            get_table("nonexistent")


class TestBuildSystemPrompt:
    def test_contains_table_names(self):
        prompt = build_system_prompt()
        assert "wdi" in prompt
        assert "adm0" in prompt

    def test_contains_indicator_codes(self):
        prompt = build_system_prompt()
        assert "SP.POP.TOTL" in prompt

    def test_contains_select_instruction(self):
        prompt = build_system_prompt()
        assert "SELECT" in prompt

    def test_contains_geometry_instruction(self):
        prompt = build_system_prompt()
        assert "geometry" in prompt.lower()

    def test_contains_join_example(self):
        prompt = build_system_prompt()
        assert "JOIN" in prompt

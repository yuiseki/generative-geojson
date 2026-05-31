"""Tests for generative_geojson.query — DuckDB execution + GeoJSON conversion."""

from __future__ import annotations

from generative_geojson.query import find_geometry_column, rows_to_geojson


class TestFindGeometryColumn:
    def test_finds_geometry(self):
        cols = ["name", "geometry", "value"]
        assert find_geometry_column(cols) == "geometry"

    def test_finds_geom(self):
        cols = ["name", "geom", "value"]
        assert find_geometry_column(cols) == "geom"

    def test_case_insensitive(self):
        cols = ["NAME", "GEOMETRY", "VALUE"]
        assert find_geometry_column(cols) == "GEOMETRY"

    def test_no_geometry_returns_none(self):
        cols = ["name", "value", "iso3"]
        assert find_geometry_column(cols) is None


class TestRowsToGeojson:
    def _make_rows(self):
        # Minimal GeoJSON polygon as string (what DuckDB ST_AsGeoJSON returns)
        geom = '{"type":"Polygon","coordinates":[[[139,35],[140,35],[140,36],[139,36],[139,35]]]}'
        return [
            {"name_ja": "日本", "value": 123456789, "geometry": geom},
            {"name_ja": "中国", "value": 1400000000, "geometry": geom},
        ]

    def test_returns_feature_collection(self):
        fc = rows_to_geojson(self._make_rows(), geometry_col="geometry")
        assert fc["type"] == "FeatureCollection"

    def test_feature_count(self):
        fc = rows_to_geojson(self._make_rows(), geometry_col="geometry")
        assert len(fc["features"]) == 2

    def test_feature_type(self):
        fc = rows_to_geojson(self._make_rows(), geometry_col="geometry")
        for f in fc["features"]:
            assert f["type"] == "Feature"

    def test_properties_exclude_geometry(self):
        fc = rows_to_geojson(self._make_rows(), geometry_col="geometry")
        for f in fc["features"]:
            assert "geometry" not in f["properties"]

    def test_properties_include_value(self):
        fc = rows_to_geojson(self._make_rows(), geometry_col="geometry")
        assert fc["features"][0]["properties"]["value"] == 123456789

    def test_geometry_parsed(self):
        fc = rows_to_geojson(self._make_rows(), geometry_col="geometry")
        geom = fc["features"][0]["geometry"]
        assert geom["type"] == "Polygon"
        assert "coordinates" in geom

    def test_null_geometry_skipped(self):
        rows = [
            {"name_ja": "日本", "value": 1, "geometry": '{"type":"Point","coordinates":[139,35]}'},
            {"name_ja": "不明", "value": 2, "geometry": None},
        ]
        fc = rows_to_geojson(rows, geometry_col="geometry")
        assert len(fc["features"]) == 1

    def test_empty_rows_returns_empty_collection(self):
        fc = rows_to_geojson([], geometry_col="geometry")
        assert fc == {"type": "FeatureCollection", "features": []}

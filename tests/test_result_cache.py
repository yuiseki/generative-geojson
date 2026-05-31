"""Tests for generative_geojson.result_cache — TTL cache for GeoJSON results."""

from __future__ import annotations

import time

from generative_geojson.result_cache import ResultCache


def _fc(n: int) -> dict:
    """Build a minimal FeatureCollection with n features."""
    return {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "geometry": None, "properties": {}} for _ in range(n)],
    }


class TestResultCache:
    def test_miss_returns_none(self):
        cache = ResultCache(ttl=10)
        assert cache.get("未知の質問") is None

    def test_put_then_get_hit(self):
        cache = ResultCache(ttl=10)
        fc = _fc(3)
        cache.put("test q", fc)
        assert cache.get("test q") is fc

    def test_empty_result_not_cached(self):
        cache = ResultCache(ttl=10)
        cache.put("empty q", _fc(0))
        assert cache.get("empty q") is None

    def test_whitespace_normalized(self):
        cache = ResultCache(ttl=10)
        fc = _fc(1)
        cache.put("  q  ", fc)
        assert cache.get("q") is fc
        assert cache.get("  q  ") is fc

    def test_different_queries_independent(self):
        cache = ResultCache(ttl=10)
        fc1, fc2 = _fc(1), _fc(2)
        cache.put("q1", fc1)
        cache.put("q2", fc2)
        assert cache.get("q1") is fc1
        assert cache.get("q2") is fc2

    def test_expired_entry_returns_none(self):
        cache = ResultCache(ttl=1)
        cache.put("q", _fc(1))
        assert cache.get("q") is not None
        time.sleep(1.1)
        assert cache.get("q") is None

    def test_overwrite_updates_value(self):
        cache = ResultCache(ttl=10)
        fc1, fc2 = _fc(1), _fc(5)
        cache.put("q", fc1)
        cache.put("q", fc2)
        assert cache.get("q") is fc2

    def test_fresh_within_ttl(self):
        cache = ResultCache(ttl=5)
        fc = _fc(2)
        cache.put("q", fc)
        time.sleep(0.1)
        assert cache.get("q") is fc

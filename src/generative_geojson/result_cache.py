"""TTL cache for /analyze GeoJSON results.

Keyed by normalized query string. Only non-empty FeatureCollections are stored
so a failed or empty query never poisons the cache for a valid retry.

Thread-safe via a threading.Lock wrapping cachetools.TTLCache.
"""

from __future__ import annotations

import threading

from cachetools import TTLCache

DEFAULT_MAXSIZE = 256
DEFAULT_TTL = 10  # seconds


class ResultCache:
    def __init__(self, maxsize: int = DEFAULT_MAXSIZE, ttl: float = DEFAULT_TTL) -> None:
        self._cache: TTLCache = TTLCache(maxsize=maxsize, ttl=ttl)
        self._lock = threading.Lock()

    def _key(self, q: str) -> str:
        return q.strip()

    def get(self, q: str) -> dict | None:
        with self._lock:
            return self._cache.get(self._key(q))

    def put(self, q: str, fc: dict) -> None:
        """Store fc only when it contains at least one feature."""
        if not fc.get("features"):
            return
        with self._lock:
            self._cache[self._key(q)] = fc


_default: ResultCache | None = None


def get_default_cache() -> ResultCache:
    global _default
    if _default is None:
        _default = ResultCache()
    return _default

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Dict, Hashable, Optional, Tuple


class TTLCache:
    """Small bounded, thread-safe, in-process TTL cache.

    FastAPI runs synchronous endpoints in a thread pool, so access is guarded by
    a lock. Values are returned by reference; callers must treat them as
    read-only. The cache is per process and is intentionally not shared across
    uvicorn workers.
    """

    def __init__(self, *, ttl_seconds: float, max_entries: int, clock: Callable[[], float] = time.monotonic):
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self.ttl_seconds = float(ttl_seconds)
        self.max_entries = int(max_entries)
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: "OrderedDict[Hashable, Tuple[float, Any]]" = OrderedDict()

    def get(self, key: Hashable) -> Tuple[Optional[Any], Optional[float]]:
        """Return (value, age_seconds), or (None, None) when absent/expired."""
        now = self._clock()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None, None
            stored_at, value = entry
            age = now - stored_at
            if age > self.ttl_seconds:
                del self._entries[key]
                return None, None
            self._entries.move_to_end(key)
            return value, age

    def put(self, key: Hashable, value: Any) -> None:
        with self._lock:
            self._entries[key] = (self._clock(), value)
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def get_or_compute(self, key: Hashable, compute: Callable[[], Any]) -> Tuple[Any, Dict[str, Any]]:
        """Return (value, cache_info). Computation happens outside the lock."""
        value, age = self.get(key)
        if value is not None:
            return value, {
                "hit": True,
                "age_seconds": round(float(age or 0.0), 3),
                "ttl_seconds": self.ttl_seconds,
            }
        value = compute()
        self.put(key, value)
        return value, {"hit": False, "age_seconds": 0.0, "ttl_seconds": self.ttl_seconds}

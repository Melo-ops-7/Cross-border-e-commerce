"""In-memory TTL Cache for Product Research tools (FR-016, ACC-023)."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any, Optional


@dataclass
class CacheEntry:
    key: str
    tool_name: str
    data: dict[str, Any]
    created_at: float
    ttl_hours: float
    hit_count: int = 0

    @property
    def is_expired(self) -> bool:
        return (time.time() - self.created_at) >= self.ttl_hours * 3600.0


class TTLCache:
    """Thread-safe lightweight in-memory cache with 6h default TTL."""

    def __init__(self, default_ttl_hours: float = 6.0) -> None:
        self.default_ttl_hours = default_ttl_hours
        self._store: dict[str, CacheEntry] = {}

    @staticmethod
    def make_key(tool_name: str, params: dict[str, Any]) -> str:
        canonical = json.dumps({"tool": tool_name, "params": params}, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]

    def get(self, tool_name: str, params: dict[str, Any]) -> Optional[dict[str, Any]]:
        key = self.make_key(tool_name, params)
        entry = self._store.get(key)
        if entry is None:
            return None
        if entry.is_expired:
            del self._store[key]
            return None
        entry.hit_count += 1
        return entry.data

    def set(self, tool_name: str, params: dict[str, Any], data: dict[str, Any], ttl_hours: Optional[float] = None) -> str:
        key = self.make_key(tool_name, params)
        self._store[key] = CacheEntry(
            key=key,
            tool_name=tool_name,
            data=data,
            created_at=time.time(),
            ttl_hours=ttl_hours if ttl_hours is not None else self.default_ttl_hours,
        )
        return key

    def clear(self) -> int:
        count = len(self._store)
        self._store.clear()
        return count

    def stats(self) -> dict[str, Any]:
        alive = [e for e in self._store.values() if not e.is_expired]
        return {
            "entries": len(alive),
            "total_hits": sum(e.hit_count for e in alive),
            "default_ttl_hours": self.default_ttl_hours,
            "items": [
                {
                    "key": e.key,
                    "tool_name": e.tool_name,
                    "hit_count": e.hit_count,
                    "ttl_hours": e.ttl_hours,
                }
                for e in alive
            ],
        }

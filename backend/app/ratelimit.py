"""Tiny in-memory rate limiter (sliding window), so a public demo can't burn the LLM budget.

One process only, resets on restart: good enough for a demo, not for a real cluster.
"""

import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self, limit: int, window_seconds: float) -> None:
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Record a hit for `key`; False if it already used up its limit in this window."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


chat_limiter = RateLimiter(limit=10, window_seconds=60)  # messages per phone per minute
ask_limiter = RateLimiter(limit=10, window_seconds=60)  # KB playground questions per user per minute

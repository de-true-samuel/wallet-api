"""Tiny in-memory sliding-window limiter for login/refresh (per process, per client IP).
Use a shared store (Redis) if you run several replicas."""

import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from wallet.core.config import get_settings
from wallet.core.errors import RateLimited


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self.limit_override: int | None = None  # tests

    def check(self, key: str, window_seconds: int = 60) -> None:
        limit = self.limit_override or get_settings().auth_rate_limit_per_minute
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > window_seconds:
                hits.popleft()
            if len(hits) >= limit:
                retry_after = max(1, int(window_seconds - (now - hits[0])))
                raise RateLimited(headers={"Retry-After": str(retry_after)})
            hits.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
        self.limit_override = None


limiter = RateLimiter()


def rate_limit_auth(request: Request) -> None:
    host = request.client.host if request.client else "unknown"
    limiter.check(f"{host}:{request.url.path}")

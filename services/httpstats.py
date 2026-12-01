"""Request counts between two health snapshots: what failed and what was slow.

The access log lives in the system journal, which is shared with the other services on the
box and capped, so it keeps about a week and nobody reads it. This counts in memory and the
hourly heartbeat writes one summary line to data/health.log, next to the ingest lines.

Counted by route template ("/api/v1/trips/{trip_uuid}"), never by the raw path, so a trip id
or a rider id never reaches the log. Requests that match no route are scanners probing for
.env and .git files; they are counted as one number and not broken down.
"""
from __future__ import annotations

import threading
import time
from collections import Counter

SLOW_MS = 1000              # a request this slow is worth a line

_lock = threading.Lock()
_total = 0
_unmatched = 0
_errors: Counter = Counter()        # (route, status) for 4xx/5xx on real routes
_slow: Counter = Counter()          # route -> requests over SLOW_MS
_slowest: dict = {}                 # route -> slowest ms seen


def record(route, status: int, ms: float) -> None:
    global _total, _unmatched
    with _lock:
        _total += 1
        if route is None:
            _unmatched += 1
            return
        if status >= 400:
            _errors[(route, status)] += 1
        if ms >= SLOW_MS:
            _slow[route] += 1
            _slowest[route] = max(_slowest.get(route, 0), round(ms))


def drain() -> str | None:
    """The summary since the last call, then start over. None when nothing came in."""
    global _total, _unmatched
    with _lock:
        if not _total:
            return None
        n5 = sum(v for (_, s), v in _errors.items() if s >= 500)
        n4 = sum(v for (_, s), v in _errors.items() if s < 500)
        parts = [f"http  req={_total} 4xx={n4} 5xx={n5} slow={sum(_slow.values())} "
                 f"scanners={_unmatched}"]
        for (route, status), v in sorted(_errors.items(), key=lambda kv: -kv[1])[:8]:
            parts.append(f"{status} {route} x{v}")
        for route, v in sorted(_slow.items(), key=lambda kv: -kv[1])[:5]:
            parts.append(f"slow {route} x{v} max={_slowest[route]}ms")
        _total = _unmatched = 0
        _errors.clear()
        _slow.clear()
        _slowest.clear()
        return "  ".join(parts)


class HttpStatsMiddleware:
    """Pure ASGI, so a streamed response is timed to its last byte without being buffered."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        status = [500]

        async def _send(message):
            if message.get("type") == "http.response.start":
                status[0] = message.get("status", 500)
            await send(message)

        try:
            await self.app(scope, receive, _send)
        finally:
            route = scope.get("route")
            path = getattr(route, "path", None) if route is not None else None
            record(path, status[0], (time.perf_counter() - start) * 1000)

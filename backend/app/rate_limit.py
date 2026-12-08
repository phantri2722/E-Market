"""In-process fixed-window rate limiting.

The limiter protects write endpoints that are cheap to call and expensive to process, such as
assistant replies and abuse reports. Counts are per client address and route. Run a shared store
(for example a gateway limit) when the API is scaled to several processes.
"""

from collections.abc import Callable
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request

_windows: dict[tuple[str, str], tuple[float, int]] = {}
_lock = Lock()
MAX_KEYS = 8192


def reset() -> None:
    with _lock:
        _windows.clear()


def rate_limit(name: str, limit: int, window_seconds: int = 60) -> Callable[[Request], None]:
    def dependency(request: Request) -> None:
        address = request.client.host if request.client else ""
        key = (name, address)
        now = monotonic()
        with _lock:
            expires, count = _windows.get(key, (now + window_seconds, 0))
            if expires <= now:
                expires, count = now + window_seconds, 0
            if key not in _windows and len(_windows) >= MAX_KEYS:
                for stale in [item for item, value in _windows.items() if value[0] <= now]:
                    del _windows[stale]
            if count >= limit or (key not in _windows and len(_windows) >= MAX_KEYS):
                raise HTTPException(429, "Too many requests. Try again shortly.",
                                    headers={"Retry-After": str(max(1, int(expires - now) + 1))})
            _windows[key] = (expires, count + 1)

    return dependency

"""A small thread-safe circuit breaker for calls to another service.

States:

* **closed** – calls go through; consecutive failures are counted.
* **open** – after ``failure_threshold`` consecutive failures, calls are rejected immediately for
  ``reset_seconds`` so a hung dependency cannot tie up every API worker for the full timeout.
* **half_open** – after the pause, one trial call is let through. Success closes the circuit; failure
  opens it again for another pause.

State lives in the process, like the rate limiter: each API process protects itself.
"""

from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import Literal

State = Literal["closed", "open", "half_open"]
REGISTRY: dict[str, "CircuitBreaker"] = {}


@dataclass(frozen=True)
class BreakerSnapshot:
    name: str
    state: State
    consecutive_failures: int
    opened_count: int
    rejected_calls: int
    retry_after_seconds: int | None


class CircuitBreaker:
    def __init__(self, name: str, *, failure_threshold: int = 5, reset_seconds: float = 30,
                 clock: Callable[[], float] = monotonic, register: bool = True) -> None:
        if failure_threshold < 1 or reset_seconds <= 0:
            raise ValueError("The breaker needs a positive threshold and pause")
        self.name = name
        self.failure_threshold = failure_threshold
        self.reset_seconds = reset_seconds
        self._clock = clock
        self._lock = Lock()
        self._state: State = "closed"
        self._failures = 0
        self._opened_at = 0.0
        self._trial_in_flight = False
        self._opened_count = 0
        self._rejected = 0
        if register:  # Listed in the admin system status.
            REGISTRY[name] = self

    def allow(self) -> bool:
        """Return whether a call may go out now. A rejected call must not be recorded."""
        with self._lock:
            if self._state == "closed":
                return True
            if self._state == "open" and self._clock() - self._opened_at >= self.reset_seconds:
                self._state = "half_open"
            if self._state == "half_open" and not self._trial_in_flight:
                self._trial_in_flight = True
                return True
            self._rejected += 1
            return False

    def record_success(self) -> None:
        with self._lock:
            self._state = "closed"
            self._failures = 0
            self._trial_in_flight = False

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            self._trial_in_flight = False
            if self._state == "half_open" or self._failures >= self.failure_threshold:
                if self._state != "open":
                    self._opened_count += 1
                self._state = "open"
                self._opened_at = self._clock()

    def retry_after(self) -> int:
        """Seconds until the next trial call, at least 1."""
        with self._lock:
            remaining = self.reset_seconds - (self._clock() - self._opened_at)
        return max(1, int(remaining + 0.999))

    def snapshot(self) -> BreakerSnapshot:
        with self._lock:
            state = self._state
            if state == "open" and self._clock() - self._opened_at >= self.reset_seconds:
                state = "half_open"
            retry = None
            if state == "open":
                retry = max(1, int(self.reset_seconds - (self._clock() - self._opened_at) + 0.999))
            return BreakerSnapshot(self.name, state, self._failures, self._opened_count, self._rejected, retry)

    def reset(self) -> None:
        """Forget all state (tests and manual recovery)."""
        with self._lock:
            self._state, self._failures, self._trial_in_flight = "closed", 0, False
            self._opened_count = self._rejected = 0

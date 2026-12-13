"""Per-(model, endpoint) circuit breaker: closed → open → half-open (spec §2.4).

Opens after N consecutive transport/5xx failures, after K schema-invalid outputs within the last W calls,
or immediately (until a given reset time) on quota exhaustion / an over-long `retry-after`. Half-open
admits exactly one probe after the cooldown; the cooldown doubles on every re-open, capped.
"""
from __future__ import annotations

import enum
import time
from collections import deque
from typing import Callable, Literal

FailureKind = Literal["transport", "server", "schema", "quota", "rate_limit_long"]


class BreakerState(str, enum.Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    def __init__(self, key: str, *, consecutive_failures: int = 5, schema_window: int = 10,
                 schema_threshold: int = 3, cooldown_s: float = 60.0, max_cooldown_s: float = 900.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.key = key
        self._n_fail = consecutive_failures
        self._schema = deque[bool](maxlen=schema_window)
        self._schema_threshold = schema_threshold
        self._base_cooldown = self._cooldown = cooldown_s
        self._max_cooldown = max_cooldown_s
        self._clock = clock
        self._state = BreakerState.CLOSED
        self._consecutive = 0
        self._open_until = 0.0
        self._probe_in_flight = False
        self.transitions: list[tuple[BreakerState, BreakerState, str]] = []

    @property
    def state(self) -> BreakerState:
        if self._state is BreakerState.OPEN and self._clock() >= self._open_until:
            self._move(BreakerState.HALF_OPEN, "cooldown elapsed")
            self._probe_in_flight = False
        return self._state

    @property
    def open_for_s(self) -> float:
        return max(0.0, self._open_until - self._clock()) if self._state is BreakerState.OPEN else 0.0

    def allow(self) -> bool:
        """True if a call may proceed now. In half-open, only one probe is admitted."""
        state = self.state
        if state is BreakerState.CLOSED:
            return True
        if state is BreakerState.HALF_OPEN and not self._probe_in_flight:
            self._probe_in_flight = True
            return True
        return False

    def record_success(self) -> None:
        self._consecutive = 0
        self._schema.append(False)
        if self._state is BreakerState.HALF_OPEN:
            self._cooldown = self._base_cooldown
            self._probe_in_flight = False
            self._move(BreakerState.CLOSED, "probe succeeded")

    def record_failure(self, kind: FailureKind, *, open_for_s: float | None = None) -> None:
        if self._state is BreakerState.HALF_OPEN:
            self._probe_in_flight = False
            self._trip(f"probe failed ({kind})", open_for_s)
            return
        if kind in ("quota", "rate_limit_long"):
            self._trip(kind, open_for_s)
        elif kind == "schema":
            self._schema.append(True)
            if sum(self._schema) >= self._schema_threshold:
                self._trip("schema-invalid threshold", open_for_s)
        else:
            self._consecutive += 1
            if self._consecutive >= self._n_fail:
                self._trip(f"{self._consecutive} consecutive {kind} failures", open_for_s)

    def _trip(self, reason: str, open_for_s: float | None) -> None:
        duration = max(self._cooldown, open_for_s or 0.0)
        self._open_until = self._clock() + duration
        self._cooldown = min(self._cooldown * 2, self._max_cooldown)
        self._consecutive = 0
        self._schema.clear()
        self._move(BreakerState.OPEN, reason)

    def _move(self, new: BreakerState, reason: str) -> None:
        if new is not self._state:
            self.transitions.append((self._state, new, reason))
            self._state = new

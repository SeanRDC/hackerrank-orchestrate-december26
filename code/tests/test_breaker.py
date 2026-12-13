from __future__ import annotations

from agent.breaker import BreakerState, CircuitBreaker
from tests.conftest import FakeClock


def _breaker(clock: FakeClock) -> CircuitBreaker:
    return CircuitBreaker("m|chat", consecutive_failures=3, schema_window=10, schema_threshold=3,
                          cooldown_s=60, max_cooldown_s=300, clock=clock)


def test_consecutive_failures_open_then_half_open_probe_closes(clock: FakeClock) -> None:
    br = _breaker(clock)
    for _ in range(2):
        br.record_failure("server")
    assert br.state is BreakerState.CLOSED
    br.record_success()                    # success resets the streak
    for _ in range(3):
        br.record_failure("transport")
    assert br.state is BreakerState.OPEN and not br.allow()
    clock.advance(60)
    assert br.state is BreakerState.HALF_OPEN
    assert br.allow() and not br.allow()  # exactly one probe
    br.record_success()
    assert br.state is BreakerState.CLOSED
    assert [t[1] for t in br.transitions] == [BreakerState.OPEN, BreakerState.HALF_OPEN, BreakerState.CLOSED]


def test_failed_probe_reopens_with_doubled_cooldown(clock: FakeClock) -> None:
    br = _breaker(clock)
    for _ in range(3):
        br.record_failure("server")
    clock.advance(60)
    assert br.allow()
    br.record_failure("server")
    assert br.state is BreakerState.OPEN and br.open_for_s == 120
    clock.advance(120)
    assert br.state is BreakerState.HALF_OPEN


def test_schema_window_and_quota(clock: FakeClock) -> None:
    br = _breaker(clock)
    for _ in range(2):
        br.record_failure("schema")
        br.record_success()                # successes don't clear schema strikes in the window
    assert br.state is BreakerState.CLOSED
    br.record_failure("schema")
    assert br.state is BreakerState.OPEN

    q = _breaker(clock)
    q.record_failure("quota", open_for_s=3600)  # daily quota: stay open until the reset
    assert q.state is BreakerState.OPEN and q.open_for_s == 3600

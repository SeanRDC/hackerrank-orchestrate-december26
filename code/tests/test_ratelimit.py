from __future__ import annotations

import asyncio
import random

import pytest

from agent.ratelimit import QuotaExhausted, RateLimiter, RequestTooLarge, parse_duration
from agent.routing import LimitSeed
from tests.conftest import FakeClock


def _limiter(clock: FakeClock, **seed) -> RateLimiter:
    return RateLimiter({"m": LimitSeed(**seed)}, clock=clock, sleep=clock.sleep, rng=random.Random(0),
                       jitter_max_s=0.5, max_wait_s=90.0)


@pytest.mark.parametrize("raw,expected", [("2m59.56s", 179.56), ("7.66s", 7.66), ("1h2m3s", 3723.0),
                                          ("450ms", 0.45), ("12", 12.0), ("0.5", 0.5), ("", None), (None, None),
                                          ("soon", None)])
def test_parse_duration(raw, expected) -> None:
    got = parse_duration(raw)
    assert got == pytest.approx(expected) if expected is not None else got is None


async def test_headers_overwrite_local_state(clock: FakeClock) -> None:
    rl = _limiter(clock, tpm=8000, rpd=1000)
    rl.apply_headers("m", {"x-ratelimit-limit-tokens": "6000", "x-ratelimit-remaining-tokens": "100",
                           "x-ratelimit-limit-requests": "14400", "x-ratelimit-remaining-requests": "14370",
                           "x-ratelimit-reset-requests": "2m59.56s"})
    snap = rl.snapshot("m")
    assert snap["tpm"] == 6000 and snap["tpm_available"] == pytest.approx(100)
    assert snap["rpd"] == 14400 and snap["rpd_remaining"] == 14370


async def test_tpm_admission_waits_for_refill(clock: FakeClock) -> None:
    rl = _limiter(clock, tpm=600)               # 10 tokens / s
    for _ in range(2):
        async with rl.slot("m", 300):
            pass
    assert clock.sleeps == []
    async with rl.slot("m", 300):
        pass
    assert sum(clock.sleeps) == pytest.approx(30.0, abs=0.01)


async def test_reconcile_refunds_overestimate(clock: FakeClock) -> None:
    rl = _limiter(clock, tpm=6000)
    async with rl.slot("m", 1000) as res:
        pass
    assert rl.snapshot("m")["tpm_available"] == pytest.approx(5000)
    rl.reconcile(res, None, actual_tokens=200)
    assert rl.snapshot("m")["tpm_available"] == pytest.approx(5800)


async def test_rpm_sliding_window(clock: FakeClock) -> None:
    rl = _limiter(clock, rpm=2)
    for _ in range(3):
        async with rl.slot("m", 1):
            pass
    assert sum(clock.sleeps) == pytest.approx(60.0, abs=0.01)


async def test_retry_after_blocks_model_with_jitter(clock: FakeClock) -> None:
    rl = _limiter(clock, tpm=6000)
    delay = rl.on_rate_limited("m", {"retry-after": "7", "x-ratelimit-remaining-tokens": "5000"})
    assert 7.0 <= delay <= 7.5
    async with rl.slot("m", 10):
        pass
    assert sum(clock.sleeps) == pytest.approx(delay, abs=1e-6)


async def test_daily_exhaustion_raises_or_waits(clock: FakeClock) -> None:
    rl = _limiter(clock, rpd=1000)
    rl.apply_headers("m", {"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "3h"})
    with pytest.raises(QuotaExhausted) as ei:
        async with rl.slot("m", 1):
            pass
    assert ei.value.dimension == "rpd"
    rl.apply_headers("m", {"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "5s"})
    st = rl._state("m")

    async def reset_later() -> None:          # the next header refresh restores the budget
        await asyncio.sleep(0)
        st.rpd_remaining = 1000
    asyncio.get_running_loop().create_task(reset_later())
    async with rl.slot("m", 1):
        pass
    assert clock.sleeps and clock.sleeps[0] == pytest.approx(5.0)


async def test_tpd_and_oversize(clock: FakeClock) -> None:
    rl = _limiter(clock, tpm=8000, tpd=10000)
    for _ in range(2):
        async with rl.slot("m", 4000):
            pass
        clock.advance(60)
    with pytest.raises(QuotaExhausted) as ei:
        async with rl.slot("m", 4000):
            pass
    assert ei.value.dimension == "tpd"
    with pytest.raises(RequestTooLarge):
        async with rl.slot("m", 9000):
            pass


async def test_free_tier_concurrency_caps(clock: FakeClock) -> None:
    models = [f"m{i}" for i in range(4)]
    rl = RateLimiter({m: LimitSeed() for m in models}, per_model_concurrency=1, global_concurrency=3,
                     clock=clock, sleep=clock.sleep)
    active: dict[str, int] = {m: 0 for m in models}
    peak = {"global": 0, **{m: 0 for m in models}}

    async def call(model: str) -> None:
        async with rl.slot(model, 1):
            active[model] += 1
            peak[model] = max(peak[model], active[model])
            peak["global"] = max(peak["global"], sum(active.values()))
            for _ in range(5):
                await asyncio.sleep(0)
            active[model] -= 1

    await asyncio.gather(*(call(m) for m in models for _ in range(3)))
    assert all(peak[m] == 1 for m in models)
    assert peak["global"] == 3

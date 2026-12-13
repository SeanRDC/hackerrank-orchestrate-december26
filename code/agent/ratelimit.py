"""Async, header-driven per-model rate limiter (spec §4.1; Groq Free Tier, OPEN-2).

Dimensions per model
  * RPM: sliding 60 s window of request starts (seeded; Groq does not send RPM headers).
  * TPM: continuously refilled token bucket; `x-ratelimit-limit-tokens` / `x-ratelimit-remaining-tokens`
    overwrite the local estimate after every response (Groq: these headers always refer to TPM).
  * RPD: `x-ratelimit-limit-requests` / `-remaining-requests` / `-reset-requests` (Groq: RPD).
  * TPD: rolling 24 h ledger of admitted tokens (seeded; not sent in headers).

Admission reserves `estimated_prompt_tokens + max_completion_tokens`; `reconcile` corrects it with the
real usage (cached prompt tokens do not count toward limits per Groq docs). A 429 blocks the model until
`retry-after` + jitter. Daily exhaustion beyond `max_wait_s` raises `QuotaExhausted` so the client can
open the breaker and fall back. Concurrency: per-model semaphore (default 1), then a global one (default 3);
quota waits happen before taking a global slot so one throttled model never starves the others.
"""
from __future__ import annotations

import asyncio
import random
import re
import time
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import AsyncIterator, Awaitable, Callable, Mapping

from .routing import LimitSeed

DAY_S = 86_400.0
MINUTE_S = 60.0
_DURATION_TOKEN = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")


class QuotaExhausted(Exception):
    def __init__(self, model: str, dimension: str, reset_in_s: float | None) -> None:
        self.model, self.dimension, self.reset_in_s = model, dimension, reset_in_s
        super().__init__(f"{model}: {dimension} quota exhausted (reset in {reset_in_s if reset_in_s is not None else '?'} s)")


class RequestTooLarge(Exception):
    pass


def parse_duration(value: str | None) -> float | None:
    """Parse Groq durations ('2m59.56s', '7.66s', '1h2m', '450ms') or bare seconds ('12', '0.5')."""
    if value is None:
        return None
    v = value.strip()
    if not v:
        return None
    try:
        return max(0.0, float(v))
    except ValueError:
        pass
    parts = _DURATION_TOKEN.findall(v)
    if not parts or "".join(n + u for n, u in parts) != v.replace(" ", ""):
        return None
    scale = {"h": 3600.0, "m": 60.0, "s": 1.0, "ms": 0.001}
    return sum(float(n) * scale[u] for n, u in parts)


def _int_header(headers: Mapping[str, str], name: str) -> int | None:
    raw = headers.get(name)
    if raw is None:
        return None
    try:
        return int(float(raw))
    except ValueError:
        return None


@dataclass
class Reservation:
    model: str
    est_tokens: int
    admitted_at: float


@dataclass
class _ModelState:
    rpm: int | None
    rpd: int | None
    tpm: int | None
    tpd: int | None
    tpm_available: float
    tpm_updated: float
    req_times: deque[float] = field(default_factory=deque)
    tpd_events: deque[tuple[float, int]] = field(default_factory=deque)
    rpd_remaining: int | None = None
    rpd_reset_at: float | None = None
    blocked_until: float = 0.0


Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]


class RateLimiter:
    def __init__(self, seeds: Mapping[str, LimitSeed], *, per_model_concurrency: int = 1,
                 global_concurrency: int = 3, clock: Clock = time.monotonic, sleep: Sleep = asyncio.sleep,
                 rng: random.Random | None = None, jitter_max_s: float = 0.5, max_wait_s: float = 90.0) -> None:
        if per_model_concurrency < 1 or global_concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        self._seeds = dict(seeds)
        self._per_model = per_model_concurrency
        self._global = asyncio.Semaphore(global_concurrency)
        self._model_sems: dict[str, asyncio.Semaphore] = {}
        self._states: dict[str, _ModelState] = {}
        self._clock, self._sleep = clock, sleep
        self._rng = rng or random.Random()
        self._jitter_max, self._max_wait = jitter_max_s, max_wait_s

    # -- state ------------------------------------------------------------------------------------------
    def _state(self, model: str) -> _ModelState:
        st = self._states.get(model)
        if st is None:
            seed = self._seeds.get(model, LimitSeed())
            st = _ModelState(rpm=seed.rpm, rpd=seed.rpd, tpm=seed.tpm, tpd=seed.tpd,
                             tpm_available=float(seed.tpm or 0), tpm_updated=self._clock())
            self._states[model] = st
        return st

    def snapshot(self, model: str) -> dict[str, float | int | None]:
        st = self._state(model)
        now = self._clock()
        self._refill(st, now)
        self._prune(st, now)
        return {"rpm": st.rpm, "rpd": st.rpd, "tpm": st.tpm, "tpd": st.tpd,
                "tpm_available": round(st.tpm_available, 3), "rpd_remaining": st.rpd_remaining,
                "requests_last_minute": len(st.req_times), "tokens_last_day": sum(t for _, t in st.tpd_events),
                "blocked_for_s": round(max(0.0, st.blocked_until - now), 3)}

    def tpd_remaining_fraction(self, model: str) -> float | None:
        """Share of the day's token budget still free (local ledger incl. primed usage); None if no TPD seed."""
        st = self._state(model)
        if not st.tpd:
            return None
        self._prune(st, self._clock())
        used = sum(t for _, t in st.tpd_events)
        return max(0.0, 1.0 - used / st.tpd)

    def prime_tpd(self, model: str, tokens: int, age_s: float = 0.0) -> None:
        """Seed usage already spent today (e.g. from earlier runs' usage ledgers) so spillover sees it."""
        if tokens > 0 and 0 <= age_s < DAY_S:
            st = self._state(model)
            st.tpd_events.append((self._clock() - age_s, int(tokens)))
            st.tpd_events = deque(sorted(st.tpd_events))

    def _refill(self, st: _ModelState, now: float) -> None:
        if st.tpm:
            st.tpm_available = min(float(st.tpm), st.tpm_available + (now - st.tpm_updated) * st.tpm / MINUTE_S)
        st.tpm_updated = now

    @staticmethod
    def _prune(st: _ModelState, now: float) -> None:
        while st.req_times and st.req_times[0] <= now - MINUTE_S:
            st.req_times.popleft()
        while st.tpd_events and st.tpd_events[0][0] <= now - DAY_S:
            st.tpd_events.popleft()

    # -- admission --------------------------------------------------------------------------------------
    @asynccontextmanager
    async def slot(self, model: str, est_tokens: int) -> AsyncIterator[Reservation]:
        sem = self._model_sems.setdefault(model, asyncio.Semaphore(self._per_model))
        async with sem:
            reservation = await self._admit(model, est_tokens)
            async with self._global:
                yield reservation

    async def _admit(self, model: str, est: int) -> Reservation:
        st = self._state(model)
        if st.tpm and est > st.tpm:
            raise RequestTooLarge(f"{model}: estimated {est} tokens exceed TPM {st.tpm}")
        while True:
            now = self._clock()
            self._refill(st, now)
            self._prune(st, now)
            waits: list[float] = []
            if st.rpd_reset_at is not None and now >= st.rpd_reset_at:
                st.rpd_remaining, st.rpd_reset_at = None, None   # window rolled over; next headers re-seed
            if st.blocked_until > now:
                waits.append(st.blocked_until - now)
            if st.rpd_remaining is not None and st.rpd_remaining <= 0:
                reset = None if st.rpd_reset_at is None else st.rpd_reset_at - now
                if reset is None or reset > self._max_wait:
                    raise QuotaExhausted(model, "rpd", reset)
                waits.append(reset)
            if st.tpd is not None:
                used = sum(t for _, t in st.tpd_events)
                if used + est > st.tpd:
                    free_at = st.tpd_events[0][0] + DAY_S - now if st.tpd_events else 0.0
                    if free_at > self._max_wait:
                        raise QuotaExhausted(model, "tpd", free_at)
                    waits.append(free_at)
            if st.rpm and len(st.req_times) >= st.rpm:
                waits.append(st.req_times[0] + MINUTE_S - now)
            if st.tpm and st.tpm_available < est:
                waits.append((est - st.tpm_available) * MINUTE_S / st.tpm)
            wait = max(waits, default=0.0)
            if wait <= 0:
                st.req_times.append(now)
                st.tpd_events.append((now, est))
                if st.tpm:
                    st.tpm_available -= est
                if st.rpd_remaining is not None:
                    st.rpd_remaining -= 1
                return Reservation(model, est, now)
            await self._sleep(max(wait, 0.001))

    # -- feedback ---------------------------------------------------------------------------------------
    def reconcile(self, reservation: Reservation, headers: Mapping[str, str] | None,
                  actual_tokens: int | None) -> None:
        st = self._state(reservation.model)
        now = self._clock()
        self._refill(st, now)
        if actual_tokens is not None:
            delta = actual_tokens - reservation.est_tokens
            if st.tpm:
                st.tpm_available = min(float(st.tpm), st.tpm_available - delta)
            st.tpd_events.append((now, delta))
        if headers:
            self.apply_headers(reservation.model, headers)

    def apply_headers(self, model: str, headers: Mapping[str, str]) -> None:
        st = self._state(model)
        now = self._clock()
        h = {k.lower(): v for k, v in headers.items()}
        if (v := _int_header(h, "x-ratelimit-limit-requests")) is not None:
            st.rpd = v
        if (v := _int_header(h, "x-ratelimit-remaining-requests")) is not None:
            st.rpd_remaining = v
        if (d := parse_duration(h.get("x-ratelimit-reset-requests"))) is not None:
            st.rpd_reset_at = now + d
        if (v := _int_header(h, "x-ratelimit-limit-tokens")) is not None:
            st.tpm = v
        if (v := _int_header(h, "x-ratelimit-remaining-tokens")) is not None:
            st.tpm_available = float(min(v, st.tpm)) if st.tpm else float(v)
            st.tpm_updated = now

    def on_rate_limited(self, model: str, headers: Mapping[str, str] | None) -> float:
        """Record a 429; returns the delay (retry-after + jitter) before the model may be called again."""
        st = self._state(model)
        h = {k.lower(): v for k, v in (headers or {}).items()}
        base = (parse_duration(h.get("retry-after")) or parse_duration(h.get("x-ratelimit-reset-tokens"))
                or parse_duration(h.get("x-ratelimit-reset-requests")) or 1.0)
        delay = base + self._rng.uniform(0.0, self._jitter_max)
        st.blocked_until = max(st.blocked_until, self._clock() + delay)
        if h:
            self.apply_headers(model, h)
        return delay

    def retry_after(self, headers: Mapping[str, str] | None) -> float | None:
        h = {k.lower(): v for k, v in (headers or {}).items()}
        return parse_duration(h.get("retry-after"))

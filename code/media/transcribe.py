"""Whisper transcription over Groq ``POST /audio/transcriptions`` (spec §2.2 media_asr, §4).

* Role ``media_asr``: ``whisper-large-v3-turbo`` → ``whisper-large-v3``.
* Every attempt goes through the shared ``RateLimiter`` (RPM/RPD + per-model and global semaphores), the
  per-(model, ``audio_transcriptions``) circuit breaker, and an ``AudioBudget`` for the audio-seconds-per-
  hour/day limits (which the token limiter does not model).
* One ledger line per attempt in the client's usage file (``runs/media_index_usage.jsonl`` for indexing),
  with ``audio_seconds``, ``billed_audio_seconds`` (Groq bills a 10 s minimum) and an estimated list cost.
* ``verbose_json`` + ``timestamp_granularities[]=segment``; segments come back as milliseconds with
  ``no_speech_prob`` kept so music-only hallucinations can be discounted downstream.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

import httpx

from agent.groq_client import (AllModelsFailed, AuthError, GroqClient, ModelUnavailable, NonRetryableError,
                               RateLimitedError, ServerError, TransportFailure, _error_text)
from agent.jsonl import append_jsonl
from agent.ratelimit import QuotaExhausted
from agent.redaction import redact_text

ROLE = "media_asr"
ENDPOINT = "audio_transcriptions"
MIN_BILLED_S = 10.0
HOUR_S, DAY_S = 3600.0, 86_400.0


class AudioBudget:
    """Sliding-window audio-seconds budget per model (hour and day)."""

    def __init__(self, per_hour: int | None, per_day: int | None, *, clock: Callable[[], float] = time.monotonic,
                 max_wait_s: float = 90.0) -> None:
        self.per_hour, self.per_day, self._clock, self._max_wait = per_hour, per_day, clock, max_wait_s
        self._events: deque[tuple[float, float]] = deque()

    def _used(self, window: float, now: float) -> float:
        return sum(s for t, s in self._events if t > now - window)

    def wait_for(self, seconds: float) -> float:
        """Seconds to wait before ``seconds`` of audio fit; raises QuotaExhausted if beyond ``max_wait``."""
        now = self._clock()
        while self._events and self._events[0][0] <= now - DAY_S:
            self._events.popleft()
        waits = [0.0]
        for limit, window, name in ((self.per_hour, HOUR_S, "audio_seconds_per_hour"),
                                    (self.per_day, DAY_S, "audio_seconds_per_day")):
            if limit is None:
                continue
            if seconds > limit:
                raise QuotaExhausted("audio", name, None)
            used = self._used(window, now)
            if used + seconds > limit:
                # earliest time enough seconds age out of the window
                acc, need = 0.0, used + seconds - limit
                for t, s in self._events:
                    if t > now - window:
                        acc += s
                        if acc >= need:
                            waits.append(t + window - now)
                            break
        wait = max(waits)
        if wait > self._max_wait:
            raise QuotaExhausted("audio", "audio_seconds", wait)
        return wait

    def commit(self, seconds: float) -> None:
        self._events.append((self._clock(), seconds))


@dataclass(frozen=True)
class TranscriptSegment:
    start_ms: int
    end_ms: int
    text: str
    avg_logprob: float | None = None
    no_speech_prob: float | None = None

    @property
    def likely_no_speech(self) -> bool:
        """Whisper's own no-speech probability, or a segment with no letters/digits (music-only beds come back
        as "." with no_speech_prob 0.0 in the live run)."""
        if not any(ch.isalnum() for ch in self.text):
            return True
        return self.no_speech_prob is not None and self.no_speech_prob >= 0.6


@dataclass(frozen=True)
class Transcript:
    model: str
    fallback_depth: int
    language: str | None
    duration_s: float | None
    text: str
    segments: tuple[TranscriptSegment, ...] = field(default_factory=tuple)
    request_id: str | None = None


def parse_verbose_json(body: dict[str, Any], model: str, depth: int, request_id: str | None) -> Transcript:
    segs = []
    for s in body.get("segments") or []:
        try:
            segs.append(TranscriptSegment(start_ms=int(round(float(s["start"]) * 1000)),
                                          end_ms=int(round(float(s["end"]) * 1000)), text=str(s.get("text", "")).strip(),
                                          avg_logprob=s.get("avg_logprob"), no_speech_prob=s.get("no_speech_prob")))
        except (KeyError, TypeError, ValueError):
            continue
    dur = body.get("duration")
    return Transcript(model=model, fallback_depth=depth, language=body.get("language"),
                      duration_s=float(dur) if isinstance(dur, (int, float)) else None,
                      text=str(body.get("text", "")).strip(), segments=tuple(segs), request_id=request_id)


class Transcriber:
    def __init__(self, client: GroqClient, *, clock: Callable[[], float] | None = None, sleep=None, rng=None) -> None:
        self.c = client
        self._clock = clock or client._clock
        self._sleep = sleep or client._sleep
        self._rng = rng or client._rng
        spec = client.routing.roles[ROLE]
        self.chain = list(spec.chain)
        self.temperature = spec.temperature
        self.budgets = {m: AudioBudget(client.routing.models[m].limits.audio_seconds_per_hour,
                                       client.routing.models[m].limits.audio_seconds_per_day, clock=self._clock,
                                       max_wait_s=client.s.breaker_max_retry_after_s) for m in self.chain}
        self.calls = 0

    def _price(self, model: str) -> float | None:
        row = self.c.routing.pricing.models.get(model)
        return None if row is None else row.per_audio_hour

    def _ledger(self, *, model: str, depth: int, attempt: int, status: str, http_status: int | None = None,
                latency_ms: float | None = None, audio_s: float = 0.0, request_id: str | None = None,
                media_path: str | None = None, error: str | None = None) -> None:
        billed = max(MIN_BILLED_S, audio_s) if status == "ok" else 0.0
        price = self._price(model)
        append_jsonl(self.c.usage_path, {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "run_id": self.c.run_id,
            "case_id": None, "stage": "media_asr", "role": ROLE, "model": model,
            "family": self.c.routing.models[model].family, "fallback_depth": depth, "attempt": attempt,
            "status": status, "http_status": http_status,
            "latency_ms": None if latency_ms is None else round(latency_ms, 1),
            "prompt_tokens": 0, "cached_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
            "audio_seconds": round(audio_s, 3), "billed_audio_seconds": round(billed, 3),
            "est_cost_usd": None if price is None else round(billed / 3600 * price, 10),
            "request_id": request_id, "prefix_hash": None, "media_path": media_path,
            "error": None if error is None else redact_text(error)[:300]})

    async def transcribe(self, audio: bytes, *, filename: str, audio_seconds: float,
                         media_path: str | None = None) -> Transcript:
        failures: list[str] = []
        for depth, model in enumerate(self.chain):
            br = self.c.breaker(model, ENDPOINT)
            if not br.allow():
                self._ledger(model=model, depth=depth, attempt=0, status=f"skipped_breaker_{br.state.value}",
                             media_path=media_path)
                failures.append(f"{model}:breaker_{br.state.value}")
                continue
            try:
                return await self._try(model, depth, br, audio, filename, audio_seconds, media_path)
            except AuthError:
                raise
            except (ModelUnavailable, NonRetryableError, ServerError, TransportFailure, RateLimitedError) as exc:
                failures.append(f"{model}:{type(exc).__name__}")
        raise AllModelsFailed(ROLE, failures)

    async def _try(self, model, depth, br, audio, filename, audio_s, media_path) -> Transcript:
        attempts = self.c.s.retry_max_attempts
        for attempt in range(1, attempts + 1):
            try:
                wait = self.budgets[model].wait_for(audio_s)
            except QuotaExhausted as exc:
                br.record_failure("quota", open_for_s=exc.reset_in_s)
                self._ledger(model=model, depth=depth, attempt=attempt, status="quota_exhausted_audio",
                             media_path=media_path, error=str(exc))
                raise ModelUnavailable(str(exc)) from None
            if wait > 0:
                await self._sleep(wait)
            try:
                return await self._post(model, depth, br, audio, filename, audio_s, media_path, attempt)
            except (ServerError, TransportFailure, RateLimitedError) as exc:
                if attempt == attempts or br.state.value != "closed":
                    raise
                if not isinstance(exc, RateLimitedError):
                    await self._sleep(self._rng.uniform(0.0, min(self.c.s.retry_cap_s,
                                                                 self.c.s.retry_base_s * 2 ** (attempt - 1))))
        raise AssertionError("unreachable")  # pragma: no cover

    async def _post(self, model, depth, br, audio, filename, audio_s, media_path, attempt) -> Transcript:
        data: dict[str, Any] = {"model": model, "response_format": "verbose_json",
                                "timestamp_granularities[]": "segment"}
        if self.temperature is not None:
            data["temperature"] = str(self.temperature)
        try:
            async with self.c.limiter.slot(model, 0) as res:
                t0 = self._clock()
                self.calls += 1
                try:
                    r = await self.c.http.post("/audio/transcriptions", data=data,
                                               files={"file": (filename, audio, "audio/mpeg")})
                except httpx.TransportError as exc:
                    self.c.limiter.reconcile(res, None, 0)
                    br.record_failure("transport")
                    self._ledger(model=model, depth=depth, attempt=attempt, status="transport_error",
                                 media_path=media_path, error=type(exc).__name__)
                    raise TransportFailure(f"{model}: {type(exc).__name__}") from None
                latency = (self._clock() - t0) * 1000
                self.c.limiter.reconcile(res, r.headers, 0)
        except QuotaExhausted as exc:
            br.record_failure("quota", open_for_s=exc.reset_in_s)
            self._ledger(model=model, depth=depth, attempt=attempt, status=f"quota_exhausted_{exc.dimension}",
                         media_path=media_path, error=str(exc))
            raise ModelUnavailable(str(exc)) from None
        rid = r.headers.get("x-request-id")
        if r.status_code == 200:
            body = r.json()
            t = parse_verbose_json(body, model, depth, rid)
            secs = t.duration_s if t.duration_s is not None else audio_s
            self.budgets[model].commit(max(MIN_BILLED_S, secs))
            br.record_success()
            self._ledger(model=model, depth=depth, attempt=attempt, status="ok", http_status=200, latency_ms=latency,
                         audio_s=secs, request_id=rid, media_path=media_path)
            return t
        text = _error_text(r)
        if r.status_code == 429:
            ra = self.c.limiter.retry_after(r.headers)
            if ra is not None and ra > self.c.s.breaker_max_retry_after_s:
                br.record_failure("rate_limit_long", open_for_s=ra)
                self._ledger(model=model, depth=depth, attempt=attempt, status="rate_limited_long", http_status=429,
                             latency_ms=latency, request_id=rid, media_path=media_path, error=text)
                raise ModelUnavailable(f"{model}: retry-after {ra:.0f}s")
            delay = self.c.limiter.on_rate_limited(model, r.headers)
            self._ledger(model=model, depth=depth, attempt=attempt, status="rate_limited", http_status=429,
                         latency_ms=latency, request_id=rid, media_path=media_path, error=text)
            raise RateLimitedError(delay)
        if r.status_code in (401, 403):
            self._ledger(model=model, depth=depth, attempt=attempt, status="auth_error", http_status=r.status_code,
                         request_id=rid, media_path=media_path)
            raise AuthError(f"HTTP {r.status_code} from Groq audio endpoint")
        if r.status_code >= 500 or r.status_code in (408, 409):
            br.record_failure("server")
            self._ledger(model=model, depth=depth, attempt=attempt, status="server_error", http_status=r.status_code,
                         latency_ms=latency, request_id=rid, media_path=media_path, error=text)
            raise ServerError(r.status_code, text)
        self._ledger(model=model, depth=depth, attempt=attempt, status="client_error", http_status=r.status_code,
                     latency_ms=latency, request_id=rid, media_path=media_path, error=text)
        raise NonRetryableError(r.status_code, text)


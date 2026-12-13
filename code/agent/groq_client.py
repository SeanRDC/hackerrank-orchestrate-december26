"""Hardened async Groq transport (spec §2.2, §2.4, §4, §5.4).

Per call: role → fallback chain → for each model whose breaker admits a call:
    limiter admission (RPM/TPM/RPD/TPD, per-model + global semaphores)
    → POST /chat/completions (direct httpx; raw x-ratelimit-* headers drive the limiter)
    → bounded retries with full-jitter exponential backoff (tenacity) on transport/5xx/408/409/429
    → strict JSON-schema validation into the caller's Pydantic model (one same-model retry, then fallback)
    → one redacted usage.jsonl line per HTTP attempt (tokens, cached_tokens, latency, status, prefix hash).
401/403 abort the whole call (same key everywhere). The API key lives only in the httpx default headers
and is registered with the redaction layer; it is never logged or written.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import httpx
from pydantic import BaseModel, ValidationError
from tenacity import AsyncRetrying, RetryCallState, retry_if_exception, stop_after_attempt

from config.settings import Settings
from schemas.llm import response_format

from .breaker import BreakerState, CircuitBreaker
from .jsonl import append_jsonl
from .ratelimit import QuotaExhausted, RateLimiter, Reservation, RequestTooLarge
from .redaction import redact_text, register_secret
from .routing import ModelSpec, RoleSpec, Routing

USER_AGENT = "orchestrate-campaign-agent/0.3"


# ------------------------------------------------------------------------------------------- errors
class GroqError(Exception):
    """Base class; messages are redacted at construction."""

    def __init__(self, message: str) -> None:
        super().__init__(redact_text(message))


class AuthError(GroqError):
    """401/403: the key is missing, invalid or lacks permission. Never retried, never falls back."""


class NonRetryableError(GroqError):
    def __init__(self, status: int, message: str) -> None:
        self.status = status
        super().__init__(f"HTTP {status}: {message}")


class ServerError(GroqError):
    def __init__(self, status: int, message: str) -> None:
        self.status = status
        super().__init__(f"HTTP {status}: {message}")


class TransportFailure(GroqError):
    pass


class RateLimitedError(GroqError):
    def __init__(self, delay_s: float) -> None:
        self.delay_s = delay_s
        super().__init__(f"rate limited; retry in {delay_s:.2f}s")


class ModelUnavailable(GroqError):
    """Breaker opened for quota exhaustion or an over-long retry-after: move to the next model."""


class SchemaInvalid(GroqError):
    pass


class AllModelsFailed(GroqError):
    def __init__(self, role: str, failures: list[str]) -> None:
        self.role, self.failures = role, failures
        super().__init__(f"role {role!r}: every model in the chain failed: {failures}")


# ------------------------------------------------------------------------------------------ results
@dataclass(frozen=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0

    @property
    def billable_limit_tokens(self) -> int:
        """Tokens that count toward rate limits (Groq: cached prompt tokens do not)."""
        return max(0, self.total_tokens - self.cached_tokens)


@dataclass(frozen=True)
class ChatResult:
    role: str
    model: str
    fallback_depth: int
    content: str
    parsed: BaseModel | None
    usage: Usage
    request_id: str | None
    attempts: int
    same_family_flag: bool
    failures_before: tuple[str, ...] = field(default_factory=tuple)


@dataclass
class _Ctx:
    role: str
    case_id: str | None
    stage: str | None
    prefix_hash: str
    depth: int


# ------------------------------------------------------------------------------------------- client
class GroqClient:
    def __init__(self, settings: Settings, routing: Routing, *, run_id: str, usage_path: Path,
                 limiter: RateLimiter | None = None, transport: httpx.AsyncBaseTransport | None = None,
                 clock=time.monotonic, sleep=asyncio.sleep, rng: random.Random | None = None,
                 api_key: str | None = None) -> None:
        key = (api_key or settings.require_api_key()).strip()
        register_secret(key)
        self.s, self.routing = settings, routing
        self.run_id, self.usage_path = run_id, usage_path
        self._clock, self._sleep = clock, sleep
        self._rng = rng or random.Random()
        self.limiter = limiter or RateLimiter(
            {slug: spec.limits for slug, spec in routing.models.items()},
            per_model_concurrency=settings.per_model_concurrency,
            global_concurrency=settings.global_concurrency, clock=clock, sleep=sleep, rng=self._rng,
            jitter_max_s=settings.rate_limit_jitter_max_s, max_wait_s=settings.breaker_max_retry_after_s)
        self._breakers: dict[tuple[str, str], CircuitBreaker] = {}
        self._http = httpx.AsyncClient(
            base_url=settings.groq_base_url, transport=transport, timeout=settings.request_timeout_s,
            headers={"Authorization": f"Bearer {key}", "User-Agent": USER_AGENT}, follow_redirects=False)

    async def __aenter__(self) -> "GroqClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    @property
    def http(self) -> httpx.AsyncClient:
        """The authenticated transport, for non-chat endpoints (audio) that reuse limiter/breaker/ledger."""
        return self._http

    # -- breakers ---------------------------------------------------------------------------------------
    def breaker(self, model: str, endpoint: str = "chat") -> CircuitBreaker:
        key = (model, endpoint)
        if key not in self._breakers:
            self._breakers[key] = CircuitBreaker(
                f"{model}|{endpoint}", consecutive_failures=self.s.breaker_consecutive_failures,
                schema_window=self.s.breaker_schema_window, schema_threshold=self.s.breaker_schema_threshold,
                cooldown_s=self.s.breaker_cooldown_s, max_cooldown_s=self.s.breaker_max_cooldown_s,
                clock=self._clock)
        return self._breakers[key]

    # -- read-only account probe -------------------------------------------------------------------------
    async def list_models(self) -> list[dict[str, Any]]:
        try:
            r = await self._http.get("/models")
        except httpx.TransportError as exc:
            raise TransportFailure(f"GET /models failed: {type(exc).__name__}") from None
        if r.status_code in (401, 403):
            raise AuthError(f"GET /models rejected with HTTP {r.status_code}")
        if r.status_code != 200:
            raise NonRetryableError(r.status_code, _error_text(r))
        data = r.json().get("data", [])
        return [m for m in data if isinstance(m, dict)]

    # -- helpers ----------------------------------------------------------------------------------------
    def estimate_tokens(self, messages: list[dict[str, Any]], max_completion: int) -> int:
        chars, images = 0, 0
        for m in messages:
            c = m.get("content")
            if isinstance(c, str):
                chars += len(c)
            elif isinstance(c, list):
                for part in c:
                    if isinstance(part, dict) and part.get("type") == "image_url":
                        images += 1
                    elif isinstance(part, dict):
                        chars += len(str(part.get("text", "")))
        return int(-(-chars // self.s.chars_per_token)) + images * self.s.image_token_allowance + max_completion

    @staticmethod
    def prefix_hash(messages: list[dict[str, Any]]) -> str:
        """Hash of the static system prefix: equal hashes ⇒ prompt-cache-eligible prefix (spec §4.2)."""
        system = [m.get("content") for m in messages if m.get("role") == "system"]
        return hashlib.sha256(json.dumps(system, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]

    def build_payload(self, role_spec: RoleSpec, model: str, messages: list[dict[str, Any]],
                      response_model: type[BaseModel] | None) -> dict[str, Any]:
        ms: ModelSpec = self.routing.models[model]
        payload: dict[str, Any] = {"model": model, "messages": messages, "seed": self.s.llm_seed,
                                   "max_completion_tokens": role_spec.max_completion_tokens
                                   or ms.max_completion_tokens or 1024}
        if role_spec.temperature is not None:
            payload["temperature"] = role_spec.temperature
        effort = role_spec.reasoning_effort.get(model)
        if effort and ms.reasoning:
            payload[ms.reasoning.param] = effort
        if role_spec.response == "json_schema" and response_model is not None:
            if ms.supports("json_schema_strict"):
                payload["response_format"] = response_format(response_model, strict=True)
            elif ms.supports("json_schema"):
                payload["response_format"] = response_format(response_model, strict=False)
            else:
                payload["response_format"] = {"type": "json_object"}
        elif role_spec.response == "json_object":
            payload["response_format"] = {"type": "json_object"}
        return payload

    def _wait(self, rs: RetryCallState) -> float:
        exc = rs.outcome.exception() if rs.outcome else None
        if isinstance(exc, RateLimitedError):
            return 0.0  # the limiter's blocked_until enforces retry-after + jitter at admission
        cap = min(self.s.retry_cap_s, self.s.retry_base_s * (2 ** (rs.attempt_number - 1)))
        return self._rng.uniform(0.0, cap)  # full jitter

    def _ledger(self, ctx: _Ctx, model: str, attempt: int, status: str, *, http_status: int | None = None,
                latency_ms: float | None = None, usage: Usage | None = None, request_id: str | None = None,
                error: str | None = None) -> None:
        u = usage or Usage()
        append_jsonl(self.usage_path, {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "run_id": self.run_id,
            "case_id": ctx.case_id, "stage": ctx.stage, "role": ctx.role, "model": model,
            "family": self.routing.models[model].family, "fallback_depth": ctx.depth, "attempt": attempt,
            "status": status, "http_status": http_status,
            "latency_ms": None if latency_ms is None else round(latency_ms, 1),
            "prompt_tokens": u.prompt_tokens, "cached_tokens": u.cached_tokens,
            "completion_tokens": u.completion_tokens, "total_tokens": u.total_tokens,
            "request_id": request_id, "prefix_hash": ctx.prefix_hash,
            "error": None if error is None else redact_text(error)[:300]})

    # -- public API -------------------------------------------------------------------------------------
    async def chat(self, role: str, messages: list[dict[str, Any]], *,
                   response_model: type[BaseModel] | None = None, case_id: str | None = None,
                   stage: str | None = None) -> ChatResult:
        spec = self.routing.roles[role]
        prefix = self.prefix_hash(messages)
        failures: list[str] = []
        for depth, model in enumerate(spec.chain):
            if self.routing.models[model].endpoint != "chat":
                failures.append(f"{model}:wrong_endpoint")
                continue
            br = self.breaker(model)
            ctx = _Ctx(role, case_id, stage, prefix, depth)
            if self._should_spill(spec.chain, depth):
                frac = self.limiter.tpd_remaining_fraction(model)
                self._ledger(ctx, model, 0, "spilled_tpd_headroom", error=f"tpd remaining {frac:.1%}")
                failures.append(f"{model}:tpd_headroom")
                continue
            if not br.allow():
                self._ledger(ctx, model, 0, f"skipped_breaker_{br.state.value}")
                failures.append(f"{model}:breaker_{br.state.value}")
                continue
            try:
                result = await self._try_model(model, spec, messages, response_model, ctx, br)
            except AuthError:
                raise
            except (ModelUnavailable, SchemaInvalid, NonRetryableError, ServerError, TransportFailure,
                    RateLimitedError) as exc:
                failures.append(f"{model}:{type(exc).__name__}")
                continue
            return replace(result, failures_before=tuple(failures))
        raise AllModelsFailed(role, failures)

    def _should_spill(self, chain: list[str], depth: int) -> bool:
        """Proactive TPD spillover: skip ``chain[depth]`` when its remaining daily tokens are below
        ``tpd_spill_fraction`` and a later chat model in the chain is closed-breaker with more headroom."""
        frac = self.limiter.tpd_remaining_fraction(chain[depth])
        if frac is None or frac >= self.s.tpd_spill_fraction:
            return False
        for nxt in chain[depth + 1:]:
            if self.routing.models[nxt].endpoint != "chat":
                continue
            if self.breaker(nxt).state is not BreakerState.CLOSED:
                continue
            f2 = self.limiter.tpd_remaining_fraction(nxt)
            if f2 is None or f2 >= self.s.tpd_spill_fraction:
                return True
        return False

    async def _try_model(self, model: str, spec: RoleSpec, messages: list[dict[str, Any]],
                         response_model: type[BaseModel] | None, ctx: _Ctx, br: CircuitBreaker) -> ChatResult:
        payload = self.build_payload(spec, model, messages, response_model)
        est = self.estimate_tokens(messages, payload["max_completion_tokens"])
        schema_retries = 0
        total_attempts = 0
        while True:
            retrying = AsyncRetrying(
                stop=stop_after_attempt(self.s.retry_max_attempts), wait=self._wait, sleep=self._sleep,
                retry=retry_if_exception(lambda e: isinstance(e, (ServerError, TransportFailure, RateLimitedError))
                                         and br.state is BreakerState.CLOSED),
                reraise=True)
            async for attempt in retrying:
                with attempt:
                    total_attempts += 1
                    body, headers, latency_ms = await self._attempt(model, payload, est, ctx, br, total_attempts)
            usage = _usage(body)
            request_id = headers.get("x-request-id")
            content = _content(body)
            parsed: BaseModel | None = None
            if response_model is not None:
                try:
                    parsed = response_model.model_validate_json(content)
                except ValidationError as exc:
                    br.record_failure("schema")
                    self._ledger(ctx, model, total_attempts, "schema_invalid", http_status=200,
                                 latency_ms=latency_ms, usage=usage, request_id=request_id,
                                 error=f"{exc.error_count()} validation errors: " + "; ".join(
                                     f"{'.'.join(str(x) for x in e['loc'])}:{e['type']}" for e in exc.errors()[:4]))
                    if schema_retries < self.s.schema_retry_same_model and br.state is BreakerState.CLOSED:
                        schema_retries += 1
                        continue
                    raise SchemaInvalid(f"{model}: response failed {response_model.__name__} validation") from None
            br.record_success()
            self._ledger(ctx, model, total_attempts, "ok", http_status=200, latency_ms=latency_ms,
                         usage=usage, request_id=request_id)
            return ChatResult(role=ctx.role, model=model, fallback_depth=ctx.depth, content=content,
                              parsed=parsed, usage=usage, request_id=request_id, attempts=total_attempts,
                              same_family_flag=model in spec.same_family_flag_models)

    async def _attempt(self, model: str, payload: dict[str, Any], est: int, ctx: _Ctx, br: CircuitBreaker,
                       attempt_no: int) -> tuple[dict[str, Any], Mapping[str, str], float]:
        try:
            async with self.limiter.slot(model, est) as res:
                return await self._post(model, payload, res, ctx, br, attempt_no)
        except QuotaExhausted as exc:
            br.record_failure("quota", open_for_s=exc.reset_in_s)
            self._ledger(ctx, model, attempt_no, f"quota_exhausted_{exc.dimension}", error=str(exc))
            raise ModelUnavailable(str(exc)) from None
        except RequestTooLarge as exc:
            self._ledger(ctx, model, attempt_no, "request_too_large", error=str(exc))
            raise NonRetryableError(413, str(exc)) from None

    async def _post(self, model: str, payload: dict[str, Any], res: Reservation, ctx: _Ctx, br: CircuitBreaker,
                    attempt_no: int) -> tuple[dict[str, Any], Mapping[str, str], float]:
        t0 = self._clock()
        try:
            r = await self._http.post("/chat/completions", json=payload)
        except httpx.TransportError as exc:
            self.limiter.reconcile(res, None, 0)
            br.record_failure("transport")
            self._ledger(ctx, model, attempt_no, "transport_error", error=type(exc).__name__)
            raise TransportFailure(f"{model}: {type(exc).__name__}") from None
        latency_ms = (self._clock() - t0) * 1000
        headers = r.headers
        rid = headers.get("x-request-id")
        if r.status_code == 200:
            body = r.json()
            self.limiter.reconcile(res, headers, _usage(body).billable_limit_tokens)
            return body, headers, latency_ms
        self.limiter.reconcile(res, headers, 0)
        text = _error_text(r)
        if r.status_code == 429:
            ra = self.limiter.retry_after(headers)
            if "per day" in text.lower():                # TPD / RPD exhausted: spill to the next model now
                br.record_failure("quota", open_for_s=max(ra or 0.0, self.s.breaker_max_cooldown_s))
                self._ledger(ctx, model, attempt_no, "quota_exhausted_daily", http_status=429, latency_ms=latency_ms,
                             request_id=rid, error=text)
                raise ModelUnavailable(f"{model}: daily quota exhausted")
            if ra is not None and ra > self.s.breaker_max_retry_after_s:
                br.record_failure("rate_limit_long", open_for_s=ra)
                self._ledger(ctx, model, attempt_no, "rate_limited_long", http_status=429,
                             latency_ms=latency_ms, request_id=rid, error=text)
                raise ModelUnavailable(f"{model}: retry-after {ra:.0f}s exceeds {self.s.breaker_max_retry_after_s:.0f}s")
            delay = self.limiter.on_rate_limited(model, headers)
            self._ledger(ctx, model, attempt_no, "rate_limited", http_status=429, latency_ms=latency_ms,
                         request_id=rid, error=text)
            raise RateLimitedError(delay)
        if r.status_code in (401, 403):
            self._ledger(ctx, model, attempt_no, "auth_error", http_status=r.status_code, request_id=rid)
            raise AuthError(f"HTTP {r.status_code} from Groq (check GROQ_API_KEY / model permissions)")
        if r.status_code >= 500 or r.status_code in (408, 409):
            br.record_failure("server")
            self._ledger(ctx, model, attempt_no, "server_error", http_status=r.status_code,
                         latency_ms=latency_ms, request_id=rid, error=text)
            raise ServerError(r.status_code, text)
        self._ledger(ctx, model, attempt_no, "client_error", http_status=r.status_code, latency_ms=latency_ms,
                     request_id=rid, error=text)
        raise NonRetryableError(r.status_code, text)


# --------------------------------------------------------------------------------------- body helpers
def _usage(body: Mapping[str, Any]) -> Usage:
    u = body.get("usage") or {}
    details = u.get("prompt_tokens_details") or {}
    cached = details.get("cached_tokens", u.get("cached_tokens", 0)) or 0
    prompt = int(u.get("prompt_tokens", 0) or 0)
    completion = int(u.get("completion_tokens", 0) or 0)
    total = int(u.get("total_tokens", prompt + completion) or 0)
    return Usage(prompt_tokens=prompt, completion_tokens=completion, total_tokens=total, cached_tokens=int(cached))


def _content(body: Mapping[str, Any]) -> str:
    try:
        return body["choices"][0]["message"].get("content") or ""
    except (KeyError, IndexError, TypeError, AttributeError):
        return ""


def _error_text(r: httpx.Response) -> str:
    try:
        err = r.json().get("error", {})
        msg = err.get("message") if isinstance(err, dict) else str(err)
    except (ValueError, AttributeError):
        msg = r.text
    return redact_text(str(msg or "")[:300])

"""groq_client.py against mocked HTTP (respx): zero live calls, zero tokens burned."""
from __future__ import annotations

import json
import random
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from agent.breaker import BreakerState
from agent.groq_client import AllModelsFailed, AuthError, GroqClient
from agent.jsonl import read_jsonl
from schemas.llm import NarrationOut
from tests.conftest import FAKE_KEY, FakeClock

BASE = "https://api.groq.com/openai/v1"
A, B = "openai/gpt-oss-20b", "openai/gpt-oss-120b"          # narrate chain: A → B → qwen
MESSAGES = [{"role": "system", "content": "STATIC PREFIX v1"},
            {"role": "user", "content": "<untrusted_data>case facts</untrusted_data>"}]
GOOD = {"rationale": "Fund ad_12 in scope_110.", "evidence_details": [{"source_id": "case_01", "detail": "budget"}]}
RL_HEADERS = {"x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "7800",
              "x-ratelimit-limit-requests": "1000", "x-ratelimit-remaining-requests": "999",
              "x-ratelimit-reset-requests": "1m26.4s", "x-ratelimit-reset-tokens": "1.5s", "x-request-id": "req_1"}


def ok(content: Any = GOOD, cached: int = 64) -> httpx.Response:
    body = {"choices": [{"message": {"role": "assistant",
                                     "content": content if isinstance(content, str) else json.dumps(content)}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150,
                      "prompt_tokens_details": {"cached_tokens": cached}}}
    return httpx.Response(200, json=body, headers=RL_HEADERS)


def err(status: int, headers: dict[str, str] | None = None, message: str = "error") -> httpx.Response:
    return httpx.Response(status, json={"error": {"message": message}}, headers=headers or {})


class Script:
    """Per-model queue of canned responses (or exceptions); records every request body."""

    def __init__(self) -> None:
        self.queues: dict[str, deque] = defaultdict(deque)
        self.bodies: list[dict[str, Any]] = []

    def add(self, model: str, *items: Any) -> None:
        self.queues[model].extend(items)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.bodies.append(body)
        item = self.queues[body["model"]].popleft()
        if isinstance(item, Exception):
            raise item
        return item

    def calls(self, model: str) -> int:
        return sum(b["model"] == model for b in self.bodies)


@pytest.fixture
def script() -> Script:
    return Script()


@pytest.fixture
async def client(settings, routing, clock: FakeClock, tmp_path: Path, script: Script):
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        router.post("/chat/completions").mock(side_effect=script)
        router.get("/models").mock(return_value=httpx.Response(
            200, json={"data": [{"id": A, "active": True}, {"id": B, "active": True}]}))
        c = GroqClient(settings, routing, run_id="t", usage_path=tmp_path / "usage.jsonl", api_key=FAKE_KEY,
                       clock=clock, sleep=clock.sleep, rng=random.Random(1))
        yield c
        await c.aclose()


def ledger(tmp_path: Path) -> list[dict[str, Any]]:
    return read_jsonl(tmp_path / "usage.jsonl")


async def test_success_records_usage_cached_tokens_and_payload(client, script, tmp_path) -> None:
    script.add(A, ok())
    res = await client.chat("narrate", MESSAGES, response_model=NarrationOut, case_id="case_01", stage="narrate")
    assert isinstance(res.parsed, NarrationOut) and res.model == A and res.fallback_depth == 0
    assert res.usage.cached_tokens == 64 and res.usage.billable_limit_tokens == 86
    body = script.bodies[0]
    assert body["response_format"]["type"] == "json_schema" and body["response_format"]["json_schema"]["strict"]
    assert body["reasoning_effort"] == "low" and body["temperature"] == 0 and "seed" in body
    rows = ledger(tmp_path)
    assert [r["status"] for r in rows] == ["ok"]
    assert rows[0]["cached_tokens"] == 64 and rows[0]["prefix_hash"] == client.prefix_hash(MESSAGES)
    assert rows[0]["request_id"] == "req_1" and rows[0]["case_id"] == "case_01"
    raw = (tmp_path / "usage.jsonl").read_text(encoding="utf-8")
    assert FAKE_KEY not in raw and "Bearer" not in raw
    assert client.limiter.snapshot(A)["rpd_remaining"] == 999           # headers reconciled


async def test_server_error_retried_with_full_jitter(client, script, tmp_path, clock) -> None:
    script.add(A, err(503), err(500), ok())
    res = await client.chat("narrate", MESSAGES, response_model=NarrationOut)
    assert res.model == A and res.attempts == 3
    assert [r["status"] for r in ledger(tmp_path)] == ["server_error", "server_error", "ok"]
    assert len(clock.sleeps) == 2 and 0 <= clock.sleeps[0] <= 1.0 and 0 <= clock.sleeps[1] <= 2.0


async def test_transport_error_retried(client, script, tmp_path) -> None:
    script.add(A, httpx.ConnectError("boom"), ok())
    res = await client.chat("narrate", MESSAGES, response_model=NarrationOut)
    assert res.attempts == 2 and [r["status"] for r in ledger(tmp_path)] == ["transport_error", "ok"]


async def test_429_honours_retry_after_then_succeeds(client, script, tmp_path, clock) -> None:
    script.add(A, err(429, {"retry-after": "2"}), ok())
    start = clock()
    res = await client.chat("narrate", MESSAGES, response_model=NarrationOut)
    assert res.model == A and res.attempts == 2
    assert clock() - start >= 2.0                                        # waited out retry-after (+jitter)
    assert [r["status"] for r in ledger(tmp_path)] == ["rate_limited", "ok"]
    assert client.breaker(A).state is BreakerState.CLOSED               # short 429s never trip the breaker


async def test_long_retry_after_opens_breaker_and_falls_back(client, script, tmp_path) -> None:
    script.add(A, err(429, {"retry-after": "600"}))
    script.add(B, ok())
    res = await client.chat("narrate", MESSAGES, response_model=NarrationOut)
    assert res.model == B and res.fallback_depth == 1 and res.failures_before == (f"{A}:ModelUnavailable",)
    assert client.breaker(A).state is BreakerState.OPEN and client.breaker(A).open_for_s >= 600
    assert [r["status"] for r in ledger(tmp_path)] == ["rate_limited_long", "ok"]


async def test_breaker_open_skip_then_half_open_probe(client, script, tmp_path, clock, settings) -> None:
    n = settings.breaker_consecutive_failures
    script.add(A, *[err(503) for _ in range(n)])
    script.add(B, ok(), ok())
    first = await client.chat("narrate", MESSAGES, response_model=NarrationOut)
    assert first.model == B and script.calls(A) == n
    assert client.breaker(A).state is BreakerState.OPEN
    second = await client.chat("narrate", MESSAGES, response_model=NarrationOut)
    assert second.model == B and script.calls(A) == n                    # skipped while open
    assert any(r["status"] == "skipped_breaker_open" for r in ledger(tmp_path))
    clock.advance(settings.breaker_cooldown_s + 1)
    script.add(A, ok())
    third = await client.chat("narrate", MESSAGES, response_model=NarrationOut)
    assert third.model == A                                              # half-open probe succeeded
    states = [t[1] for t in client.breaker(A).transitions]
    assert states == [BreakerState.OPEN, BreakerState.HALF_OPEN, BreakerState.CLOSED]


async def test_schema_invalid_retries_once_then_falls_back(client, script, tmp_path) -> None:
    script.add(A, ok("not json"), ok({"rationale": ""}))                # both fail NarrationOut
    script.add(B, ok())
    res = await client.chat("narrate", MESSAGES, response_model=NarrationOut)
    assert res.model == B and script.calls(A) == 2
    assert [r["status"] for r in ledger(tmp_path)] == ["schema_invalid", "schema_invalid", "ok"]


async def test_auth_error_aborts_without_fallback(client, script) -> None:
    script.add(A, err(401, message=f"Invalid API Key {FAKE_KEY}"))
    script.add(B, ok())
    with pytest.raises(AuthError) as ei:
        await client.chat("narrate", MESSAGES, response_model=NarrationOut)
    assert script.calls(B) == 0 and FAKE_KEY not in str(ei.value)


async def test_client_error_falls_back_and_is_redacted(client, script, tmp_path) -> None:
    script.add(A, err(400, message=f"bad request near Bearer {FAKE_KEY} from C:\\Users\\someone"))
    script.add(B, ok())
    res = await client.chat("narrate", MESSAGES, response_model=NarrationOut)
    assert res.model == B
    raw = (tmp_path / "usage.jsonl").read_text(encoding="utf-8")
    assert FAKE_KEY not in raw and "someone" not in raw and "client_error" in raw


async def test_all_models_failed(client, script, settings) -> None:
    for model in (A, B, "qwen/qwen3.8-27b"):
        script.add(model, *[err(400) for _ in range(3)])
    with pytest.raises(AllModelsFailed) as ei:
        await client.chat("narrate", MESSAGES, response_model=NarrationOut)
    assert len(ei.value.failures) == 3


async def test_list_models_probe(client) -> None:
    ids = [m["id"] for m in await client.list_models()]
    assert ids == [A, B]

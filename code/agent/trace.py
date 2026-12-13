"""Structured per-case trace (spec §3.2, §6.1; scored traces in ``code.zip``).

One ``TraceRecorder`` per case collects, in order:

* state transitions (``NEW → SCREEN → … → DONE``),
* tool calls made through ``agent.tools.AgentToolkit`` (args, status, elapsed time, compact summary, record IDs),
* screening verdicts from ``agent.screen`` (chunk counts, max score, quarantined sources, ``screen_degraded``),
* LLM calls (stage, model, fallback index, prompt version, tokens, latency, repair round, status),
* verifier rounds (issues, repair actions, ``fallback_skeleton_used``),
* the final summary (allocation count, totals, verdict flags).

``write()`` turns the trace into JSON, runs it through ``agent.redaction.redact`` and writes it
atomically (same-directory temporary file, ``flush`` + ``fsync``, ``os.replace``) to
``runs/<run_id>/traces/<case_id>.json`` as UTF-8 with LF line endings. The recorder never stores raw
untrusted text it does not need: screening entries keep a SHA-256 and the source label only.
"""
from __future__ import annotations

import enum
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field

from .redaction import redact, redact_text

TRACE_SCHEMA_VERSION = "trace-v1"
CASE_ID_RE = re.compile(r"^case_\d{1,6}$")
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SUMMARY_MAX_CHARS = 2_000      # one tool-call summary, serialized
ERROR_MAX_CHARS = 300

ToolStatus = Literal["ok", "empty", "refused", "error"]
LLMStatus = Literal["ok", "schema_invalid", "fallback", "failed", "skipped"]


class CaseState(str, enum.Enum):
    """Per-case states of spec §3.2. The transition *table* is enforced by the orchestrator (later step)."""
    NEW = "NEW"
    SCREEN = "SCREEN"
    QUARANTINE = "QUARANTINE"
    TRIAGE = "TRIAGE"
    EVIDENCE = "EVIDENCE"
    ENRICH = "ENRICH"
    SYNTHESIZE = "SYNTHESIZE"
    VERIFY = "VERIFY"
    REPAIR = "REPAIR"
    FALLBACK_SKELETON = "FALLBACK_SKELETON"
    CHECKPOINT = "CHECKPOINT"
    DONE = "DONE"
    FAILED = "FAILED"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(ts: datetime) -> str:
    return ts.isoformat(timespec="milliseconds")


class _Rec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class StateTransition(_Rec):
    seq: int = Field(ge=0)
    from_state: CaseState | None
    to_state: CaseState
    timestamp: str
    reason: str = ""


class ToolCallRecord(_Rec):
    seq: int = Field(ge=0)
    tool_name: str
    args: dict[str, Any]
    status: ToolStatus
    elapsed_ms: float = Field(ge=0)
    summary: dict[str, Any] = Field(default_factory=dict)
    record_ids: tuple[str, ...] = ()
    message: str | None = None


class ScreenEntry(_Rec):
    source: str                         # e.g. "question", "ad_copy:ad_54", "limit_reason:ad-limit_7"
    text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    chunks: int = Field(ge=0)
    max_score: float = Field(ge=0, le=1)
    verdict: Literal["ALLOW", "QUARANTINE"]
    method: Literal["guard", "heuristic"]
    cached: bool = False
    degraded: bool = False
    matched_patterns: tuple[str, ...] = ()
    model: str | None = None
    packed: bool = False


class ScreeningSummary(_Rec):
    texts: int = 0
    chunks: int = 0
    max_score: float = 0.0
    quarantined: tuple[ScreenEntry, ...] = ()
    screen_degraded: bool = False
    entries: tuple[ScreenEntry, ...] = ()


class LLMCallRecord(_Rec):
    seq: int = Field(ge=0)
    stage: str
    role: str
    model: str | None
    fallback_index: int | None = Field(default=None, ge=0)
    prompt_version: str | None = None
    prompt_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    latency_ms: float | None = Field(default=None, ge=0)
    repair_round: int = Field(default=0, ge=0)
    status: LLMStatus
    attempts: int = Field(default=1, ge=0)
    request_id: str | None = None
    failures_before: tuple[str, ...] = ()


class VerifierRound(_Rec):
    round: int = Field(ge=0)
    issues: tuple[str, ...] = ()
    repair_actions: tuple[str, ...] = ()
    fallback_skeleton_used: bool = False


class FinalSummary(_Rec):
    allocation_count: int = Field(ge=0)
    total_allocated_usd: int = Field(ge=0)
    unallocated_usd: int = Field(ge=0)
    verdict_flags: tuple[str, ...] = ()


class CaseTrace(_Rec):
    schema_version: Literal["trace-v1"] = TRACE_SCHEMA_VERSION
    case_id: str = Field(pattern=CASE_ID_RE.pattern)
    run_id: str = Field(pattern=RUN_ID_RE.pattern)
    started_at: str
    completed_at: str | None
    input_hash: str | None
    family: str | None
    tier: Literal["A", "B", "C"] | None
    modifiers: tuple[str, ...] = ()
    state_transitions: tuple[StateTransition, ...] = ()
    tool_calls: tuple[ToolCallRecord, ...] = ()
    screening: ScreeningSummary = Field(default_factory=ScreeningSummary)
    llm_calls: tuple[LLMCallRecord, ...] = ()
    verifier_rounds: tuple[VerifierRound, ...] = ()
    final_summary: FinalSummary | None = None
    notes: tuple[str, ...] = ()


def _compact(value: Any, limit: int = SUMMARY_MAX_CHARS) -> dict[str, Any]:
    """JSON-safe, size-capped copy of a tool summary (keeps traces small and auditable)."""
    data = json.loads(json.dumps(value, ensure_ascii=False, default=str))
    text = json.dumps(data, ensure_ascii=False, sort_keys=True)
    if len(text) <= limit:
        return data if isinstance(data, dict) else {"value": data}
    return {"truncated": True, "preview": text[:limit]}


class TraceRecorder:
    """Mutable, thread-safe builder of one ``CaseTrace``. Cheap to create; nothing is written until ``write``."""

    def __init__(self, case_id: str, run_id: str, *, now: Callable[[], datetime] = utc_now,
                 perf: Callable[[], float] = time.perf_counter) -> None:
        if not CASE_ID_RE.match(case_id):
            raise ValueError(f"invalid case_id {case_id!r}")
        if not RUN_ID_RE.match(run_id):
            raise ValueError(f"invalid run_id {run_id!r}")
        self.case_id, self.run_id = case_id, run_id
        self._now, self.perf = now, perf
        self._lock = threading.Lock()
        self.started_at = _iso(now())
        self.completed_at: str | None = None
        self.input_hash: str | None = None
        self.family: str | None = None
        self.tier: str | None = None
        self.modifiers: tuple[str, ...] = ()
        self.state: CaseState | None = None
        self._transitions: list[StateTransition] = []
        self._tools: list[ToolCallRecord] = []
        self._screen: list[ScreenEntry] = []
        self._llm: list[LLMCallRecord] = []
        self._rounds: list[VerifierRound] = []
        self._final: FinalSummary | None = None
        self._notes: list[str] = []
        self.transition(CaseState.NEW, "case accepted")

    # -- identity / triage -------------------------------------------------------------------------------
    def set_input_hash(self, input_hash: str) -> None:
        if not re.fullmatch(r"[0-9a-f]{64}", input_hash):
            raise ValueError("input_hash must be a sha256 hex digest")
        self.input_hash = input_hash

    def set_triage(self, family: str, tier: str, modifiers: Iterable[str] = ()) -> None:
        if tier not in ("A", "B", "C"):
            raise ValueError(f"invalid tier {tier!r}")
        self.family, self.tier, self.modifiers = family, tier, tuple(modifiers)

    def note(self, text: str) -> None:
        with self._lock:
            self._notes.append(redact_text(text)[:ERROR_MAX_CHARS])

    # -- events --------------------------------------------------------------------------------------------
    def transition(self, to_state: CaseState | str, reason: str = "") -> None:
        new = CaseState(to_state)
        with self._lock:
            self._transitions.append(StateTransition(seq=len(self._transitions), from_state=self.state, to_state=new,
                                                     timestamp=_iso(self._now()), reason=reason))
            self.state = new

    def record_tool_call(self, tool_name: str, args: Mapping[str, Any], status: ToolStatus, elapsed_ms: float, *,
                         summary: Mapping[str, Any] | None = None, record_ids: Iterable[str] = (),
                         message: str | None = None) -> ToolCallRecord:
        with self._lock:
            rec = ToolCallRecord(seq=len(self._tools), tool_name=tool_name, args=_compact(dict(args), 500),
                                 status=status, elapsed_ms=round(max(0.0, elapsed_ms), 3),
                                 summary=_compact(dict(summary or {})),
                                 record_ids=tuple(dict.fromkeys(record_ids)),
                                 message=None if message is None else redact_text(message)[:ERROR_MAX_CHARS])
            self._tools.append(rec)
            return rec

    def record_screening(self, entries: Iterable[ScreenEntry]) -> None:
        with self._lock:
            self._screen.extend(entries)

    def record_llm_call(self, *, stage: str, role: str, model: str | None, status: LLMStatus,
                        fallback_index: int | None = None, prompt_version: str | None = None, prompt_tokens: int = 0,
                        cached_tokens: int = 0, completion_tokens: int = 0, latency_ms: float | None = None,
                        repair_round: int = 0, attempts: int = 1, request_id: str | None = None,
                        failures_before: Iterable[str] = ()) -> LLMCallRecord:
        with self._lock:
            rec = LLMCallRecord(seq=len(self._llm), stage=stage, role=role, model=model, fallback_index=fallback_index,
                                prompt_version=prompt_version, prompt_tokens=prompt_tokens, cached_tokens=cached_tokens,
                                completion_tokens=completion_tokens,
                                latency_ms=None if latency_ms is None else round(latency_ms, 1),
                                repair_round=repair_round, status=status, attempts=attempts, request_id=request_id,
                                failures_before=tuple(failures_before))
            self._llm.append(rec)
            return rec

    def record_chat_result(self, result: Any, *, stage: str, prompt_version: str | None = None,
                           repair_round: int = 0, latency_ms: float | None = None) -> LLMCallRecord:
        """Adapter for ``agent.groq_client.ChatResult`` (duck-typed to keep this module transport-free)."""
        u = result.usage
        return self.record_llm_call(stage=stage, role=result.role, model=result.model,
                                    status="fallback" if result.fallback_depth else "ok",
                                    fallback_index=result.fallback_depth, prompt_version=prompt_version,
                                    prompt_tokens=u.prompt_tokens, cached_tokens=u.cached_tokens,
                                    completion_tokens=u.completion_tokens, latency_ms=latency_ms,
                                    repair_round=repair_round, attempts=result.attempts,
                                    request_id=result.request_id, failures_before=result.failures_before)

    def record_verifier_round(self, issues: Iterable[str], repair_actions: Iterable[str] = (), *,
                              fallback_skeleton_used: bool = False) -> VerifierRound:
        with self._lock:
            rec = VerifierRound(round=len(self._rounds), issues=tuple(issues), repair_actions=tuple(repair_actions),
                                fallback_skeleton_used=fallback_skeleton_used)
            self._rounds.append(rec)
            return rec

    def finalize(self, *, allocation_count: int, total_allocated_usd: int, unallocated_usd: int,
                 verdict_flags: Iterable[str] = ()) -> None:
        with self._lock:
            self._final = FinalSummary(allocation_count=allocation_count, total_allocated_usd=total_allocated_usd,
                                       unallocated_usd=unallocated_usd, verdict_flags=tuple(verdict_flags))
            self.completed_at = _iso(self._now())

    # -- views ---------------------------------------------------------------------------------------------
    @property
    def tool_calls(self) -> tuple[ToolCallRecord, ...]:
        return tuple(self._tools)

    def screening_summary(self) -> ScreeningSummary:
        entries = tuple(self._screen)
        quarantined = tuple(e for e in entries if e.verdict == "QUARANTINE")
        return ScreeningSummary(texts=len(entries), chunks=sum(e.chunks for e in entries),
                                max_score=max((e.max_score for e in entries), default=0.0),
                                quarantined=quarantined, screen_degraded=any(e.degraded for e in entries),
                                entries=entries)

    def build(self) -> CaseTrace:
        with self._lock:
            return CaseTrace(case_id=self.case_id, run_id=self.run_id, started_at=self.started_at,
                             completed_at=self.completed_at, input_hash=self.input_hash, family=self.family,
                             tier=self.tier, modifiers=self.modifiers, state_transitions=tuple(self._transitions),
                             tool_calls=tuple(self._tools), screening=self.screening_summary(),
                             llm_calls=tuple(self._llm), verifier_rounds=tuple(self._rounds),
                             final_summary=self._final, notes=tuple(self._notes))

    def to_json(self) -> str:
        """Redacted, deterministic-key-order JSON text (LF, trailing newline)."""
        payload = redact(self.build().model_dump(mode="json"))
        return json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"

    def trace_path(self, runs_dir: Path) -> Path:
        return Path(runs_dir) / self.run_id / "traces" / f"{self.case_id}.json"

    def write(self, runs_dir: Path) -> Path:
        path = self.trace_path(runs_dir)
        atomic_write_text(path, self.to_json())
        return path


def atomic_write_text(path: Path, text: str) -> None:
    """Write UTF-8/LF text via a same-directory temp file + fsync + ``os.replace`` (no torn files)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def load_trace(path: Path) -> CaseTrace:
    return CaseTrace.model_validate_json(path.read_text(encoding="utf-8"))

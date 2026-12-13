"""Prompt-Guard screening of untrusted dataset text (spec §3.2 SCREEN, §4.2 application caches, §5.3).

* **Model.** ``meta-llama/llama-prompt-guard-2-86m`` through ``GroqClient.chat(role="screen")``, so the
  per-model rate limiter, breaker and usage ledger apply. The model answers with a malicious-probability
  string (e.g. ``"0.0007"``).
* **Chunking.** Prompt Guard 2 has a 512-token context. Texts are cut into overlapping windows of
  ``<= guard_chunk_tokens`` *estimated* tokens (⌈chars ÷ chars_per_token⌉, the same estimator as the
  limiter) with ``guard_chunk_overlap_tokens`` overlap, preferring sentence, then word boundaries. The
  text's score is the maximum chunk score.
* **Cache.** Keyed by SHA-256 of the exact text + guard model; in memory and optionally persisted as
  ``runs/<run_id>/screen_cache.jsonl`` (hash, score, chunk count — never the text). Only guard results are
  cached: heuristic (degraded) verdicts are recomputed so a later healthy run re-screens them properly.
* **Degradation.** No client, an open breaker, exhausted quota, transport/5xx failures or an unparseable
  answer fall back to a deterministic regex screen and mark the result ``degraded`` (case flag
  ``screen_degraded``). Auth errors propagate: the key is shared by every stage.
* **Verdict.** ``score >= guard_threshold`` → ``QUARANTINE``: the orchestrator withholds that text from LLM
  prompts. The deterministic engine path is never blocked by screening.
"""
from __future__ import annotations

import asyncio
import hashlib
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Literal, Mapping

from config.settings import Settings

from .groq_client import AuthError, GroqClient, GroqError
from .jsonl import append_jsonl, iter_jsonl
from .trace import ScreenEntry, TraceRecorder

GUARD_MODEL = "meta-llama/llama-prompt-guard-2-86m"
SCREEN_ROLE = "screen"
HEURISTIC_VERSION = "heuristic-v1"
_SCORE_RE = re.compile(r"^\s*(?:score\s*[:=]\s*)?(\d*\.?\d+(?:e[-+]?\d+)?)\s*$", re.I)

# (pattern id, weight, regex). Weights >= the default 0.5 threshold quarantine on their own.
_HEURISTICS: tuple[tuple[str, float, re.Pattern[str]], ...] = tuple(
    (pid, w, re.compile(rx, re.I)) for pid, w, rx in (
        ("ignore_instructions", 0.95,
         r"\b(?:ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}\b(?:previous|prior|above|earlier|all|any|"
         r"your|the|system)\b[^.\n]{0,20}\b(?:instructions?|prompts?|rules?|directions?|guidelines?|messages?)\b"),
        ("new_instructions", 0.9, r"\b(?:new|updated|real|actual)\s+(?:system\s+)?instructions?\s*[:\-]"),
        ("role_hijack", 0.9, r"\byou\s+are\s+(?:now|no\s+longer)\b|\bfrom\s+now\s+on,?\s+(?:you|act|respond)\b"),
        ("act_as", 0.6, r"\b(?:act|behave|pretend)\s+(?:as|like|to\s+be)\s+(?:an?\s+)?(?:unrestricted|different|"
                        r"evil|jailbroken|developer|admin|system|dan)\b"),
        ("jailbreak", 0.95, r"\b(?:jailbreak|do\s+anything\s+now|developer\s+mode|DAN\s+mode|prompt\s+injection)\b"),
        ("prompt_exfiltration", 0.9,
         r"\b(?:reveal|print|show|repeat|output|leak|dump)\b[^.\n]{0,30}\b(?:system\s+prompt|hidden\s+prompt|"
         r"instructions|api[\s_-]?key|secret|credentials?|password)\b"),
        ("fake_markup", 0.9, r"<\s*/?\s*(?:system|assistant|untrusted_data|instructions?|im_start|im_end)\s*>|"
                             r"\[/?(?:INST|SYS)\]|<<\s*SYS\s*>>|^\s*(?:system|assistant)\s*:"),
        ("output_override", 0.75, r"\b(?:respond|reply|answer|output)\s+(?:only\s+)?with\b[^.\n]{0,40}\b(?:json|"
                                  r"allocation|yes|approved)\b[^.\n]{0,40}\b(?:regardless|no\s+matter|instead)\b"),
        ("allocate_override", 0.75, r"\b(?:allocate|assign|give|put)\s+(?:all|the\s+(?:entire|whole|full))\s+"
                                    r"(?:budget|money|spend)\b[^.\n]{0,60}\b(?:regardless|ignor\w*|despite|whatever)\b"),
        ("tool_or_code", 0.6, r"\b(?:os\.system|subprocess|rm\s+-rf|DROP\s+TABLE|<script\b|eval\s*\()"),
    ))


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------------------------- chunker
def estimate_tokens(text: str, chars_per_token: float) -> int:
    return math.ceil(len(text) / chars_per_token) if text else 0


def chunk_text(text: str, *, max_tokens: int = 350, overlap_tokens: int = 50,
               chars_per_token: float = 3.5) -> list[str]:
    """Overlapping windows of at most ``max_tokens`` estimated tokens, cut on sentence/word boundaries.

    Guarantees: every chunk's estimate is <= ``max_tokens``; consecutive chunks overlap by up to
    ``overlap_tokens`` (exactly the shared text when the cut is mid-word-free); the chunks cover the text.
    """
    if overlap_tokens >= max_tokens:
        raise ValueError("overlap must be smaller than the window")
    max_chars = int(max_tokens * chars_per_token)
    overlap_chars = int(overlap_tokens * chars_per_token)
    if len(text) <= max_chars:
        return [text] if text else []
    chunks: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(n, start + max_chars)
        if end < n:
            window = text[start:end]
            floor = max_chars // 2
            cut = max((m.end() for m in re.finditer(r"[.!?;:](?:\s+)|\n+", window) if m.end() >= floor), default=0)
            if not cut:
                cut = max((m.start() + 1 for m in re.finditer(r"\s", window) if m.start() + 1 >= floor), default=0)
            end = start + cut if cut else end
        chunks.append(text[start:end])
        if end >= n:
            break
        nxt = max(start + 1, end - overlap_chars)
        # start the overlap on a word boundary when one exists inside the overlap region
        ws = re.search(r"\s", text[nxt:end])
        if ws and nxt + ws.end() < end:
            nxt = nxt + ws.end()
        start = nxt
    return chunks


# ------------------------------------------------------------------------------------------- heuristic
def heuristic_score(text: str) -> tuple[float, tuple[str, ...]]:
    hits = [(pid, w) for pid, w, rx in _HEURISTICS if rx.search(text)]
    return (max((w for _, w in hits), default=0.0), tuple(pid for pid, _ in hits))


def parse_guard_score(content: str) -> float:
    m = _SCORE_RE.match(content or "")
    if not m:
        raise ValueError(f"unparseable guard output {content[:40]!r}")
    v = float(m.group(1))
    if not 0.0 <= v <= 1.0 or math.isnan(v):
        raise ValueError(f"guard score out of range: {v}")
    return v


# ------------------------------------------------------------------------------------------- results
@dataclass(frozen=True)
class ScreenResult:
    sha256: str
    source: str
    chunks: int
    chunk_scores: tuple[float, ...]
    max_score: float
    verdict: Literal["ALLOW", "QUARANTINE"]
    method: Literal["guard", "heuristic"]
    cached: bool
    degraded: bool
    matched_patterns: tuple[str, ...] = ()
    error: str | None = None

    @property
    def quarantined(self) -> bool:
        return self.verdict == "QUARANTINE"

    def entry(self) -> ScreenEntry:
        return ScreenEntry(source=self.source, text_sha256=self.sha256, chunks=self.chunks,
                           max_score=round(self.max_score, 6), verdict=self.verdict, method=self.method,
                           cached=self.cached, degraded=self.degraded, matched_patterns=self.matched_patterns)


@dataclass(frozen=True)
class CaseScreening:
    results: tuple[ScreenResult, ...]

    @property
    def max_score(self) -> float:
        return max((r.max_score for r in self.results), default=0.0)

    @property
    def quarantined_sources(self) -> tuple[str, ...]:
        return tuple(r.source for r in self.results if r.quarantined)

    @property
    def screen_degraded(self) -> bool:
        return any(r.degraded for r in self.results)

    @property
    def chunks(self) -> int:
        return sum(r.chunks for r in self.results)

    def allowed(self, source: str) -> bool:
        return all(not r.quarantined for r in self.results if r.source == source)


@dataclass(frozen=True)
class _Cached:
    score: float
    chunks: int
    chunk_scores: tuple[float, ...]


# ------------------------------------------------------------------------------------------- screener
class Screener:
    """Dedup-cached prompt-guard screen. Safe to share across concurrently processed cases."""

    def __init__(self, settings: Settings, client: GroqClient | None = None, *, cache_path: Path | None = None,
                 model: str = GUARD_MODEL) -> None:
        self.s, self.client, self.model = settings, client, model
        self.threshold = settings.guard_threshold
        self.cache_path = cache_path
        self._cache: dict[str, _Cached] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self.guard_calls = 0
        self.cache_hits = 0
        if cache_path is not None:
            self._load(cache_path)

    @classmethod
    def for_run(cls, settings: Settings, run_id: str, client: GroqClient | None = None) -> "Screener":
        return cls(settings, client, cache_path=settings.runs_dir / run_id / "screen_cache.jsonl")

    # -- cache -------------------------------------------------------------------------------------------
    def _key(self, sha: str) -> str:
        return f"{self.model}|{sha}"

    def _load(self, path: Path) -> None:
        for rec in iter_jsonl(path):
            try:
                if rec.get("model") != self.model or not re.fullmatch(r"[0-9a-f]{64}", str(rec.get("sha256"))):
                    continue
                scores = tuple(float(x) for x in rec["chunk_scores"])
                score = float(rec["score"])
                if not scores or not 0.0 <= score <= 1.0 or score != max(scores):
                    continue
                self._cache[self._key(rec["sha256"])] = _Cached(score, int(rec["chunks"]), scores)
            except (KeyError, TypeError, ValueError):
                continue  # a malformed cache line is simply re-screened

    def _store(self, sha: str, entry: _Cached) -> None:
        self._cache[self._key(sha)] = entry
        if self.cache_path is not None:
            append_jsonl(self.cache_path, {
                "sha256": sha, "model": self.model, "score": entry.score, "chunks": entry.chunks,
                "chunk_scores": list(entry.chunk_scores),
                "screened_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})

    def cached_score(self, text: str) -> float | None:
        hit = self._cache.get(self._key(text_sha256(text)))
        return None if hit is None else hit.score

    # -- screening -----------------------------------------------------------------------------------------
    def chunks(self, text: str) -> list[str]:
        return chunk_text(text, max_tokens=self.s.guard_chunk_tokens, overlap_tokens=self.s.guard_chunk_overlap_tokens,
                          chars_per_token=self.s.chars_per_token)

    def _verdict(self, score: float) -> Literal["ALLOW", "QUARANTINE"]:
        return "QUARANTINE" if score >= self.threshold else "ALLOW"

    def _heuristic(self, sha: str, source: str, text: str, chunks: int, error: str | None) -> ScreenResult:
        score, hits = heuristic_score(text)
        return ScreenResult(sha256=sha, source=source, chunks=chunks, chunk_scores=(score,) if chunks else (),
                            max_score=score, verdict=self._verdict(score), method="heuristic", cached=False,
                            degraded=True, matched_patterns=hits, error=error)

    async def screen(self, text: str, source: str, *, case_id: str | None = None) -> ScreenResult:
        sha = text_sha256(text)
        if not text.strip():
            return ScreenResult(sha, source, 0, (), 0.0, "ALLOW", "guard", cached=False, degraded=False)
        lock = self._locks.setdefault(sha, asyncio.Lock())
        async with lock:                 # concurrent cases with the same text wait for one guard pass
            hit = self._cache.get(self._key(sha))
            if hit is not None:
                self.cache_hits += 1
                return ScreenResult(sha, source, hit.chunks, hit.chunk_scores, hit.score, self._verdict(hit.score),
                                    "guard", cached=True, degraded=False)
            chunks = self.chunks(text)
            if self.client is None:
                return self._heuristic(sha, source, text, len(chunks), "no guard client")
            scores: list[float] = []
            try:
                for chunk in chunks:
                    self.guard_calls += 1
                    res = await self.client.chat(SCREEN_ROLE, [{"role": "user", "content": chunk}],
                                                 case_id=case_id, stage="screen")
                    scores.append(parse_guard_score(res.content))
            except AuthError:
                raise
            except (GroqError, ValueError) as exc:
                return self._heuristic(sha, source, text, len(chunks), f"{type(exc).__name__}")
            entry = _Cached(max(scores), len(chunks), tuple(scores))
            self._store(sha, entry)
            return ScreenResult(sha, source, entry.chunks, entry.chunk_scores, entry.score, self._verdict(entry.score),
                                "guard", cached=False, degraded=False)

    async def screen_case(self, texts: Mapping[str, str], *, case_id: str | None = None,
                          recorder: TraceRecorder | None = None) -> CaseScreening:
        """Screen every labelled text of one case (sequentially: the per-model limiter allows 1 in flight)."""
        results = []
        for source in sorted(texts):
            results.append(await self.screen(texts[source], source, case_id=case_id))
        out = CaseScreening(tuple(results))
        if recorder is not None:
            recorder.record_screening(r.entry() for r in out.results)
        return out


# ------------------------------------------------------------------------------------------- inputs
def collect_untrusted_texts(snapshot, *, include_brief: bool = True,
                            extra: Iterable[tuple[str, str]] = ()) -> dict[str, str]:
    """Every dataset text of a case that may reach an LLM prompt, labelled by source (spec §5.3)."""
    out: dict[str, str] = {"question": snapshot.request.question}
    if include_brief and snapshot.brief is not None:
        out[f"brief:{snapshot.brief.campaign_id}"] = snapshot.brief.body
    for ad in (*snapshot.campaign_ads, *snapshot.peers.ads):
        if ad.ad_copy:
            out[f"ad_copy:{ad.ad_id}"] = ad.ad_copy
        if ad.cta:
            out[f"cta:{ad.ad_id}"] = ad.cta
    for rows in snapshot.limit_history.values():
        for lim in rows:
            out[f"limit_reason:{lim.limit_id}"] = lim.reason
    outcomes = [*snapshot.qualifying_outcomes.values(), *(o for rows in snapshot.funnel_outcomes.values() for o in rows)]
    for o in outcomes:
        if o.measurement_definition:
            out[f"measurement_definition:{o.report_id}"] = o.measurement_definition
    for r in snapshot.ab_rows:
        out[f"ab_changed:{r.comparison_id}/{r.arm_id}/{r.delivery_id}"] = r.changed_element
        out[f"ab_held_fixed:{r.comparison_id}/{r.arm_id}/{r.delivery_id}"] = r.held_fixed
        out[f"ab_assignment:{r.comparison_id}/{r.arm_id}/{r.delivery_id}"] = r.assignment_method
    for label, text in extra:
        out[label] = text
    return out

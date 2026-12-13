"""One-time, resume-safe multimodal media index → ``code/media/media_index.jsonl`` (spec §2.2, §4.2, OPEN-1).

Per asset (keyed by ``(media_path, sha256, prompt_version)``; ``media_path`` is dataset-relative, e.g.
``media/starbucks/x.mp4``, exactly as ``agent.tools`` looks facts up):

* image: ffprobe → Pillow re-encode (EXIF/metadata stripped, ≤ 1024 px) → one vision call.
* video: ffprobe → keyframe plan (openings, end card, linked segment windows, anchors; ≤ 9, 400 ms dedup)
  → ffmpeg frames → vision calls of ≤ 3 frames; in parallel ffmpeg 16 kHz mono MP3 → Whisper
  (verbose_json, segment timestamps). Python merges both into a timestamped dossier.

Writes are append + fsync (a torn tail is truncated first); the latest line per key wins on load. An
asset whose models fail is written with ``degraded = true`` and its reasons (``index_degraded``); quota
exhaustion / open breakers instead **defer** the asset (nothing written) and stop the run so a later
``index-media`` resumes it. API calls are ledgered in ``runs/media_index_usage.jsonl`` (separate from the
agent run's ``usage.jsonl``). Temporary frames/audio live only in ``runs/media_work/`` and are removed.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Literal, Sequence

from pydantic import Field

from agent.groq_client import AllModelsFailed, AuthError, GroqClient, GroqError
from agent.jsonl import append_jsonl, iter_jsonl, repair_jsonl_tail
from agent.redaction import contains_registered_secret, redact_text
from agent.routing import Routing
from config.settings import Settings
from data.loaders import resolve_media_part, split_media_path
from data.repository import Repository
from data.visibility import id_key
from schemas.base import StrictModel
from schemas.evidence import MediaFact

from .describe import VISION_PROMPT_VERSION, Describer, FrameBatchDescription, ItemCount
from .frames import (KEYFRAME_POLICY, SHEET_FRAMES, EncodedImage, clean_work_dir, contact_sheet, extract_audio,
                     extract_frame, mmss, plan_keyframes, reencode_jpeg, work_dir)
from .probe import MediaToolError, ProbeResult, probe
from .transcribe import Transcriber, Transcript

INDEX_SCHEMA = "media-index-v1"
ASR_PROMPT_VERSION = "media-asr-v1"
PROMPT_VERSION = f"{VISION_PROMPT_VERSION}+{ASR_PROMPT_VERSION}+{KEYFRAME_POLICY}"
# Earlier, still-valid prompt versions (the 13 live qwen entries of Step 7). Loaders accept them; new work uses
# PROMPT_VERSION. Order = preference when one path has several entries (later = preferred).
LEGACY_PROMPT_VERSIONS = ("media-vision-v1+media-asr-v1+keyframes-v1",)
ACCEPTED_PROMPT_VERSIONS = (*LEGACY_PROMPT_VERSIONS, PROMPT_VERSION)
VisionStatus = Literal["described", "pending", "failed"]
_CREDENTIAL = re.compile(r"gsk_[A-Za-z0-9]{10,}")


# ------------------------------------------------------------------------------------------- records
class ProbeMeta(StrictModel):
    size_bytes: int
    format_name: str | None = None
    duration_ms: int | None = None
    width: int | None = None
    height: int | None = None
    has_audio: bool = False
    video_codec: str | None = None
    audio_codec: str | None = None


class FrameEntry(StrictModel):
    timestamp_ms: int = Field(ge=0)
    timestamp_sec: float = Field(ge=0)
    timestamp_mmss: str
    reasons: tuple[str, ...] = ()
    on_screen_text: tuple[str, ...] = ()
    visual_summary: str = ""
    item_counts: tuple[ItemCount, ...] = ()
    cta_shown: str | None = None
    described: bool = True


class TranscriptSegmentOut(StrictModel):
    start_ms: int
    end_ms: int
    start_mmss: str
    end_mmss: str
    text: str
    no_speech_prob: float | None = None
    likely_no_speech: bool = False


class TranscriptOut(StrictModel):
    model: str
    language: str | None = None
    duration_s: float | None = None
    text: str = ""
    segments: tuple[TranscriptSegmentOut, ...] = ()


class AssetSummary(StrictModel):
    on_screen_text: tuple[str, ...] = ()
    visual_elements: tuple[str, ...] = ()
    item_counts: tuple[ItemCount, ...] = ()
    cta_shown: str | None = None
    detected_language: str | None = None
    opening_hook: str | None = None


class IndexUsage(StrictModel):
    vision_calls: int = 0
    asr_calls: int = 0
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    audio_seconds: float = 0.0


class MediaIndexEntry(StrictModel):
    schema_version: Literal["media-index-v1"] = INDEX_SCHEMA
    media_path: str = Field(pattern=r"^media/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+\.(?:jpg|jpeg|png|mp4)$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    prompt_version: str
    kind: Literal["image", "video"]
    ad_ids: tuple[str, ...] = ()
    segment_windows_ms: tuple[tuple[int, int], ...] = ()
    probe: ProbeMeta
    summary: AssetSummary = Field(default_factory=AssetSummary)
    frames: tuple[FrameEntry, ...] = ()
    transcript: TranscriptOut | None = None
    models: dict[str, str] = Field(default_factory=dict)
    vision_status: VisionStatus = "described"      # "pending" = audio-only entry awaiting a vision pass
    degraded: bool = False
    degraded_reasons: tuple[str, ...] = ()
    usage: IndexUsage = Field(default_factory=IndexUsage)
    indexed_at: str

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.media_path, self.sha256, self.prompt_version)

    def to_media_facts(self) -> tuple[MediaFact, ...]:
        """Flatten into ``schemas.evidence.MediaFact`` rows for ``AgentToolkit`` / ``build_evidence_bundle``."""
        base = dict(asset_sha256=self.sha256, relative_path=self.media_path, prompt_version=self.prompt_version,
                    degraded=self.degraded)
        vision = self.models.get("vision", "none")
        s = self.summary
        desc = "; ".join(x for x in (
            ", ".join(s.visual_elements),
            ", ".join(f"{c.count} {c.item}" for c in s.item_counts) and "counts: " + ", ".join(
                f"{c.count} {c.item}" for c in s.item_counts),
            s.cta_shown and f"CTA: {s.cta_shown}", s.detected_language and f"language: {s.detected_language}",
            s.opening_hook and f"hook: {s.opening_hook}") if x)
        if self.kind == "image":
            return (MediaFact(kind="image", text=" | ".join(s.on_screen_text), description=desc, model=vision, **base),)
        facts = [MediaFact(kind="video_meta", start_ms=0, end_ms=self.probe.duration_ms, text=" | ".join(s.on_screen_text),
                           description=desc, model=vision, **base)]
        for f in self.frames:
            facts.append(MediaFact(kind="video_frame", start_ms=f.timestamp_ms, end_ms=f.timestamp_ms,
                                   text=" | ".join(f.on_screen_text), model=vision,
                                   description="; ".join(x for x in (f.visual_summary, f.cta_shown and f"CTA: {f.cta_shown}") if x),
                                   **base))
        if self.transcript is not None:
            for seg in self.transcript.segments:
                facts.append(MediaFact(kind="video_transcript", start_ms=seg.start_ms, end_ms=seg.end_ms, text=seg.text,
                                       description="likely no speech" if seg.likely_no_speech else "",
                                       model=self.transcript.model, **base))
        return tuple(facts)


# ------------------------------------------------------------------------------------------- loader
class MediaIndex:
    """Lookup over index entries. Implements ``agent.tools.MediaIndexLike`` (``facts_for(media_path)``)."""

    def __init__(self, entries: Iterable[MediaIndexEntry], *,
                 prompt_versions: Sequence[str] | None = ACCEPTED_PROMPT_VERSIONS) -> None:
        self.by_key: dict[tuple[str, str, str], MediaIndexEntry] = {}
        for e in entries:
            self.by_key[e.key] = e                                   # latest line per key wins
        self.by_path: dict[str, MediaIndexEntry] = {}
        for e in self.by_key.values():                               # insertion order = file order
            if prompt_versions is not None and e.prompt_version not in prompt_versions:
                continue
            cur = self.by_path.get(e.media_path)
            if cur is None or _rank(e) >= _rank(cur):
                self.by_path[e.media_path] = e
        self._facts = {p: e.to_media_facts() for p, e in self.by_path.items()}

    def __len__(self) -> int:
        return len(self.by_path)

    def entry(self, media_path: str) -> MediaIndexEntry | None:
        return self.by_path.get(media_path)

    def facts_for(self, relative_path: str) -> Sequence[MediaFact]:
        return self._facts.get(relative_path, ())

    def all_facts(self) -> tuple[MediaFact, ...]:
        return tuple(f for p in sorted(self._facts) for f in self._facts[p])


def _rank(e: MediaIndexEntry) -> tuple[int, int]:
    """Preference: a clean described entry beats a degraded one beats a vision-pending (audio-only) one."""
    return ({"described": 2, "failed": 1, "pending": 0}[e.vision_status] - (1 if e.degraded else 0), 0)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_entries(path: Path) -> tuple[list[MediaIndexEntry], int]:
    """Valid entries in file order + count of skipped (schema-invalid) lines. Missing file → ([], 0)."""
    out, bad = [], 0
    for raw in iter_jsonl(path):
        try:
            out.append(MediaIndexEntry.model_validate(raw))
        except ValueError:
            bad += 1
    return out, bad


def load_media_index(path: Path, *, dataset_dir: Path | None = None,
                     prompt_versions: Sequence[str] | None = ACCEPTED_PROMPT_VERSIONS) -> MediaIndex:
    """Load the index; with ``dataset_dir``, entries whose file hash no longer matches are dropped (stale)."""
    entries, _ = read_entries(path)
    if dataset_dir is not None:
        cache: dict[str, str | None] = {}
        keep = []
        for e in entries:
            if e.media_path not in cache:
                try:
                    cache[e.media_path] = file_sha256(resolve_media_part(e.media_path, dataset_dir))
                except (OSError, ValueError):
                    cache[e.media_path] = None
            if cache[e.media_path] == e.sha256:
                keep.append(e)
        entries = keep
    return MediaIndex(entries, prompt_versions=prompt_versions)


# ------------------------------------------------------------------------------------------- discovery
@dataclass(frozen=True)
class AssetRef:
    media_path: str
    kind: Literal["image", "video"]
    ad_ids: tuple[str, ...]
    segment_windows_ms: tuple[tuple[int, int], ...] = ()


def discover_assets(repo: Repository) -> list[AssetRef]:
    """Every distinct media file referenced by any ad, with the segment windows of every delivery of every ad
    using it. Segment windows only steer *which* frames are described (file content is timeless); the agent
    still applies each case's ``as_of`` to the segment metrics themselves."""
    ads = repo.all_ads()
    by_path: dict[str, list[str]] = defaultdict(list)
    for ad in ads:
        for part in split_media_path(ad.media_path):
            by_path[part].append(ad.ad_id)
    video_ads = sorted({a for p, ids in by_path.items() if p.lower().endswith(".mp4") for a in ids}, key=id_key)
    far = date.max
    deliveries = repo.deliveries(ad_ids=video_ads, as_of=far) if video_ads else []
    ad_of = {d.delivery_id: d.ad_id for d in deliveries}
    windows: dict[str, set[tuple[int, int]]] = defaultdict(set)
    media_of = {a.ad_id: split_media_path(a.media_path) for a in ads}
    for s in repo.segment_rows(list(ad_of), far) if ad_of else []:
        for part in media_of.get(ad_of[s.delivery_id], ()):
            if part.lower().endswith(".mp4"):
                windows[part].add((s.segment_start_ms, s.segment_end_ms))
    out = []
    for p in sorted(by_path):
        kind: Literal["image", "video"] = "video" if p.lower().endswith(".mp4") else "image"
        out.append(AssetRef(p, kind, tuple(sorted(set(by_path[p]), key=id_key)), tuple(sorted(windows.get(p, ())))))
    return out


# ------------------------------------------------------------------------------------------- indexer
class IndexDeferred(Exception):
    """A required model is out of quota / breaker-open: stop now and resume later (nothing written)."""


def _is_deferral(exc: BaseException) -> bool:
    return isinstance(exc, AllModelsFailed) and bool(exc.failures) and all(
        "ModelUnavailable" in f or ":breaker_" in f for f in exc.failures)


def _dedupe(items: Iterable[str]) -> tuple[str, ...]:
    seen, out = set(), []
    for x in items:
        k = " ".join(x.split()).casefold()
        if k and k not in seen:
            seen.add(k)
            out.append(" ".join(x.split()))
    return tuple(out)


def _max_counts(groups: Iterable[Iterable[ItemCount]]) -> tuple[ItemCount, ...]:
    best: dict[str, ItemCount] = {}
    for g in groups:
        for c in g:
            k = c.item.casefold()
            if k not in best or c.count > best[k].count:
                best[k] = c
    return tuple(best[k] for k in sorted(best))


@dataclass
class IndexReport:
    total: int = 0
    indexed: int = 0
    skipped: int = 0
    degraded: int = 0
    deferred: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    elapsed_s: float = 0.0
    degraded_paths: list[str] = field(default_factory=list)


class MediaIndexer:
    def __init__(self, settings: Settings, client: GroqClient, *, index_path: Path | None = None,
                 dataset_dir: Path | None = None, keep_work: bool = False) -> None:
        self.s, self.c = settings, client
        self.index_path = index_path or settings.media_index_path
        self.dataset_dir = (dataset_dir or settings.dataset_dir).resolve(strict=True)
        self.describer = Describer(client)
        self.transcriber = Transcriber(client)
        self.keep_work = keep_work

    # -- state -----------------------------------------------------------------------------------------
    def current(self) -> MediaIndex:
        repair_jsonl_tail(self.index_path)
        entries, _ = read_entries(self.index_path)
        return MediaIndex(entries)

    @staticmethod
    def is_done(e: MediaIndexEntry | None, sha: str, *, audio_only: bool, retry_degraded: bool) -> bool:
        if e is None or e.sha256 != sha:
            return False
        if audio_only:
            return e.kind == "image" or e.transcript is not None or not e.probe.has_audio
        if e.vision_status == "pending":                 # audio-only entry: the vision pass is still owed
            return False
        return not (retry_degraded and e.degraded)       # described or failed: done unless retrying degraded

    def _write(self, entry: MediaIndexEntry) -> None:
        payload = entry.model_dump(mode="json")
        text = json.dumps(payload, ensure_ascii=False)
        if _CREDENTIAL.search(text) or contains_registered_secret(text):
            raise ValueError(f"{entry.media_path}: refusing to write a credential into the media index")
        append_jsonl(self.index_path, payload, scrub=False)

    # -- run ---------------------------------------------------------------------------------------------
    async def run(self, assets: Sequence[AssetRef], *, rebuild: bool = False, retry_degraded: bool = False,
                  limit: int | None = None, audio_only: bool = False, progress=None) -> IndexReport:
        t0 = time.monotonic()
        rep = IndexReport(total=len(assets))
        index = self.current()
        shas = {a.media_path: file_sha256(resolve_media_part(a.media_path, self.dataset_dir)) for a in assets}

        def done(a: AssetRef) -> bool:
            return not rebuild and self.is_done(index.entry(a.media_path), shas[a.media_path], audio_only=audio_only,
                                                retry_degraded=retry_degraded)
        todo = 0
        for i, asset in enumerate(assets):
            real = resolve_media_part(asset.media_path, self.dataset_dir)
            sha = shas[asset.media_path]
            if done(asset):
                rep.skipped += 1
                continue
            if limit is not None and todo >= limit:
                break
            todo += 1
            prior = index.entry(asset.media_path)
            prior = prior if prior is not None and prior.sha256 == sha else None
            try:
                entry = (await self.audio_entry(asset, real, sha) if audio_only
                         else await self.index_asset(asset, real, sha, prior=prior))
            except IndexDeferred as exc:
                rep.deferred = [a.media_path for a in assets[i:] if not done(a)]
                if progress:
                    progress(f"deferred at {asset.media_path}: {exc}")
                break
            except AuthError:
                raise
            except (MediaToolError, OSError, ValueError) as exc:
                rep.failed.append(f"{asset.media_path}: {redact_text(str(exc))[:200]}")
                continue
            self._write(entry)
            rep.indexed += 1
            if entry.degraded:
                rep.degraded += 1
                rep.degraded_paths.append(asset.media_path)
            if progress:
                progress(f"[{i + 1}/{len(assets)}] {asset.media_path} {'DEGRADED ' + '; '.join(entry.degraded_reasons) if entry.degraded else 'ok'}"
                         f" (vision {entry.usage.vision_calls}, asr {entry.usage.asr_calls}, "
                         f"tokens {entry.usage.prompt_tokens}+{entry.usage.completion_tokens})")
        rep.elapsed_s = round(time.monotonic() - t0, 1)
        return rep

    async def index_asset(self, asset: AssetRef, real: Path, sha: str, *,
                          prior: MediaIndexEntry | None = None) -> MediaIndexEntry:
        meta = probe(asset.media_path, self.dataset_dir)
        wd = work_dir(self.s.runs_dir, sha)
        try:
            if asset.kind == "image":
                return await self._image(asset, sha, meta, real)
            return await self._video(asset, sha, meta, real, wd, prior=prior)
        finally:
            if not self.keep_work:
                clean_work_dir(wd)

    async def audio_entry(self, asset: AssetRef, real: Path, sha: str) -> MediaIndexEntry:
        """Whisper only (no vision call): a ``vision_status = pending`` entry a later vision pass merges into."""
        if asset.kind != "video":
            raise ValueError(f"{asset.media_path}: audio-only indexing applies to videos")
        meta = probe(asset.media_path, self.dataset_dir)
        wd = work_dir(self.s.runs_dir, sha)
        reasons: list[str] = []
        usage: dict[str, Any] = defaultdict(int)
        try:
            transcript = await self._asr(asset, meta, real, wd, reasons)
        finally:
            if not self.keep_work:
                clean_work_dir(wd)
        t_out = self._transcript_out(transcript, usage, meta)
        speech = next((x.text for x in (t_out.segments if t_out else ()) if x.text and not x.likely_no_speech), None)
        summary = AssetSummary(detected_language=transcript.language if transcript else None,
                               opening_hook=f'voice: "{speech[:120]}"' if speech else None)
        return MediaIndexEntry(**self._base(asset, sha, meta), summary=summary, transcript=t_out,
                               models={"asr": transcript.model} if transcript else {}, vision_status="pending",
                               degraded=bool(reasons), degraded_reasons=tuple(reasons), usage=_usage(usage))

    async def _asr(self, asset: AssetRef, meta: ProbeResult, real: Path, wd: Path,
                   reasons: list[str]) -> Transcript | None:
        if not meta.has_audio:
            return None
        mp3 = extract_audio(real, wd / "audio.mp3")
        try:
            return await self.transcriber.transcribe(mp3.read_bytes(), filename="audio.mp3",
                                                     audio_seconds=(meta.duration_ms or 0) / 1000,
                                                     media_path=asset.media_path)
        except AuthError:
            raise
        except AllModelsFailed as exc:
            if _is_deferral(exc):
                raise IndexDeferred(str(exc)) from None
            reasons.append(f"asr: {redact_text(str(exc))[:160]}")
        except GroqError as exc:
            reasons.append(f"asr: {type(exc).__name__}")
        return None

    @staticmethod
    def _transcript_out(transcript: Transcript | None, usage: dict[str, Any], meta: ProbeResult) -> TranscriptOut | None:
        if transcript is None:
            return None
        usage["asr_calls"] += 1
        usage["audio_seconds"] += transcript.duration_s or (meta.duration_ms or 0) / 1000
        return TranscriptOut(model=transcript.model, language=transcript.language, duration_s=transcript.duration_s,
                             text=transcript.text, segments=tuple(
                                 TranscriptSegmentOut(start_ms=s.start_ms, end_ms=s.end_ms, start_mmss=mmss(s.start_ms),
                                                      end_mmss=mmss(s.end_ms), text=s.text,
                                                      no_speech_prob=s.no_speech_prob,
                                                      likely_no_speech=s.likely_no_speech)
                                 for s in transcript.segments))

    def _base(self, asset: AssetRef, sha: str, meta: ProbeResult) -> dict[str, Any]:
        pm = ProbeMeta(**{k: v for k, v in meta.as_dict().items() if k in ProbeMeta.model_fields})
        return dict(media_path=asset.media_path, sha256=sha, prompt_version=PROMPT_VERSION, kind=asset.kind,
                    ad_ids=asset.ad_ids, segment_windows_ms=asset.segment_windows_ms, probe=pm,
                    indexed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))

    async def _vision(self, coro, reasons: list[str], usage: dict[str, Any]):
        try:
            parsed, res = await coro
        except AuthError:
            raise
        except AllModelsFailed as exc:
            if _is_deferral(exc):
                raise IndexDeferred(str(exc)) from None
            reasons.append(f"vision: {redact_text(str(exc))[:160]}")
            return None
        except (GroqError, ValueError) as exc:
            reasons.append(f"vision: {type(exc).__name__}")
            return None
        usage["vision_calls"] += 1
        usage["prompt_tokens"] += res.usage.prompt_tokens
        usage["cached_tokens"] += res.usage.cached_tokens
        usage["completion_tokens"] += res.usage.completion_tokens
        usage["vision_model"] = res.model
        return parsed

    async def _image(self, asset: AssetRef, sha: str, meta: ProbeResult, real: Path) -> MediaIndexEntry:
        reasons: list[str] = []
        usage: dict[str, Any] = defaultdict(int)
        img = reencode_jpeg(real)
        d = await self._vision(self.describer.describe_image(img, media_path=asset.media_path), reasons, usage)
        summary = AssetSummary() if d is None else AssetSummary(
            on_screen_text=_dedupe(d.on_screen_text), visual_elements=_dedupe(d.visual_elements),
            item_counts=_max_counts([d.item_counts]), cta_shown=d.cta_shown, detected_language=d.detected_language,
            opening_hook=d.opening_hook)
        return MediaIndexEntry(**self._base(asset, sha, meta), summary=summary,
                               models={"vision": usage["vision_model"]} if usage.get("vision_model") else {},
                               vision_status="failed" if d is None else "described",
                               degraded=bool(reasons), degraded_reasons=tuple(reasons), usage=_usage(usage))

    async def _video(self, asset: AssetRef, sha: str, meta: ProbeResult, real: Path, wd: Path, *,
                     prior: MediaIndexEntry | None = None) -> MediaIndexEntry:
        reasons: list[str] = []
        usage: dict[str, Any] = defaultdict(int)
        if not meta.duration_ms:
            raise MediaToolError(f"{asset.media_path}: no duration")
        plan = plan_keyframes(meta.duration_ms, asset.segment_windows_ms, max_frames=SHEET_FRAMES)
        encoded: list[tuple[int, EncodedImage]] = []
        for k in plan:
            png = extract_frame(real, k.timestamp_ms, wd / f"frame_{k.timestamp_ms:07d}.png")
            encoded.append((k.timestamp_ms, reencode_jpeg(png)))
        reuse = prior.transcript if prior is not None and prior.transcript is not None else None

        async def asr() -> Transcript | None:
            return None if reuse is not None else await self._asr(asset, meta, real, wd, reasons)

        async def vision() -> list[FrameBatchDescription | None]:
            out = []
            for j in range(0, len(encoded), SHEET_FRAMES):
                batch = encoded[j:j + SHEET_FRAMES]
                sheet = contact_sheet([img for _, img in batch])
                out.append(await self._vision(self.describer.describe_sheet(sheet, [t for t, _ in batch],
                                                                            media_path=asset.media_path),
                                              reasons, usage))
            return out

        transcript, batches = await asyncio.gather(asr(), vision())
        frames: list[FrameEntry] = []
        langs: list[str] = []
        for j, b in enumerate(batches):
            chunk = plan[j * SHEET_FRAMES:(j + 1) * SHEET_FRAMES]
            got = {f.frame_index: f for f in b.frames} if b is not None else {}
            if b is not None and b.detected_language:
                langs.append(b.detected_language)
            for i, k in enumerate(chunk):
                f = got.get(i)
                frames.append(FrameEntry(timestamp_ms=k.timestamp_ms, timestamp_sec=round(k.timestamp_ms / 1000, 3),
                                         timestamp_mmss=k.timestamp_mmss, reasons=tuple(k.reasons),
                                         on_screen_text=_dedupe(f.on_screen_text) if f else (),
                                         visual_summary=f.visual_summary if f else "",
                                         item_counts=tuple(f.item_counts) if f else (),
                                         cta_shown=f.cta_shown if f else None, described=f is not None))
        missing = [f.timestamp_mmss for f in frames if not f.described]
        if missing and not any(r.startswith("vision") for r in reasons):
            reasons.append(f"vision: no description for frames {', '.join(missing)}")
        t_out = reuse if reuse is not None else self._transcript_out(transcript, usage, meta)
        ctas = [f.cta_shown for f in frames if f.cta_shown]
        first = next((f for f in frames if f.described), None)
        speech = next((x.text for x in (t_out.segments if t_out else ()) if x.text and not x.likely_no_speech), None)
        hook = None
        if first is not None:
            hook = f"{first.timestamp_mmss}: " + (" / ".join(first.on_screen_text[:3]) or first.visual_summary)
            if speech:
                hook += f' (voice: "{speech[:120]}")'
        lang = max(set(langs), key=langs.count) if langs else (t_out.language if t_out else None)
        summary = AssetSummary(on_screen_text=_dedupe(t for f in frames for t in f.on_screen_text),
                               visual_elements=_dedupe(f.visual_summary for f in frames if f.visual_summary),
                               item_counts=_max_counts(f.item_counts for f in frames),
                               cta_shown=ctas[-1] if ctas else None, detected_language=lang, opening_hook=hook)
        models = {}
        if usage.get("vision_model"):
            models["vision"] = usage["vision_model"]
        if t_out is not None:
            models["asr"] = t_out.model
        status: VisionStatus = "described" if any(f.described for f in frames) else "failed"
        return MediaIndexEntry(**self._base(asset, sha, meta), summary=summary, frames=tuple(frames), transcript=t_out,
                               models=models, vision_status=status, degraded=bool(reasons),
                               degraded_reasons=tuple(reasons), usage=_usage(usage))


def _usage(u: dict[str, Any]) -> IndexUsage:
    return IndexUsage(vision_calls=u.get("vision_calls", 0), asr_calls=u.get("asr_calls", 0),
                      prompt_tokens=u.get("prompt_tokens", 0), cached_tokens=u.get("cached_tokens", 0),
                      completion_tokens=u.get("completion_tokens", 0), audio_seconds=round(u.get("audio_seconds", 0.0), 3))


# ------------------------------------------------------------------------------------------- CLI
def usage_path(settings: Settings) -> Path:
    return settings.runs_dir / "media_index_usage.jsonl"


async def run_index(settings: Settings, routing: Routing, *, rebuild: bool = False, retry_degraded: bool = False,
                    limit: int | None = None, only: Sequence[str] = (), tpd_from_server: bool = False,
                    audio_only: bool = False, progress=print) -> IndexReport:
    if tpd_from_server:
        # TPD is not sent in rate-limit headers and the seed is unverified: let the server's 429 decide.
        models = {k: (v.model_copy(update={"limits": v.limits.model_copy(update={"tpd": None})})
                      if v.endpoint == "chat" else v) for k, v in routing.models.items()}
        routing = routing.model_copy(update={"models": models})
    run_id = "media-index-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    with Repository(settings.dataset_dir) as repo:
        assets = discover_assets(repo)
    if only:
        assets = [a for a in assets if a.media_path in set(only)]
    if audio_only:
        assets = [a for a in assets if a.kind == "video"]
    async with GroqClient(settings, routing, run_id=run_id, usage_path=usage_path(settings)) as client:
        indexer = MediaIndexer(settings, client)
        return await indexer.run(assets, rebuild=rebuild, retry_degraded=retry_degraded, limit=limit,
                                 audio_only=audio_only, progress=progress)


def cli(args: argparse.Namespace) -> int:
    from agent.redaction import install_logging
    from agent.routing import load_routing
    from config.settings import get_settings
    settings = get_settings()
    install_logging("WARNING")
    routing = load_routing(settings.models_config)
    rep = asyncio.run(run_index(settings, routing, rebuild=args.rebuild, retry_degraded=args.retry_degraded,
                                limit=args.limit, only=tuple(args.only or ()), tpd_from_server=args.tpd_from_server,
                                audio_only=getattr(args, "audio_only", False)))
    print(json.dumps(rep.__dict__, indent=2))
    return 0 if not rep.failed and not rep.deferred else 1

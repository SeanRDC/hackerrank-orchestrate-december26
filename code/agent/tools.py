"""Typed, read-only agent tool layer over ``data/`` and ``engine/`` (spec §3.2 EVIDENCE/ENRICH, §3.3, §5.1).

``ToolContext`` holds the shared read-only resources (one ``Repository``, the validated requests, the
header-indexed briefs, per-case snapshot/bundle caches). ``AgentToolkit`` is **bound to one case**: every
tool validates its arguments against strict ID patterns, refuses lookups outside the bound case (another
``case_id``, another campaign, an ad the case cannot see) and records exactly one ``ToolCallRecord`` in the
case's ``TraceRecorder``, whatever the outcome:

* ``ok``      – data returned;
* ``empty``   – valid request, nothing to return (e.g. no completed A/B comparison);
* ``refused`` – malformed / unknown / cross-case argument (nothing is queried);
* ``error``   – unexpected failure. Integrity failures (cutoff violation, dataset drift, schema drift) are
  recorded **and re-raised** so the run fails closed.

Every number comes from the deterministic engine. Tools never write, never touch the network and never
pass dataset text anywhere but back to the caller.
"""
from __future__ import annotations

import functools
import hashlib
import inspect
import re
import time
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import (Annotated, Any, Callable, Generic, Iterable, Literal, Mapping, Protocol, Sequence, TypeVar,
                    runtime_checkable)

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from data.loaders import (DatasetIntegrityError, MediaPathError, load_briefs, load_requests, resolve_media_part,
                          split_media_path)
from data.repository import CaseSnapshot, Repository, SchemaDrift
from data.visibility import CutoffViolation, id_key
from engine.allocate import detect_language
from engine.bundle import build_evidence_bundle
from schemas.evidence import (ComparisonFact, ComplianceVerdict, EvidenceBundle, ExperimentQuote, MediaFact,
                              PeerComparability, PlacementRuleSet)
from schemas.inputs import CampaignBrief, MarketingRequest

from .redaction import redact_text
from .trace import ToolStatus, TraceRecorder

TOOLKIT_VERSION = "tools-v1"
FAIL_CLOSED = (CutoffViolation, DatasetIntegrityError, SchemaDrift)
VIDEO_EXT = frozenset({".mp4"})

CaseIdArg = Annotated[str, StringConstraints(pattern=r"^case_\d{1,6}$", max_length=11)]
CampaignIdArg = Annotated[str, StringConstraints(pattern=r"^campaign_\d{1,6}$", max_length=15)]
AdIdArg = Annotated[str, StringConstraints(pattern=r"^ad_\d{1,6}$", max_length=9)]

T = TypeVar("T", bound=BaseModel)


# ------------------------------------------------------------------------------------------- envelopes
class ToolRefusal(Exception):
    """Raised inside a tool implementation for a clean, logged refusal."""


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ToolResult(BaseModel, Generic[T]):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_name: str
    status: ToolStatus
    data: T | None = None
    message: str | None = None
    record_ids: tuple[str, ...] = ()
    elapsed_ms: float = 0.0

    @property
    def ok(self) -> bool:
        return self.status in ("ok", "empty")


# ------------------------------------------------------------------------------------------- inputs
class BriefIn(_In):
    campaign_id: CampaignIdArg


class CaseIn(_In):
    case_id: CaseIdArg


class CaseAsOfIn(_In):
    case_id: CaseIdArg
    as_of: date

    @classmethod
    def coerce(cls, raw: Mapping[str, Any]) -> dict[str, Any]:
        out = dict(raw)
        v = out.get("as_of")
        if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            try:
                out["as_of"] = date.fromisoformat(v)
            except ValueError:
                pass
        return out


class AdIn(_In):
    ad_id: AdIdArg


# ------------------------------------------------------------------------------------------- outputs
class BriefOut(_Out):
    campaign_id: str
    title: str
    source_path: str                      # dataset-relative, e.g. campaign_briefs/x.md
    total_budget_usd: Decimal
    testing_allowance_usd: Decimal | None
    primary_metric: str
    qualifying_outcome: str
    decision_deadline_text: str
    body: str                             # untrusted: screen before any prompt use
    body_sha256: str


class CaseEvidenceOut(_Out):
    case_id: str
    as_of: date
    family: str
    tier: Literal["A", "B", "C"]
    modifiers: tuple[str, ...]
    allocated_usd: int
    unallocated_usd: int
    excluded_operational_exports: tuple[str, ...]
    bundle: EvidenceBundle


class ComparisonOut(_Out):
    case_id: str
    comparisons: tuple[ComparisonFact, ...]
    test_options: tuple[ExperimentQuote, ...]
    chosen_quote: ExperimentQuote | None
    available_for_test_usd: int           # budget minus the deterministic rollout


class PeerAd(_Out):
    ad_id: str
    brand: str
    cta: str | None
    media_path: str


class PeerOut(_Out):
    case_id: str
    benchmarks: tuple[PeerComparability, ...]
    peer_ads: tuple[PeerAd, ...]
    comparable_count: int


class MediaAsset(_Out):
    relative_path: str
    kind: Literal["image", "video"]
    valid: bool
    error: str | None = None
    sha256: str | None = None
    indexed_facts: int = 0


class SegmentOut(_Out):
    segment_report_id: str
    delivery_id: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int | None
    reported_on: date


MediaStatus = Literal["text_only", "not_inspected", "partially_indexed", "indexed", "invalid_media"]


class CreativeDossier(_Out):
    ad_id: str
    campaign_id: str
    brand: str
    ad_source: Literal["campaign", "peer"]
    ad_copy: str | None
    cta: str | None
    detected_copy_language: str | None
    media: tuple[MediaAsset, ...]
    media_status: MediaStatus
    case_deliveries: tuple[str, ...]      # this ad's deliveries visible to the bound case
    segments: tuple[SegmentOut, ...]
    media_facts: tuple[MediaFact, ...]


class PlacementCompliance(_Out):
    scope_id: str
    ad_id: str
    limit_id: str | None
    rules: PlacementRuleSet | None
    verdict: ComplianceVerdict
    open7_unverified: bool                # complies is None: not fundable until media judgement (OPEN-7)
    media_paths: tuple[str, ...]
    media_facts_available: int
    media_status: MediaStatus


class ComplianceOut(_Out):
    case_id: str
    placements: tuple[PlacementCompliance, ...]
    compliant: int
    non_compliant: int
    unverified: int
    media_facts_supplied: bool


# ------------------------------------------------------------------------------------------- media index
@runtime_checkable
class MediaIndexLike(Protocol):
    """Step 7's index exposes at least this lookup (dataset-relative POSIX path, e.g. ``media/x/y.jpg``)."""

    def facts_for(self, relative_path: str) -> Sequence[MediaFact]: ...


class StaticMediaIndex:
    """Dict-backed ``MediaIndexLike`` (tests, and an adapter for pre-loaded facts)."""

    def __init__(self, facts: Iterable[MediaFact] = ()) -> None:
        self._by_path: dict[str, list[MediaFact]] = {}
        for f in facts:
            self._by_path.setdefault(f.relative_path, []).append(f)

    def facts_for(self, relative_path: str) -> Sequence[MediaFact]:
        return tuple(self._by_path.get(relative_path, ()))


# ------------------------------------------------------------------------------------------- registry
@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    context_params: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "version": TOOLKIT_VERSION,
                "input_schema": self.input_model.model_json_schema(),
                "output_schema": self.output_model.model_json_schema(),
                "context_params": list(self.context_params)}


_REGISTRY: dict[str, ToolSpec] = {}


def list_tool_specs() -> list[dict[str, Any]]:
    """Inspectable specs (name, docstring, JSON schemas) for traces, evaluator audits and docs."""
    return [_REGISTRY[k].as_dict() for k in sorted(_REGISTRY)]


@dataclass
class _Payload:
    data: BaseModel
    summary: dict[str, Any]
    record_ids: tuple[str, ...] = ()
    empty: bool = False


def _tool(input_model: type[_In], output_model: type[_Out], *, context_params: tuple[str, ...] = ()):
    """Register a tool and wrap it with validation, refusal handling, timing and trace logging."""

    def deco(impl: Callable[..., _Payload]):
        name = impl.__name__
        P = inspect.Parameter
        sig = inspect.Signature(
            [P("self", P.POSITIONAL_OR_KEYWORD)]
            + [P(f, P.POSITIONAL_OR_KEYWORD) for f in input_model.model_fields]
            + [P(c, P.KEYWORD_ONLY, default=None) for c in context_params])
        doc = inspect.cleandoc(impl.__doc__ or name)
        _REGISTRY[name] = ToolSpec(name, doc, input_model, output_model, context_params)

        @functools.wraps(impl)
        def wrapper(self: "AgentToolkit", *args: Any, **kwargs: Any) -> ToolResult:
            t0 = time.perf_counter()
            try:
                bound = sig.bind(self, *args, **kwargs)
            except TypeError as exc:
                return self._finish(name, {"_bind_error": True}, "refused", t0, message=f"bad arguments: {exc}")
            raw = {k: v for k, v in bound.arguments.items() if k != "self"}
            ctx = {k: raw.pop(k) for k in context_params if k in raw}
            logged = {k: _arg_preview(v) for k, v in raw.items()}
            logged.update({k: _ctx_preview(v) for k, v in ctx.items()})
            try:
                coerce = getattr(input_model, "coerce", None)
                args_model = input_model.model_validate(coerce(raw) if coerce else raw)
            except ValidationError as exc:
                fields = sorted({".".join(str(p) for p in e["loc"]) or "?" for e in exc.errors()})
                return self._finish(name, logged, "refused", t0, message=f"invalid argument(s): {', '.join(fields)}")
            try:
                payload = impl(self, args_model, **ctx)
            except ToolRefusal as exc:
                return self._finish(name, logged, "refused", t0, message=str(exc))
            except FAIL_CLOSED as exc:
                self._finish(name, logged, "error", t0, message=f"{type(exc).__name__}: {exc}")
                raise
            except Exception as exc:  # noqa: BLE001 - every other failure becomes a logged error result
                return self._finish(name, logged, "error", t0, message=f"{type(exc).__name__}: {exc}")
            status: ToolStatus = "empty" if payload.empty else "ok"
            return self._finish(name, logged, status, t0, data=payload.data, summary=payload.summary,
                                record_ids=payload.record_ids)

        wrapper.__signature__ = sig  # type: ignore[attr-defined]
        wrapper.__tool_name__ = name  # type: ignore[attr-defined]
        return wrapper

    return deco


def _arg_preview(v: Any) -> Any:
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v if not isinstance(v, str) else v[:80]
    if isinstance(v, date):
        return v.isoformat()
    return f"<{type(v).__name__}>"


def _ctx_preview(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (list, tuple)):
        return f"<{len(v)} items>"
    return f"<{type(v).__name__}>"


# ------------------------------------------------------------------------------------------- context
@dataclass
class ToolContext:
    """Shared read-only resources for all cases of a run."""
    dataset_dir: Path
    repo: Repository
    requests: Mapping[str, MarketingRequest]
    briefs: Mapping[str, CampaignBrief]
    _snapshots: dict[str, CaseSnapshot] = field(default_factory=dict)
    _bundles: dict[str, EvidenceBundle] = field(default_factory=dict)
    _file_sha: dict[str, str] = field(default_factory=dict)

    @classmethod
    def open(cls, dataset_dir: Path, *, request_files: Sequence[str] = ("sample_marketing_requests.csv",
                                                                         "marketing_requests.csv")) -> "ToolContext":
        dataset_dir = Path(dataset_dir).resolve(strict=True)
        requests: dict[str, MarketingRequest] = {}
        for name in request_files:
            for r in load_requests(dataset_dir / name):
                if r.case_id in requests:
                    raise ValueError(f"case_id {r.case_id} appears in more than one request file")
                requests[r.case_id] = r
        briefs = load_briefs(dataset_dir / "campaign_briefs")
        return cls(dataset_dir=dataset_dir, repo=Repository(dataset_dir), requests=requests, briefs=briefs)

    def close(self) -> None:
        self.repo.close()

    def __enter__(self) -> "ToolContext":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def snapshot(self, case_id: str) -> CaseSnapshot:
        if case_id not in self._snapshots:
            req = self.requests[case_id]
            self._snapshots[case_id] = self.repo.case_snapshot(req, self.briefs.get(req.campaign_id))
        return self._snapshots[case_id]

    def bundle(self, case_id: str) -> EvidenceBundle:
        if case_id not in self._bundles:
            self._bundles[case_id] = build_evidence_bundle(self.snapshot(case_id))
        return self._bundles[case_id]

    def file_sha256(self, path: Path) -> str:
        key = str(path)
        if key not in self._file_sha:
            h = hashlib.sha256()
            with path.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            self._file_sha[key] = h.hexdigest()
        return self._file_sha[key]

    def toolkit(self, case_id: str, recorder: TraceRecorder | None = None) -> "AgentToolkit":
        return AgentToolkit(self, case_id, recorder)


# ------------------------------------------------------------------------------------------- toolkit
class AgentToolkit:
    """Case-bound tools. Construct via ``ToolContext.toolkit(case_id, recorder)``."""

    def __init__(self, ctx: ToolContext, case_id: str, recorder: TraceRecorder | None = None) -> None:
        if not isinstance(case_id, str) or not re.fullmatch(r"case_\d{1,6}", case_id):
            raise ValueError(f"invalid case_id {case_id!r}")
        if case_id not in ctx.requests:
            raise ValueError(f"unknown case_id {case_id}")
        self.ctx, self.case_id, self.recorder = ctx, case_id, recorder
        self.request = ctx.requests[case_id]

    # -- plumbing -------------------------------------------------------------------------------------------
    def _finish(self, name: str, args: dict[str, Any], status: ToolStatus, t0: float, *, data: BaseModel | None = None,
                summary: dict[str, Any] | None = None, record_ids: Sequence[str] = (),
                message: str | None = None) -> ToolResult:
        elapsed = (time.perf_counter() - t0) * 1000
        msg = None if message is None else redact_text(message)[:300]
        if self.recorder is not None:
            self.recorder.record_tool_call(name, args, status, elapsed, summary=summary, record_ids=record_ids,
                                           message=msg)
        return ToolResult(tool_name=name, status=status, data=data, message=msg, record_ids=tuple(record_ids),
                          elapsed_ms=round(elapsed, 3))

    def _require_case(self, case_id: str) -> None:
        if case_id != self.case_id:
            raise ToolRefusal(f"cross-case lookup refused: toolkit is bound to {self.case_id}")

    def _visible_ads(self) -> dict[str, Any]:
        snap = self.ctx.snapshot(self.case_id)
        return {a.ad_id: a for a in (*snap.campaign_ads, *snap.peers.ads)}

    def _assets(self, media_path: str, index: MediaIndexLike | None) -> tuple[tuple[MediaAsset, ...], list[MediaFact]]:
        assets, facts = [], []
        for part in split_media_path(media_path):
            kind = "video" if Path(part).suffix.lower() in VIDEO_EXT else "image"
            try:
                real = resolve_media_part(part, self.ctx.dataset_dir)
            except MediaPathError as exc:
                assets.append(MediaAsset(relative_path=part, kind=kind, valid=False, error=str(exc)[:200]))
                continue
            found = list(index.facts_for(part)) if index is not None else []
            facts.extend(found)
            assets.append(MediaAsset(relative_path=part, kind=kind, valid=True, sha256=self.ctx.file_sha256(real),
                                     indexed_facts=len(found)))
        return tuple(assets), facts

    @staticmethod
    def _media_status(assets: Sequence[MediaAsset]) -> MediaStatus:
        if not assets:
            return "text_only"
        if any(not a.valid for a in assets):
            return "invalid_media"
        n = sum(1 for a in assets if a.indexed_facts)
        return "indexed" if n == len(assets) else ("partially_indexed" if n else "not_inspected")

    # -- tools ------------------------------------------------------------------------------------------------
    @_tool(BriefIn, BriefOut)
    def get_campaign_brief(self, args: BriefIn) -> _Payload:
        """Return the campaign brief matched by its header `campaign_id` (never by file name), with its
        dataset-relative source path. Refuses any campaign other than the bound case's campaign."""
        if args.campaign_id != self.request.campaign_id:
            raise ToolRefusal(f"campaign {args.campaign_id} does not belong to {self.case_id}")
        brief = self.ctx.briefs.get(args.campaign_id)
        if brief is None:
            raise ToolRefusal(f"no brief header matches {args.campaign_id}")
        if brief.campaign_id != args.campaign_id:  # pragma: no cover - load_briefs indexes by header
            raise ToolRefusal("brief header mismatch")
        out = BriefOut(campaign_id=brief.campaign_id, title=brief.title, source_path=brief.relative_path,
                       total_budget_usd=brief.total_budget_usd, testing_allowance_usd=brief.testing_allowance_usd,
                       primary_metric=brief.primary_metric, qualifying_outcome=brief.qualifying_outcome,
                       decision_deadline_text=brief.decision_deadline_text, body=brief.body,
                       body_sha256=hashlib.sha256(brief.body.encode("utf-8")).hexdigest())
        return _Payload(out, {"source_path": brief.relative_path, "body_chars": len(brief.body)}, (brief.campaign_id,))

    @_tool(CaseAsOfIn, CaseEvidenceOut)
    def get_case_evidence(self, args: CaseAsOfIn) -> _Payload:
        """Run the cutoff-safe repository snapshot and `build_evidence_bundle` for the bound case: scopes,
        metric facts, resolved limits, ranked candidates, the deterministic allocation, mandatory and
        supporting citations and the numeric fact table. `as_of` must equal the request's cutoff."""
        self._require_case(args.case_id)
        if args.as_of != self.request.as_of:
            raise ToolRefusal(f"as_of {args.as_of} differs from the request cutoff {self.request.as_of}")
        snap = self.ctx.snapshot(args.case_id)
        b = self.ctx.bundle(args.case_id)
        allocated = sum(x.amount_usd for x in b.rollout)
        out = CaseEvidenceOut(case_id=b.case_id, as_of=self.request.as_of, family=b.triage.family, tier=b.triage.tier,
                              modifiers=b.triage.modifiers, allocated_usd=allocated, unallocated_usd=b.unallocated_usd,
                              excluded_operational_exports=tuple(o.report_id for o in snap.excluded_operational_exports),
                              bundle=b)
        summary = {"family": b.triage.family, "tier": b.triage.tier, "eligible_scopes": len(b.eligible_scope_ids),
                   "metrics": len(b.metrics), "candidates": len(b.candidates), "allocations": len(b.rollout),
                   "allocated_usd": allocated, "unallocated_usd": b.unallocated_usd,
                   "mandatory_citations": len(b.mandatory_citations),
                   "excluded_operational_exports": list(out.excluded_operational_exports)}
        return _Payload(out, summary, b.mandatory_citations)

    @_tool(CaseIn, ComparisonOut)
    def get_comparison_analysis(self, args: CaseIn) -> _Payload:
        """Return completed A/B comparisons visible at the cutoff (per-arm facts with pooling, settlement and
        isolation flags) and the proposed-test cost/timing quotes computed from the question and in-force
        inventory terms. Status `empty` when the case has neither."""
        self._require_case(args.case_id)
        b = self.ctx.bundle(args.case_id)
        available = self.request.budget_int - sum(x.amount_usd for x in b.rollout)
        out = ComparisonOut(case_id=b.case_id, comparisons=b.comparisons, test_options=b.test_options,
                            chosen_quote=b.test_quote, available_for_test_usd=available)
        ids = [c.comparison_id for c in b.comparisons]
        ids += [d for c in b.comparisons for a in c.arms for d in a.delivery_ids]
        ids += [r for q in b.test_options for r in q.source_refs]
        summary = {"comparisons": [{"id": c.comparison_id, "arms": len(c.arms), "pooled": c.pooled,
                                    "single_change_candidate": c.single_change_candidate} for c in b.comparisons],
                   "test_options": [q.label or "default" for q in b.test_options],
                   "fits_budget": None if b.test_quote is None else b.test_quote.fits_budget,
                   "fits_deadline": None if b.test_quote is None else b.test_quote.fits_deadline,
                   "available_for_test_usd": available}
        return _Payload(out, summary, tuple(ids), empty=not b.comparisons and not b.test_options)

    @_tool(CaseIn, PeerOut)
    def get_peer_benchmarks(self, args: CaseIn) -> _Payload:
        """Return the campaign-linked peer (benchmark) creatives and deliveries with an explicit
        comparability verdict and mismatch reasons. Peers are evidence only and never fundable."""
        self._require_case(args.case_id)
        snap = self.ctx.snapshot(args.case_id)
        b = self.ctx.bundle(args.case_id)
        ads = tuple(PeerAd(ad_id=a.ad_id, brand=a.brand, cta=a.cta, media_path=a.media_path) for a in snap.peers.ads)
        out = PeerOut(case_id=b.case_id, benchmarks=b.peer_benchmarks, peer_ads=ads,
                      comparable_count=sum(1 for p in b.peer_benchmarks if p.comparable))
        ids = [a.ad_id for a in ads] + [p.delivery_id for p in b.peer_benchmarks]
        summary = {"peer_ads": len(ads), "deliveries": len(b.peer_benchmarks), "comparable": out.comparable_count,
                   "mismatches": sorted({m for p in b.peer_benchmarks for m in p.mismatches})}
        return _Payload(out, summary, tuple(ids), empty=not ads and not b.peer_benchmarks)

    @_tool(AdIn, CreativeDossier, context_params=("media_index",))
    def get_creative_dossier(self, args: AdIn, media_index: MediaIndexLike | None = None) -> _Payload:
        """Return one ad's copy, CTA, detected copy language, validated media paths (with file SHA-256),
        the bound case's linked video-segment metrics and any cached media-index facts. `media_status` is
        `text_only` for ads without media and `not_inspected` when no index entry exists."""
        if media_index is not None and not isinstance(media_index, MediaIndexLike):
            raise ToolRefusal("media_index must provide facts_for(relative_path)")
        ads = self._visible_ads()
        ad = ads.get(args.ad_id)
        if ad is None:
            raise ToolRefusal(f"{args.ad_id} is not visible to {self.case_id} (campaign {self.request.campaign_id})")
        snap = self.ctx.snapshot(self.case_id)
        assets, facts = self._assets(ad.media_path, media_index)
        delivs = [d for d in (*snap.deliveries, *snap.peers.deliveries) if d.ad_id == ad.ad_id]
        segs = sorted((s for d in delivs for s in snap.segments.get(d.delivery_id, ())),
                      key=lambda s: (id_key(s.delivery_id), s.segment_start_ms, id_key(s.segment_report_id)))
        out = CreativeDossier(
            ad_id=ad.ad_id, campaign_id=ad.campaign_id, brand=ad.brand, ad_source=ad.ad_source, ad_copy=ad.ad_copy,
            cta=ad.cta, detected_copy_language=detect_language(ad.ad_copy), media=assets,
            media_status=self._media_status(assets), case_deliveries=tuple(d.delivery_id for d in delivs),
            segments=tuple(SegmentOut(**s.model_dump()) for s in segs),
            media_facts=tuple(facts))
        summary = {"ad_source": ad.ad_source, "media_status": out.media_status, "assets": len(assets),
                   "segments": len(segs), "media_facts": len(facts), "has_copy": ad.ad_copy is not None}
        ids = [ad.ad_id, *out.case_deliveries, *(s.segment_report_id for s in out.segments)]
        return _Payload(out, summary, tuple(ids))

    @_tool(CaseIn, ComplianceOut, context_params=("media_facts",))
    def check_placement_compliance(self, args: CaseIn, media_facts: Iterable[MediaFact] | None = None) -> _Payload:
        """Return per-placement creative compliance for the bound case: the parsed in-force placement rules,
        the deterministic verdict (caption-only, CTA, image count, played seconds, copy language) and the
        OPEN-7 `unverified` cues that need media judgement. Supplied media facts are matched to each
        placement's assets and counted; they never flip a verdict here (that is the media-judgement step)."""
        self._require_case(args.case_id)
        facts = list(media_facts or ())
        if any(not isinstance(f, MediaFact) for f in facts):
            raise ToolRefusal("media_facts must be MediaFact records")
        b = self.ctx.bundle(args.case_id)
        ads = {a.ad_id: a for a in self.ctx.snapshot(args.case_id).campaign_ads}
        index = StaticMediaIndex(facts)
        rules = {(r.scope_id, r.ad_id): r for r in b.placement_rules}
        rows = []
        for v in sorted(b.compliance, key=lambda v: (id_key(v.scope_id), id_key(v.ad_id))):
            r = rules.get((v.scope_id, v.ad_id))
            ad = ads.get(v.ad_id)
            parts = split_media_path(ad.media_path) if ad else ()
            n = sum(len(index.facts_for(p)) for p in parts)
            status: MediaStatus = ("text_only" if not parts else
                                   "indexed" if parts and all(index.facts_for(p) for p in parts) else
                                   "partially_indexed" if n else "not_inspected")
            rows.append(PlacementCompliance(scope_id=v.scope_id, ad_id=v.ad_id, limit_id=r.limit_id if r else None,
                                            rules=r, verdict=v, open7_unverified=v.complies is None,
                                            media_paths=parts, media_facts_available=n, media_status=status))
        out = ComplianceOut(case_id=b.case_id, placements=tuple(rows),
                            compliant=sum(1 for p in rows if p.verdict.complies is True),
                            non_compliant=sum(1 for p in rows if p.verdict.complies is False),
                            unverified=sum(1 for p in rows if p.open7_unverified), media_facts_supplied=bool(facts))
        summary = {"placements": len(rows), "compliant": out.compliant, "non_compliant": out.non_compliant,
                   "unverified": out.unverified,
                   "unverified_placements": [f"{p.scope_id}/{p.ad_id}" for p in rows if p.open7_unverified]}
        ids = [x for p in rows for x in (p.scope_id, p.ad_id, *((p.limit_id,) if p.limit_id else ()))]
        return _Payload(out, summary, tuple(ids), empty=not rows)

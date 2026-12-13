"""Deterministic evidence bundle (spec §3.2 EVIDENCE/ENRICH, §3.3).

Everything here is computed by Python. The LLM receives a serialized bundle inside `<untrusted_data>` and
may only reference IDs from `allowed_ids`. Numbers in free text must anchor to `facts` (§3.4).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from .base import (AdId, CaseId, ComparisonId, DeliveryId, LimitId, MetricStatus, NonEmptyStr, NonNegInt,
                   Objective, Operator, OutcomeReportId, PosInt, ScopeId, SecondaryReportId, SegmentId, SourceId,
                   StrictModel)
from .inputs import MarketingRequest

Tier = Literal["A", "B", "C"]


class ExtractedParam(StrictModel):
    """A constraint read from question / limit-reason text; must anchor to a verbatim span (§2.3)."""
    name: NonEmptyStr                 # e.g. shared_cap_usd, per_arm_media_usd, min_outcomes, result_date
    value: NonEmptyStr                # canonical string form (Decimal / ISO date / int)
    unit: Literal["USD", "count", "date", "days", "percent", "seconds", "text"]
    source: Literal["question", "ad_limit_reason", "brief"]
    source_ref: NonEmptyStr           # case_id or limit_id
    span: NonEmptyStr                 # verbatim substring of the source text
    effective_on: date | None = None
    extracted_by: Literal["regex", "llm"]
    template_id: NonEmptyStr | None = None


class Triage(StrictModel):
    family: NonEmptyStr
    tier: Tier
    modifiers: tuple[NonEmptyStr, ...] = ()
    params: tuple[ExtractedParam, ...] = ()
    unresolved_sentences: tuple[str, ...] = ()


class MetricFact(StrictModel):
    """One entry of decision_metrics_json before serialization (one per delivery on an eligible scope)."""
    ad_id: AdId
    scope_id: ScopeId
    delivery_id: DeliveryId
    spend_usd: Decimal = Field(ge=0)
    qualifying_outcomes: NonNegInt | None
    primary_name: Objective
    primary_value: Decimal | int | None
    primary_status: MetricStatus
    secondary_name: NonEmptyStr
    secondary_numerator: NonNegInt | None
    secondary_denominator: NonNegInt | None
    secondary_window_days: NonNegInt | None
    secondary_value: Decimal | None
    secondary_status: MetricStatus
    operator: Operator
    limit_pct: Decimal
    meets_limit: bool | None
    outcome_report_id: OutcomeReportId | None
    secondary_report_id: SecondaryReportId | None
    secondary_settles_on: date | None = None

    @model_validator(mode="after")
    def _semantics(self) -> "MetricFact":
        if self.secondary_status in ("pending", "unavailable", "partial_window") and self.meets_limit is not None:
            raise ValueError("meets_limit must be null unless the secondary metric is confirmed")
        return self


class ResolvedLimit(StrictModel):
    scope_id: ScopeId
    ad_id: AdId
    limit_id: LimitId
    cap_usd: Decimal = Field(ge=0)          # min(max_spend_usd, unit conversion) per §1.2
    effective_on: date
    reason: NonEmptyStr


class Candidate(StrictModel):
    """A fundable placement after eligibility, metric and family filters, in global rank order."""
    rank: PosInt
    ad_id: AdId
    scope_id: ScopeId
    delivery_id: DeliveryId
    efficiency: Decimal                     # objective-specific ranking value (§1.6)
    scope_cap_usd: Decimal | None
    ad_cap_usd: Decimal | None
    excluded_reason: NonEmptyStr | None = None


class AllocationLine(StrictModel):
    ad_id: AdId
    scope_id: ScopeId
    amount_usd: PosInt                      # whole dollars (D5)
    binding_constraint: Literal["scope_cap", "ad_limit", "budget", "shared_cap", "block_price", "reservation_price",
                                "booking_option", "uncapped"]
    delivery_id: DeliveryId


class ExperimentQuote(StrictModel):
    """Proposed-test feasibility (§1.3); every field computed, never generated."""
    label: NonEmptyStr | None = None        # e.g. "standard" / "accelerated" when inventory offers slot options
    arms: PosInt = 2
    total_cost_usd: Decimal | None = None   # when the quote is a slot total rather than per-arm media
    per_arm_media_usd: Decimal | None = None
    one_time_fees_usd: Decimal = Decimal(0)
    estimated_cost_usd: Decimal | None = None
    available_for_test_usd: Decimal | None = None
    fits_budget: bool | None = None
    start_date: date | None = None
    delivery_days: NonNegInt | None = None
    review_days: NonNegInt | None = None
    result_date: date | None = None
    result_deadline: date | None = None
    fits_deadline: bool | None = None
    sample_size_per_arm: PosInt | None = None
    available_per_arm: PosInt | None = None
    assigned_per_arm_per_day: PosInt | None = None
    fits_sample: bool | None = None         # sample_size_per_arm <= available_per_arm
    source_refs: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _consistency(self) -> "ExperimentQuote":
        if self.fits_budget is not None and (self.estimated_cost_usd is None or self.available_for_test_usd is None):
            raise ValueError("fits_budget needs both cost and available budget")
        if self.fits_deadline is not None and (self.result_date is None or self.result_deadline is None):
            raise ValueError("fits_deadline needs result_date and result_deadline")
        return self


class ArmFact(StrictModel):
    arm_id: NonEmptyStr
    delivery_ids: tuple[DeliveryId, ...] = Field(min_length=1)
    ad_ids: tuple[AdId, ...] = Field(min_length=1)
    spend_usd: Decimal
    qualifying_outcomes: NonNegInt | None
    primary_value: Decimal | int | None
    secondary_value: Decimal | None
    secondary_status: MetricStatus
    meets_limit: bool | None
    primary_status: MetricStatus = "confirmed"
    secondary_numerator: NonNegInt | None = None
    secondary_denominator: NonNegInt | None = None
    pooled: bool = False
    settled: bool = True
    outcome_report_ids: tuple[OutcomeReportId, ...] = ()
    secondary_report_ids: tuple[SecondaryReportId, ...] = ()
    narrative_changed_element: NonEmptyStr
    narrative_held_fixed: NonEmptyStr
    narrative_assignment: NonEmptyStr


class ComparisonFact(StrictModel):
    comparison_id: ComparisonId
    reported_on: date
    arms: tuple[ArmFact, ...] = Field(min_length=2)
    pooled: bool
    narratives_vary: bool = False
    single_change_candidate: bool = False
    multi_change_signals: tuple[NonEmptyStr, ...] = ()


class PlacementRuleSet(StrictModel):
    """Structured constraints parsed from the in-force ad_limits.reason (spec §1.2)."""
    scope_id: ScopeId
    ad_id: AdId
    limit_id: LimitId
    caption_only: bool = False
    max_video_seconds: Decimal | None = None
    max_images: PosInt | None = None
    crop_top_pct: Decimal | None = None
    required_cta: NonEmptyStr | None = None
    required_copy_language: NonEmptyStr | None = None
    required_cues: tuple[NonEmptyStr, ...] = ()
    excluded_creative: tuple[NonEmptyStr, ...] = ()
    unparsed_placement_requirements: tuple[NonEmptyStr, ...] = ()

    @property
    def has_creative_rules(self) -> bool:
        return bool(self.caption_only or self.max_video_seconds is not None or self.max_images or self.crop_top_pct
                    or self.required_cta or self.required_copy_language or self.required_cues
                    or self.excluded_creative or self.unparsed_placement_requirements)


class ComplianceVerdict(StrictModel):
    """Creative compliance for one (scope, ad) placement; from deterministic checks or Step 7/9 media judgement."""
    scope_id: ScopeId
    ad_id: AdId
    complies: bool | None                   # None = cannot be established (OPEN-7 -> not fundable)
    checks: tuple[NonEmptyStr, ...] = ()
    unverified: tuple[NonEmptyStr, ...] = ()
    source: Literal["deterministic", "media_index", "llm"] = "deterministic"


class PeerComparability(StrictModel):
    delivery_id: DeliveryId
    ad_id: AdId
    brand: NonEmptyStr
    scope_id: ScopeId
    comparable: bool
    mismatches: tuple[NonEmptyStr, ...] = ()
    outcome_report_id: OutcomeReportId | None = None
    secondary_report_id: SecondaryReportId | None = None


class MediaFact(StrictModel):
    """One indexed observation from media/media_index.jsonl (spec §2.2 media roles)."""
    asset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    relative_path: NonEmptyStr
    kind: Literal["image", "video_frame", "video_transcript", "video_meta"]
    start_ms: NonNegInt | None = None
    end_ms: NonNegInt | None = None
    text: str = ""                          # OCR or transcript
    description: str = ""                   # visual description (objects, people, layout, CTA)
    model: NonEmptyStr
    prompt_version: NonEmptyStr
    degraded: bool = False


class EvidenceBundle(StrictModel):
    request: MarketingRequest
    case_id: CaseId
    triage: Triage
    eligible_scope_ids: tuple[ScopeId, ...]
    ineligible_scope_ids: tuple[ScopeId, ...]
    metrics: tuple[MetricFact, ...]
    limits: tuple[ResolvedLimit, ...] = ()
    candidates: tuple[Candidate, ...] = ()
    rollout: tuple[AllocationLine, ...] = ()
    unallocated_usd: NonNegInt
    test_quote: ExperimentQuote | None = None
    test_options: tuple[ExperimentQuote, ...] = ()
    comparisons: tuple[ComparisonFact, ...] = ()
    placement_rules: tuple[PlacementRuleSet, ...] = ()
    compliance: tuple[ComplianceVerdict, ...] = ()
    peer_benchmarks: tuple[PeerComparability, ...] = ()
    supporting_citations: tuple[SourceId, ...] = ()
    segments: tuple[SegmentId, ...] = ()
    media: tuple[MediaFact, ...] = ()
    mandatory_citations: tuple[SourceId, ...] = ()
    allowed_ids: frozenset[str] = frozenset()
    facts: dict[str, str] = Field(default_factory=dict)    # fact key -> canonical value (numeric-claim check)
    flags: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _budget(self) -> "EvidenceBundle":
        if sum(line.amount_usd for line in self.rollout) + self.unallocated_usd != self.request.budget_int:
            raise ValueError("rollout + unallocated must equal the request budget")
        return self

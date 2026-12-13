"""Typed records for every kickoff input (dataset_forensics.md §2–§7, spec §1.1).

The repository layer (Step 4) builds these from read-only SQLite/CSV/Markdown. Validators mirror the
database CHECK constraints plus the invariants proven in Step 2, so a malformed row fails loudly instead
of silently skewing a metric. Money is `Decimal` (floats from SQLite pass through `str`, never binary).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, field_validator, model_validator

from .base import (AdId, ArmId, CampaignId, CaseId, ComparisonId, DeliveryId, LimitId, NonEmptyStr, Objective,
                   Operator, OutcomeReportId, ScopeId, SecondaryReportId, SegmentId, StrictModel, to_decimal)


def _blank_to_none(v: object) -> object:
    return None if isinstance(v, str) and v.strip() == "" else v


def _exact_decimal(v: object) -> object:
    if v is None or isinstance(v, Decimal):
        return v
    if isinstance(v, bool):
        raise ValueError("bool is not a number")
    if isinstance(v, (int, float)):
        return to_decimal(v)
    return v


OptDecimal = Annotated[Decimal | None, BeforeValidator(_exact_decimal), BeforeValidator(_blank_to_none)]
Money = Annotated[Decimal, BeforeValidator(_exact_decimal), Field(ge=0)]
NonNegDecimal = Annotated[Decimal, Field(ge=0)]
OptMoney = Annotated[NonNegDecimal | None, BeforeValidator(_exact_decimal), BeforeValidator(_blank_to_none)]
OptStr = Annotated[str | None, BeforeValidator(_blank_to_none)]


class MarketingRequest(StrictModel):
    """One row of marketing_requests.csv / sample_marketing_requests.csv (identical headers)."""
    case_id: CaseId
    campaign_id: CampaignId
    question: NonEmptyStr
    as_of: date
    decision_deadline: date
    budget_usd: Money
    objective: Objective
    success_event: NonEmptyStr
    outcome_value_usd: OptMoney = None
    incentive_cost_usd: OptMoney = None
    secondary_metric: NonEmptyStr
    secondary_operator: Operator
    secondary_limit_pct: Annotated[Decimal, BeforeValidator(_exact_decimal), Field(ge=0, le=100)]

    @field_validator("budget_usd")
    @classmethod
    def _whole_dollars(cls, v: Decimal) -> Decimal:
        # D5: allocations are whole dollars; every kickoff budget is integral (edge_case_findings §2).
        if v != v.to_integral_value():
            raise ValueError(f"budget_usd {v} is not a whole-dollar amount")
        return v

    @model_validator(mode="after")
    def _dates(self) -> "MarketingRequest":
        if self.decision_deadline < self.as_of:
            raise ValueError("decision_deadline precedes as_of")
        return self

    @property
    def budget_int(self) -> int:
        return int(self.budget_usd)


class CaseScope(StrictModel):
    scope_id: ScopeId
    case_id: CaseId | None              # NULL = peer/benchmark scope
    country: NonEmptyStr
    region: OptStr = None
    audience: NonEmptyStr
    platform: NonEmptyStr
    channel: NonEmptyStr
    device: OptStr = None
    os: OptStr = None
    language: OptStr = None
    age_band: OptStr = None
    eligible: bool | None = None
    max_spend_usd: OptMoney = None      # NULL = no scope-level cap (D2); 0 = $0 allowed

    @field_validator("eligible", mode="before")
    @classmethod
    def _eligible_int(cls, v: object) -> object:
        if v in (0, 1) and not isinstance(v, bool):
            return bool(v)
        return v

    @model_validator(mode="after")
    def _peer_consistency(self) -> "CaseScope":
        if self.case_id is None and (self.eligible is not None or self.max_spend_usd is not None):
            raise ValueError("peer scopes (case_id NULL) carry no eligibility or cap")
        if self.case_id is not None and self.eligible is None:
            raise ValueError("client scopes require eligible")
        return self

    @property
    def is_peer(self) -> bool:
        return self.case_id is None


class Ad(StrictModel):
    ad_id: AdId
    campaign_id: CampaignId
    ad_copy: OptStr = None
    cta: OptStr = None
    media_path: str = ""                # one path, or newline-separated carousel frames
    ad_source: Literal["campaign", "peer"]
    brand: NonEmptyStr

    @property
    def media_paths(self) -> tuple[str, ...]:
        return tuple(p.strip() for p in self.media_path.replace("\r", "\n").split("\n") if p.strip())

    @property
    def creative_format(self) -> Literal["text", "image", "carousel", "video"]:
        paths = self.media_paths
        if not paths:
            return "text"
        if any(p.lower().endswith(".mp4") for p in paths):
            return "video"
        return "carousel" if len(paths) > 1 else "image"


class Delivery(StrictModel):
    delivery_id: DeliveryId
    scope_id: ScopeId
    delivery_date: date
    impressions: int = Field(ge=0)
    clicks: int = Field(ge=0)
    interactions: int | None = Field(default=None, ge=0)
    video_starts: int | None = Field(default=None, ge=0)
    spend_usd: Money
    ad_id: AdId


class OutcomeReport(StrictModel):
    report_id: OutcomeReportId
    delivery_id: DeliveryId
    event: NonEmptyStr
    stage: Literal["funnel", "outcome"]
    count: int | None = Field(default=None, ge=0)     # NULL = pending (settles_on set)
    reported_on: date
    settles_on: date | None = None
    measurement_definition: OptStr = None

    @model_validator(mode="after")
    def _check(self) -> "OutcomeReport":
        if self.settles_on is not None and (self.count is not None or self.settles_on < self.reported_on):
            raise ValueError("settles_on requires count NULL and settles_on >= reported_on")
        return self

    @property
    def is_pending(self) -> bool:
        return self.count is None


class SecondaryReport(StrictModel):
    report_id: SecondaryReportId
    delivery_id: DeliveryId
    metric: NonEmptyStr
    numerator: int | None = Field(default=None, ge=0)
    denominator: int | None = Field(default=None, ge=0)
    window_days: int = Field(ge=0)
    reported_on: date
    settles_on: date | None = None

    @model_validator(mode="after")
    def _check(self) -> "SecondaryReport":
        if self.numerator is not None and (self.denominator is None or self.numerator > self.denominator):
            raise ValueError("numerator requires a denominator >= numerator")
        if self.settles_on is not None and (self.numerator is not None or self.settles_on < self.reported_on):
            raise ValueError("settles_on requires numerator NULL and settles_on >= reported_on")
        return self


class AdLimit(StrictModel):
    limit_id: LimitId
    scope_id: ScopeId
    ad_id: AdId
    max_spend_usd: OptMoney = None
    remaining_capacity: int | None = Field(default=None, ge=0)
    effective_on: date
    reported_on: date
    reason: NonEmptyStr             # evidence channel: placement rules, test pricing, signed terms (§1.2)

    @model_validator(mode="after")
    def _check(self) -> "AdLimit":
        if self.max_spend_usd is None and self.remaining_capacity is None:
            raise ValueError("an ad limit needs max_spend_usd or remaining_capacity")
        return self


class ABTestRow(StrictModel):
    comparison_id: ComparisonId
    arm_id: ArmId
    delivery_id: DeliveryId
    assignment_method: NonEmptyStr  # free text, per arm
    changed_element: NonEmptyStr    # free text, per arm
    held_fixed: NonEmptyStr         # free text, per arm
    reported_on: date


class VideoSegment(StrictModel):
    segment_report_id: SegmentId
    delivery_id: DeliveryId
    segment_start_ms: int = Field(ge=0)
    segment_end_ms: int
    playbacks_at_start: int = Field(ge=0)
    playbacks_at_end: int = Field(ge=0)
    cta_clicks: int | None = Field(default=None, ge=0)
    reported_on: date

    @model_validator(mode="after")
    def _check(self) -> "VideoSegment":
        if self.segment_end_ms <= self.segment_start_ms:
            raise ValueError("segment_end_ms must exceed segment_start_ms")
        if self.playbacks_at_end > self.playbacks_at_start:
            raise ValueError("playbacks_at_end exceeds playbacks_at_start")
        return self


class CampaignBrief(StrictModel):
    """Parsed `dataset/campaign_briefs/*.md`; resolved by the header campaign ID, never the file name."""
    campaign_id: CampaignId
    title: NonEmptyStr
    relative_path: NonEmptyStr
    total_budget_usd: Money
    testing_allowance_usd: OptMoney = None
    primary_metric: NonEmptyStr
    qualifying_outcome: NonEmptyStr
    decision_deadline_text: NonEmptyStr
    body: NonEmptyStr

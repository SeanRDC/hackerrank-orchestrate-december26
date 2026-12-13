"""The `output.csv` contract (problem_statement.md "Required Output", dataset/output_json.md, spec §1.4–§1.9).

Design rules
  * One model per `_json` column element; every cell is an array of these objects.
  * Keys the contract requires are always present, even when JSON `null` (e.g. `comparison_id` of a proposed
    test, `ad_variant_id` of a new idea). Optional extension fields (D4) are emitted only when they were set
    (`exclude_unset`), so worked plans that omit them round-trip unchanged.
  * Numbers are strict JSON numbers; money we decide (`allocation_usd`, `unallocated_budget_usd`) is an int.
  * Cross-field semantics are validated here (status ↔ value ↔ meets_limit, numerator/denominator ↔ value,
    test-cost ↔ fits_budget); case-level checks against the dataset belong to the verifier.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field, StrictBool, StringConstraints, model_validator

from .base import (AdId, CaseId, ComparisonId, MetricStatus, NonEmptyStr, NonNegInt, Number, Objective,
                   Operator, PosInt, ScopeId, SourceId, StrictModel, compare, round_cents, to_decimal)

OUTPUT_COLUMNS: tuple[str, ...] = (
    "case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
    "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale",
)
JSON_COLUMNS: tuple[str, ...] = tuple(c for c in OUTPUT_COLUMNS if c.endswith("_json"))
_FORMULA_PREFIX = ("=", "+", "-", "@")
_VALUELESS: frozenset[str] = frozenset({"pending", "unavailable"})


class ScopeRef(StrictModel):
    scope_id: ScopeId


# --------------------------------------------------------------------------------------- allocations_json
class Allocation(StrictModel):
    ad_variant_id: AdId
    scope: ScopeRef
    allocation_usd: PosInt


# ---------------------------------------------------------------------------------- decision_metrics_json
class PrimaryMetric(StrictModel):
    name: Objective
    value: Number | None
    unit: Literal["USD", "count"]
    status: MetricStatus

    @model_validator(mode="after")
    def _semantics(self) -> "PrimaryMetric":
        expected_unit = "count" if self.name == "max_confirmed_outcomes" else "USD"
        if self.unit != expected_unit:
            raise ValueError(f"primary {self.name} must use unit {expected_unit!r}")
        if self.status in _VALUELESS and self.value is not None:
            raise ValueError(f"primary status {self.status!r} requires value null")
        if self.status not in _VALUELESS and self.value is None:
            raise ValueError(f"primary status {self.status!r} requires a numeric value")
        return self


class SecondaryMetric(StrictModel):
    name: NonEmptyStr
    value: Number | None
    unit: Literal["percent"]
    status: MetricStatus
    operator: Operator
    limit: Number
    meets_limit: StrictBool | None
    numerator: NonNegInt | None = None      # D4, emitted when helpful for rate verification
    denominator: NonNegInt | None = None    # D4

    @model_validator(mode="after")
    def _semantics(self) -> "SecondaryMetric":
        if self.status in _VALUELESS:
            if self.value is not None or self.meets_limit is not None:
                raise ValueError(f"secondary status {self.status!r} requires value null and meets_limit null")
        elif self.value is None:
            raise ValueError(f"secondary status {self.status!r} requires a numeric value")
        if self.status == "partial_window" and self.meets_limit is not None:
            raise ValueError("partial_window cannot establish the limit: meets_limit must be null (OPEN-3)")
        if self.status == "confirmed":
            expected = compare(to_decimal(self.value), self.operator, to_decimal(self.limit))
            if self.meets_limit is not expected:
                raise ValueError(f"meets_limit={self.meets_limit} contradicts {self.value} {self.operator} {self.limit}")
        if (self.numerator is None) != (self.denominator is None):
            raise ValueError("numerator and denominator must be given together")
        if self.numerator is not None and self.denominator is not None:
            if self.numerator > self.denominator:
                raise ValueError("numerator exceeds denominator")
            if self.value is not None and self.denominator > 0:
                rate = round_cents(Decimal(100) * self.numerator / self.denominator)
                if rate != round_cents(to_decimal(self.value)):
                    raise ValueError(f"value {self.value} != 100*{self.numerator}/{self.denominator} ({rate})")
        return self


class DecisionMetric(StrictModel):
    ad_variant_id: AdId
    scope: ScopeRef
    spend_usd: Number | None = None                 # D4
    qualifying_outcomes: NonNegInt | None = None    # D4 — 0 is a measured zero, null is unknown
    primary: PrimaryMetric
    secondary: SecondaryMetric

    @model_validator(mode="after")
    def _non_negative_spend(self) -> "DecisionMetric":
        if self.spend_usd is not None and self.spend_usd < 0:
            raise ValueError("spend_usd must be >= 0")
        return self


# --------------------------------------------------------------------------- creative_recommendations_json
class CreativeRecommendation(StrictModel):
    ad_variant_id: AdId | None                      # null = new idea with no base variant (required key)
    element: NonEmptyStr
    proposed_change: NonEmptyStr
    reference: NonEmptyStr | None = None            # timestamp / image detail / exact copy line
    reason: NonEmptyStr | None = None               # D4
    source_id: SourceId | None = None               # D4 (must also appear in evidence_refs_json)


# ---------------------------------------------------------------------------------------- comparisons_json
class ArmResult(StrictModel):
    """Optional per-arm readout for analyzed tests (contract: 'report the primary and secondary results for each arm')."""
    arm_id: NonEmptyStr
    delivery_ids: list[Annotated[str, StringConstraints(pattern=r"^delivery_\d+$")]] = Field(min_length=1)
    spend_usd: Number | None = None
    qualifying_outcomes: NonNegInt | None = None
    primary_value: Number | None = None
    secondary_value: Number | None = None
    secondary_status: MetricStatus | None = None
    meets_limit: StrictBool | None = None


class Comparison(StrictModel):
    status: Literal["analyzed", "proposed"]
    comparison_id: ComparisonId | None              # required key; null for proposed tests
    arms: list[NonEmptyStr] = Field(min_length=2)
    varied: list[NonEmptyStr] = Field(min_length=1)
    held_fixed: list[NonEmptyStr] = Field(min_length=1)
    finding: NonEmptyStr | None = None
    decision_rule: NonEmptyStr | None = None
    estimated_cost_usd: Number | None = None        # D4: both arms + one-time fees
    available_for_test_usd: Number | None = None    # D4: budget left after rollout
    fits_budget: StrictBool | None = None           # D4
    fits_deadline: StrictBool | None = None         # D4: only when the request gives a result date
    sample_size_per_arm: PosInt | None = None       # contract: "include sample sizes and timing ..."
    expected_result_date: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None
    arm_results: list[ArmResult] | None = None

    @model_validator(mode="after")
    def _semantics(self) -> "Comparison":
        if self.status == "analyzed":
            if self.comparison_id is None:
                raise ValueError("an analyzed comparison needs its recorded comparison_id")
            if not self.finding:
                raise ValueError("an analyzed comparison needs a finding")
        else:
            if self.comparison_id is not None:
                raise ValueError("a proposed comparison must use comparison_id null")
            if not self.decision_rule:
                raise ValueError("a proposed comparison needs a decision_rule")
        if self.fits_budget is not None:
            if self.estimated_cost_usd is None or self.available_for_test_usd is None:
                raise ValueError("fits_budget requires estimated_cost_usd and available_for_test_usd")
            if self.fits_budget is not (to_decimal(self.estimated_cost_usd) <= to_decimal(self.available_for_test_usd)):
                raise ValueError("fits_budget contradicts estimated_cost_usd vs available_for_test_usd")
        for f in ("estimated_cost_usd", "available_for_test_usd"):
            v = getattr(self, f)
            if v is not None and v < 0:
                raise ValueError(f"{f} must be >= 0")
        return self


# ------------------------------------------------------------------------------------- evidence_refs_json
class EvidenceRef(StrictModel):
    source_id: SourceId
    detail: NonEmptyStr


# --------------------------------------------------------------------------------------------- the row
class OutputRow(StrictModel):
    case_id: CaseId
    allocations: list[Allocation]
    unallocated_budget_usd: NonNegInt
    decision_metrics: list[DecisionMetric]
    creative_recommendations: list[CreativeRecommendation]
    comparisons: list[Comparison]
    evidence_refs: list[EvidenceRef]
    rationale: NonEmptyStr

    @model_validator(mode="after")
    def _row_semantics(self) -> "OutputRow":
        pairs = [(a.scope.scope_id, a.ad_variant_id) for a in self.allocations]
        if len(pairs) != len(set(pairs)):
            raise ValueError("duplicate (scope, ad) allocation lines")
        if "\n" in self.rationale or "\r" in self.rationale:
            raise ValueError("rationale must be single-line")
        if self.rationale.startswith(_FORMULA_PREFIX):
            raise ValueError("rationale must not start with a spreadsheet formula character")
        return self

    # -- budget -----------------------------------------------------------------------------------------
    @property
    def allocated_usd(self) -> int:
        return sum(a.allocation_usd for a in self.allocations)

    def reconciles(self, budget_usd: Decimal) -> bool:
        """Invariant 3 (§1.7): Σ allocation + unallocated == budget, exactly."""
        return Decimal(self.allocated_usd + self.unallocated_budget_usd) == to_decimal(budget_usd)

    # -- CSV codec ----------------------------------------------------------------------------------------
    @classmethod
    def from_csv_record(cls, record: dict[str, str]) -> "OutputRow":
        if tuple(record) != OUTPUT_COLUMNS:
            raise ValueError(f"columns {tuple(record)} != contract {OUTPUT_COLUMNS}")
        un = record["unallocated_budget_usd"]
        if not re.fullmatch(r"\d+", un):
            raise ValueError(f"unallocated_budget_usd must be a whole-dollar integer literal, got {un!r}")
        cells: dict[str, Any] = {}
        for col in JSON_COLUMNS:
            raw = record[col]
            if "\n" in raw or "\r" in raw:
                raise ValueError(f"{col} must be single-line JSON")
            value = json.loads(raw)
            if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
                raise ValueError(f"{col} must be a JSON array of objects")
            cells[col.removesuffix("_json")] = value
        return cls.model_validate({"case_id": record["case_id"], "unallocated_budget_usd": int(un),
                                   "rationale": record["rationale"], **cells})

    def json_cell(self, column: str) -> str:
        items = getattr(self, column.removesuffix("_json"))
        payload = [i.model_dump(mode="json", exclude_unset=True) for i in items]
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

    def to_csv_record(self) -> dict[str, str]:
        rec = {"case_id": self.case_id, "unallocated_budget_usd": str(self.unallocated_budget_usd),
               "rationale": self.rationale}
        rec.update({c: self.json_cell(c) for c in JSON_COLUMNS})
        return {c: rec[c] for c in OUTPUT_COLUMNS}

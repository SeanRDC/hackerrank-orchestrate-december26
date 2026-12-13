"""Shared schema primitives (docs/architecture_spec.md §1, §3)."""
from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StringConstraints

CENT = Decimal("0.01")


class StrictModel(BaseModel):
    """Unknown keys are errors; instances are immutable."""
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=False)


# JSON number exactly as it appears in a contract cell: never bool, never a numeric string.
Number = StrictInt | StrictFloat
NonNegInt = Annotated[StrictInt, Field(ge=0)]
PosInt = Annotated[StrictInt, Field(gt=0)]

# Identifier namespaces observed in the dataset (dataset_forensics.md §5).
CaseId = Annotated[str, StringConstraints(pattern=r"^case_\d+$")]
CampaignId = Annotated[str, StringConstraints(pattern=r"^campaign_\d+$")]
ScopeId = Annotated[str, StringConstraints(pattern=r"^scope_\d+$")]
AdId = Annotated[str, StringConstraints(pattern=r"^ad_\d+$")]
DeliveryId = Annotated[str, StringConstraints(pattern=r"^delivery_\d+$")]
ComparisonId = Annotated[str, StringConstraints(pattern=r"^ab-test_\d+$")]
ArmId = Annotated[str, StringConstraints(pattern=r"^arm_\d+$")]
LimitId = Annotated[str, StringConstraints(pattern=r"^ad-limit_\d+$")]
OutcomeReportId = Annotated[str, StringConstraints(pattern=r"^outcome-report_\d+$")]
SecondaryReportId = Annotated[str, StringConstraints(pattern=r"^secondary-report_\d+$")]
SegmentId = Annotated[str, StringConstraints(pattern=r"^video-segment_\d+$")]
SOURCE_ID_PATTERN = (r"^(case|campaign|scope|delivery|ad|ad-limit|outcome-report|secondary-report|ab-test|arm|"
                     r"video-segment)_\d+$")
SourceId = Annotated[str, StringConstraints(pattern=SOURCE_ID_PATTERN)]
NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]

Objective = Literal["cost_per_outcome", "net_value", "max_confirmed_outcomes"]
Operator = Literal["<=", ">="]
MetricStatus = Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]


def round_cents(x: Decimal) -> Decimal:
    """ROUND_HALF_EVEN to cents — proven by 10 ties in the worked plans (82/16 = 5.125 → 5.12)."""
    return x.quantize(CENT, ROUND_HALF_EVEN)


def to_decimal(x: int | float | Decimal | str) -> Decimal:
    """Exact decimal for a JSON/SQLite number (floats go through repr, never binary expansion)."""
    if isinstance(x, bool):
        raise TypeError("bool is not a number")
    return x if isinstance(x, Decimal) else Decimal(str(x))


def compare(value: Decimal, operator: str, limit: Decimal) -> bool:
    """Secondary-limit check; equality passes for both ceilings and floors (case_25: 94 vs 94)."""
    if operator == "<=":
        return value <= limit
    if operator == ">=":
        return value >= limit
    raise ValueError(f"unknown operator {operator!r}")

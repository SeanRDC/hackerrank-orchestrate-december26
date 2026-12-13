"""Effective spend caps and placement rules per (scope, ad) (docs/architecture_spec.md §1.2, §1.6).

* Scope cap: ``NULL`` = unbounded at the scope layer (D2), ``0`` = $0.
* Ad cap from the Rule A row in force: ``max_spend_usd``; ``remaining_capacity == 0`` closes the placement;
  ``> 0`` converts conservatively to ``floor(units × spend / outcomes)`` (flagged if it ever binds).
* Placement rules and signed terms are parsed only from the in-force row; superseded rows are history.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal

from schemas.evidence import PlacementRuleSet, ResolvedLimit
from schemas.inputs import AdLimit, CaseScope

from .params import LimitTerms, resolve_reason


@dataclass(frozen=True)
class AdCap:
    cap_usd: Decimal | None
    limit: AdLimit | None
    terms: LimitTerms | None
    units_binding: bool = False
    flags: tuple[str, ...] = ()


def scope_cap(scope: CaseScope) -> Decimal | None:
    return scope.max_spend_usd


def ad_cap(limit: AdLimit | None, spend: Decimal | None, outcomes: int | None, as_of) -> AdCap:
    if limit is None:
        return AdCap(None, None, None)
    terms = resolve_reason(limit.reason, limit.limit_id, as_of)
    caps: list[Decimal] = []
    flags: list[str] = []
    if limit.max_spend_usd is not None:
        caps.append(limit.max_spend_usd)
    units_binding = False
    if limit.remaining_capacity is not None:
        if limit.remaining_capacity == 0:
            caps.append(Decimal(0))
            flags.append(f"{limit.limit_id}:remaining_capacity_zero_closed")
        elif outcomes and spend is not None:
            unit_cap = (limit.remaining_capacity * spend / outcomes).to_integral_value(ROUND_FLOOR)
            if limit.max_spend_usd is None or unit_cap < limit.max_spend_usd:
                units_binding = True
                flags.append(f"{limit.limit_id}:remaining_capacity_binds")
            caps.append(unit_cap)
        else:
            flags.append(f"{limit.limit_id}:remaining_capacity_unconvertible")
    if terms.stated_cap_usd is not None and limit.max_spend_usd is not None and terms.stated_cap_usd != limit.max_spend_usd:
        flags.append(f"{limit.limit_id}:reason_cap_mismatch")
    return AdCap(min(caps) if caps else None, limit, terms, units_binding, tuple(flags))


def resolved_limit(cap: AdCap) -> ResolvedLimit | None:
    if cap.limit is None or cap.cap_usd is None:
        return None
    return ResolvedLimit(scope_id=cap.limit.scope_id, ad_id=cap.limit.ad_id, limit_id=cap.limit.limit_id,
                         cap_usd=cap.cap_usd, effective_on=cap.limit.effective_on, reason=cap.limit.reason)


def placement_rules(cap: AdCap) -> PlacementRuleSet | None:
    t = cap.terms
    if cap.limit is None or t is None:
        return None
    rules = PlacementRuleSet(
        scope_id=cap.limit.scope_id, ad_id=cap.limit.ad_id, limit_id=cap.limit.limit_id, caption_only=t.caption_only,
        max_video_seconds=t.max_video_seconds, max_images=t.max_images, crop_top_pct=t.crop_top_pct,
        required_cta=t.required_cta, required_copy_language=t.required_copy_language, required_cues=t.required_cues,
        excluded_creative=t.excluded_creative, unparsed_placement_requirements=t.unparsed)
    return rules if rules.has_creative_rules else None

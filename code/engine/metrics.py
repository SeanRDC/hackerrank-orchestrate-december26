"""Deterministic metric facts and their contract serialization (docs/architecture_spec.md §1.3–§1.5).

Exact ``Decimal`` arithmetic; rounding to cents happens once, at serialization (ROUND_HALF_EVEN).
State table (§1.4, user decision Step 5 #1):
  * no visible success row            → primary unavailable, value null, outcomes null
  * success row pending (count NULL)  → primary pending,     value null, outcomes null (never fundable)
  * settled 0 outcomes                → CPO unavailable (zero denominator); max_confirmed 0; net_value −spend
  * no visible secondary row          → unavailable / null / meets null
  * numerator NULL (settles later)    → pending / null / meets null (cite settles_on)
  * denominator 0                     → unavailable
  * window shorter than the metric's stated window (e.g. `seven_day_*` with window_days < 7) → partial_window,
    meets null, not fundable (OPEN-3)
  * question-supplied worst-case audit on a pending secondary → projected worst-case value (flagged)
"""
from __future__ import annotations

import re
from decimal import Decimal

from schemas.base import compare, round_cents
from schemas.evidence import MetricFact
from schemas.inputs import Delivery, MarketingRequest, OutcomeReport, SecondaryReport
from schemas.output import DecisionMetric, PrimaryMetric, ScopeRef, SecondaryMetric

from .params import WORD_NUM, WorstCaseAudit

_WINDOW_WORD = re.compile(r"^(" + "|".join(WORD_NUM) + r"|\d+)_day_", re.I)


def required_window_days(metric_name: str) -> int | None:
    m = _WINDOW_WORD.match(metric_name)
    if not m:
        return None
    w = m.group(1).lower()
    return WORD_NUM[w] if w in WORD_NUM else int(w)


def unit_value(req: MarketingRequest, ad_id: str, per_ad: dict[str, Decimal],
               contribution_override: Decimal | None = None) -> Decimal:
    """Per-outcome value for net_value: per-ad question terms > signed reason terms > request column."""
    base = per_ad.get(ad_id, contribution_override if contribution_override is not None else req.outcome_value_usd)
    return (base or Decimal(0)) - (req.incentive_cost_usd or Decimal(0))


def primary_value(req: MarketingRequest, spend: Decimal, n: int, unit: Decimal) -> Decimal | int | None:
    if req.objective == "cost_per_outcome":
        return None if n == 0 else spend / n
    if req.objective == "max_confirmed_outcomes":
        return n
    return unit * n - spend


def metric_fact(req: MarketingRequest, d: Delivery, o: OutcomeReport | None, s: SecondaryReport | None, *,
                unit: Decimal, worst_case: WorstCaseAudit | None = None) -> tuple[MetricFact, tuple[str, ...]]:
    flags: list[str] = []
    # ---------------------------------------------------------------- primary
    if o is None:
        p_status, p_val, n = "unavailable", None, None
    elif o.count is None:
        p_status, p_val, n = "pending", None, None
    else:
        n = o.count
        p_val = primary_value(req, d.spend_usd, n, unit)
        p_status = "unavailable" if p_val is None else "confirmed"
        if n == 0:
            flags.append(f"{d.delivery_id}:zero_outcomes")
    # ---------------------------------------------------------------- secondary
    num = den = None
    settles = None
    window = None
    meets: bool | None = None
    s_val: Decimal | None = None
    if s is None:
        s_status = "unavailable"
    else:
        den, window, settles = s.denominator, s.window_days, s.settles_on
        if s.numerator is None:
            s_status = "pending"
            if worst_case and den == worst_case.denominator:
                s_status, s_val = "projected", worst_case.worst_pct
                flags.append(f"{d.delivery_id}:worst_case_audit_projection")
        elif not s.denominator:
            s_status = "unavailable"
        else:
            num = s.numerator
            s_val = Decimal(100) * s.numerator / s.denominator
            req_w = required_window_days(req.secondary_metric)
            s_status = "partial_window" if req_w is not None and s.window_days < req_w else "confirmed"
            if s_status == "partial_window":
                flags.append(f"{d.delivery_id}:partial_window")
        if s_status in ("confirmed", "projected") and s_val is not None:
            meets = compare(round_cents(s_val), req.secondary_operator, req.secondary_limit_pct)
    fact = MetricFact(
        ad_id=d.ad_id, scope_id=d.scope_id, delivery_id=d.delivery_id, spend_usd=d.spend_usd, qualifying_outcomes=n,
        primary_name=req.objective, primary_value=p_val, primary_status=p_status, secondary_name=req.secondary_metric,
        secondary_numerator=num, secondary_denominator=den, secondary_window_days=window, secondary_value=s_val,
        secondary_status=s_status, operator=req.secondary_operator, limit_pct=req.secondary_limit_pct, meets_limit=meets,
        outcome_report_id=o.report_id if o else None, secondary_report_id=s.report_id if s else None,
        secondary_settles_on=settles)
    return fact, tuple(flags)


def is_fundable(f: MetricFact) -> bool:
    """Confirmed primary with outcomes > 0 and a confirmed (or audited worst-case projected) passing secondary."""
    return (f.primary_status == "confirmed" and bool(f.qualifying_outcomes) and f.meets_limit is True
            and f.secondary_status in ("confirmed", "projected"))


def _num(x: Decimal | int | None) -> int | float | None:
    if x is None:
        return None
    if isinstance(x, int):
        return x
    return float(round_cents(x))


def to_decision_metric(f: MetricFact, *, include_counts: bool = True) -> DecisionMetric:
    primary = PrimaryMetric(name=f.primary_name, value=_num(f.primary_value),
                            unit="count" if f.primary_name == "max_confirmed_outcomes" else "USD", status=f.primary_status)
    sec_kwargs = {}
    if include_counts and f.secondary_numerator is not None and f.secondary_denominator is not None:
        sec_kwargs = {"numerator": f.secondary_numerator, "denominator": f.secondary_denominator}
    secondary = SecondaryMetric(name=f.secondary_name, value=_num(f.secondary_value), unit="percent",
                                status=f.secondary_status, operator=f.operator, limit=_num(f.limit_pct),
                                meets_limit=f.meets_limit, **sec_kwargs)
    return DecisionMetric(ad_variant_id=f.ad_id, scope=ScopeRef(scope_id=f.scope_id), spend_usd=_num(f.spend_usd),
                          qualifying_outcomes=f.qualifying_outcomes, primary=primary, secondary=secondary)

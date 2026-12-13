"""Completed A/B aggregation, proposed-test feasibility and peer comparability (spec §1.3, §1.8).

Everything is computed; the LLM later turns the arm narratives into `varied` / `held_fixed` lists, guided by
the deterministic isolation pre-checks below (which never grant credit on their own).
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Iterable, Mapping

from data.repository import CaseSnapshot
from schemas.base import compare, round_cents
from schemas.evidence import ArmFact, ComparisonFact, ExperimentQuote, PeerComparability
from schemas.inputs import MarketingRequest

from .metrics import primary_value, unit_value
from .params import LimitTerms, QuestionParams

_MULTI_CHANGE = re.compile(r"\balso changed\b|\bdifferent languages\b|\btwo changes\b|\bboth (?:the )?\w+ and\b|"
                           r"\band the (?:caption|image|offer|cta|headline|video|flavou?r|audience)\b", re.I)
_CHANGE = re.compile(r"\bchanged\b|\bchange\b|\bdiffer", re.I)


# --------------------------------------------------------------------------------- completed A/B tests
def aggregate_comparisons(snap: CaseSnapshot, per_ad: Mapping[str, Decimal]) -> tuple[ComparisonFact, ...]:
    req = snap.request
    deliveries = {d.delivery_id: d for d in snap.deliveries}
    by_cmp: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for row in snap.ab_rows:
        by_cmp[row.comparison_id][row.arm_id].append(row)
    out = []
    for cid, arms in sorted(by_cmp.items(), key=lambda kv: int(kv[0].rsplit("_", 1)[1])):
        facts = []
        for arm_id, rows in sorted(arms.items()):
            dels = [deliveries[r.delivery_id] for r in rows if r.delivery_id in deliveries]
            if not dels:
                continue
            outs = [snap.qualifying_outcomes.get(d.delivery_id) for d in dels]
            secs = [snap.secondary.get(d.delivery_id) for d in dels]
            spend = sum((d.spend_usd for d in dels), Decimal(0))
            settled_o = all(o is not None and o.count is not None for o in outs)
            settled_s = all(s is not None and s.numerator is not None and s.denominator for s in secs)
            n = sum(o.count for o in outs) if settled_o else None  # type: ignore[union-attr]
            num = sum(s.numerator for s in secs) if settled_s else None  # type: ignore[union-attr]
            den = sum(s.denominator for s in secs) if settled_s else None  # type: ignore[union-attr]
            ad_ids = tuple(dict.fromkeys(d.ad_id for d in dels))
            unit = unit_value(req, ad_ids[0], dict(per_ad))
            p_val = primary_value(req, spend, n, unit) if n is not None else None
            s_val = Decimal(100) * num / den if num is not None and den else None
            meets = compare(round_cents(s_val), req.secondary_operator, req.secondary_limit_pct) if s_val is not None else None
            facts.append(ArmFact(
                arm_id=arm_id, delivery_ids=tuple(d.delivery_id for d in dels), ad_ids=ad_ids, spend_usd=spend,
                qualifying_outcomes=n, primary_value=p_val,
                primary_status="confirmed" if p_val is not None else ("pending" if n is None else "unavailable"),
                secondary_value=s_val, secondary_status="confirmed" if s_val is not None else "pending",
                secondary_numerator=num, secondary_denominator=den, meets_limit=meets, pooled=len(dels) > 1,
                settled=settled_o and settled_s,
                outcome_report_ids=tuple(o.report_id for o in outs if o is not None),
                secondary_report_ids=tuple(s.report_id for s in secs if s is not None),
                narrative_changed_element=rows[0].changed_element, narrative_held_fixed=rows[0].held_fixed,
                narrative_assignment=rows[0].assignment_method))
        if len(facts) < 2:
            continue
        texts = [f.narrative_changed_element for f in facts]
        signals = sorted({m.group(0).lower() for t in texts for m in _MULTI_CHANGE.finditer(t)})
        change_mentions = max(len(_CHANGE.findall(t)) for t in texts)
        out.append(ComparisonFact(
            comparison_id=cid, reported_on=max(r.reported_on for rs in arms.values() for r in rs), arms=tuple(facts),
            pooled=any(f.pooled for f in facts), narratives_vary=len(set(texts)) > 1,
            single_change_candidate=not signals and change_mentions <= 1, multi_change_signals=tuple(signals)))
    return tuple(out)


# ----------------------------------------------------------------------------------- test feasibility
def result_date(start: date, recipients: int, per_day: int, review_days: int) -> tuple[int, date]:
    """Start is day zero; add full delivery days, then full review days (ad_limits.reason rule)."""
    delivery_days = math.ceil(recipients / per_day)
    return delivery_days, start + timedelta(days=delivery_days + review_days)


def experiment_quotes(q: QuestionParams, terms: Iterable[tuple[str, LimitTerms]], available: Decimal) -> tuple[ExperimentQuote, ...]:
    """Every priced test option visible to the case (question pricing + in-force limit terms)."""
    quotes: list[ExperimentQuote] = []
    terms = list(terms)
    timing = next((t for _, t in terms if t.start_date or t.review_days is not None), None)
    for limit_id, t in terms:
        for slot in t.slot_options:
            cost = slot["total_cost_usd"]
            rec, per_day, avail = int(slot["recipients_per_arm"]), int(slot["assigned_per_arm_per_day"]), int(slot["available_per_arm"])
            quotes.append(_quote(label=str(slot["label"]), total=cost, per_arm=None, fees=Decimal(0), available=available,
                                 start=t.start_date, review=t.review_days, rec=rec, per_day=per_day, avail=avail,
                                 target=q.target_result_date, refs=(limit_id,)))
        if t.per_arm_media_usd is not None:
            quotes.append(_quote(label=None, total=None, per_arm=t.per_arm_media_usd, fees=t.one_time_fees_usd or Decimal(0),
                                 available=available, start=t.start_date, review=t.review_days, rec=t.recipients_per_arm,
                                 per_day=t.assigned_per_arm_per_day, avail=t.available_per_arm,
                                 target=q.target_result_date, refs=(limit_id,)))
    if not quotes and q.per_arm_media_usd is not None:
        quotes.append(_quote(label=None, total=None, per_arm=q.per_arm_media_usd, fees=q.one_time_fees_usd or Decimal(0),
                             available=available, start=timing.start_date if timing else None,
                             review=timing.review_days if timing else None, rec=None, per_day=None, avail=None,
                             target=q.target_result_date, refs=("question",)))
    return tuple(quotes)


def _quote(*, label, total, per_arm, fees, available, start, review, rec, per_day, avail, target, refs) -> ExperimentQuote:
    est = total if total is not None else 2 * per_arm + fees
    d_days = r_date = None
    if start is not None and rec and per_day and review is not None:
        d_days, r_date = result_date(start, rec, per_day, review)
    return ExperimentQuote(
        label=label, arms=2, total_cost_usd=total, per_arm_media_usd=per_arm, one_time_fees_usd=fees,
        estimated_cost_usd=est, available_for_test_usd=available, fits_budget=est <= available, start_date=start,
        delivery_days=d_days, review_days=review, result_date=r_date, result_deadline=target if r_date else None,
        fits_deadline=(r_date <= target) if (r_date is not None and target is not None) else None,
        sample_size_per_arm=rec, available_per_arm=avail, assigned_per_arm_per_day=per_day,
        fits_sample=(rec <= avail) if (rec and avail) else None, source_refs=tuple(refs))


def choose_quote(quotes: tuple[ExperimentQuote, ...]) -> ExperimentQuote | None:
    """The largest feasible option (budget, sample, deadline when known); else the cheapest for reporting."""
    if not quotes:
        return None
    feasible = [x for x in quotes if x.fits_budget and x.fits_sample is not False and x.fits_deadline is not False]
    if feasible:
        return max(feasible, key=lambda x: (x.sample_size_per_arm or 0, -(x.estimated_cost_usd or 0)))
    return min(quotes, key=lambda x: x.estimated_cost_usd or Decimal(0))


# ----------------------------------------------------------------------------------- peer comparability
def peer_comparability(snap: CaseSnapshot) -> tuple[PeerComparability, ...]:
    req: MarketingRequest = snap.request
    client_windows = {s.window_days for s in snap.secondary.values() if s.window_days is not None}
    client_defs = {o.measurement_definition for o in snap.qualifying_outcomes.values()}
    client_aud = {s.audience.casefold() for s in snap.eligible_scopes}
    client_mkt = {(s.country, (s.region or "").casefold()) for s in snap.eligible_scopes}
    scopes = {s.scope_id: s for s in snap.peers.scopes}
    ads = {a.ad_id: a for a in snap.peers.ads}
    outs: dict[str, list] = defaultdict(list)
    for o in snap.peers.outcomes:
        outs[o.delivery_id].append(o)
    secs: dict[str, list] = defaultdict(list)
    for s in snap.peers.secondaries:
        secs[s.delivery_id].append(s)
    verdicts = []
    for d in snap.peers.deliveries:
        mism: list[str] = []
        sc = scopes.get(d.scope_id)
        succ = [o for o in outs[d.delivery_id] if o.event == req.success_event]
        if not succ:
            events = sorted({o.event for o in outs[d.delivery_id] if o.stage == "outcome"})
            mism.append(f"success_event: peer reports {events or 'no outcome'} not {req.success_event}")
        elif succ[0].measurement_definition not in client_defs:
            mism.append(f"measurement_definition: {succ[0].measurement_definition!r}")
        sec = [s for s in secs[d.delivery_id] if s.metric == req.secondary_metric]
        if not sec:
            mism.append("secondary: no matching secondary report")
        elif sec[0].window_days not in client_windows:
            mism.append(f"window_days: {sec[0].window_days} vs client {sorted(client_windows)}")
        if sc is not None and sc.audience.casefold() not in client_aud:
            mism.append(f"audience: {sc.audience!r}")
        if sc is not None and (sc.country, (sc.region or "").casefold()) not in client_mkt:
            mism.append(f"market: {sc.country}/{sc.region}")
        verdicts.append(PeerComparability(
            delivery_id=d.delivery_id, ad_id=d.ad_id, brand=ads[d.ad_id].brand if d.ad_id in ads else "unknown",
            scope_id=d.scope_id, comparable=not mism, mismatches=tuple(mism),
            outcome_report_id=succ[0].report_id if succ else None, secondary_report_id=sec[0].report_id if sec else None))
    return tuple(verdicts)

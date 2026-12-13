"""Deterministic citation sets (docs/architecture_spec.md §1.9).

``mandatory``: case_id; every eligible scope; the outcome and secondary report behind every metric entry
(pending rows included — their detail reads "… is pending. Expected <date>."); the delivery of every funded
placement; every visible ad_limit on eligible scopes; every analyzed comparison.
``supporting``: deliveries behind every metric entry (spend source), comparison arm reports, peer records and
the trap/reference delivery named by the question. Supporting refs may be cited when the text relies on them.
"""
from __future__ import annotations

from data.repository import CaseSnapshot
from data.visibility import id_key
from schemas.evidence import AllocationLine, ComparisonFact, MetricFact, PeerComparability


def _ordered(ids) -> tuple[str, ...]:
    seen = dict.fromkeys(i for i in ids if i)
    return tuple(sorted(seen, key=id_key))


def mandatory_citations(snap: CaseSnapshot, metrics: tuple[MetricFact, ...], rollout: tuple[AllocationLine, ...],
                        comparisons: tuple[ComparisonFact, ...]) -> tuple[str, ...]:
    ids = [snap.request.case_id, *(s.scope_id for s in snap.eligible_scopes)]
    for m in metrics:
        ids += [m.outcome_report_id, m.secondary_report_id]
    ids += [line.delivery_id for line in rollout]
    eligible = {s.scope_id for s in snap.eligible_scopes}
    for (scope_id, _), hist in snap.limit_history.items():
        if scope_id in eligible:
            ids += [x.limit_id for x in hist]
    ids += [c.comparison_id for c in comparisons]
    return (snap.request.case_id, *(_ordered(i for i in ids if i != snap.request.case_id)))


def supporting_citations(snap: CaseSnapshot, metrics: tuple[MetricFact, ...], comparisons: tuple[ComparisonFact, ...],
                         peers: tuple[PeerComparability, ...], reference_delivery: str | None,
                         mandatory: tuple[str, ...]) -> tuple[str, ...]:
    ids = [m.delivery_id for m in metrics]
    for c in comparisons:
        for arm in c.arms:
            ids += [*arm.delivery_ids, *arm.outcome_report_ids, *arm.secondary_report_ids]
    for p in peers:
        ids += [p.delivery_id, p.ad_id, p.outcome_report_id, p.secondary_report_id]
    if reference_delivery:
        ids.append(reference_delivery)
        ids += [o.report_id for rows in snap.funnel_outcomes.get(reference_delivery, ()) for o in [rows]]
    ids += [s.scope_id for s in snap.ineligible_scopes if any(d.scope_id == s.scope_id and d.delivery_id == reference_delivery
                                                             for d in snap.deliveries)]
    have = set(mandatory)
    return _ordered(i for i in ids if i not in have)

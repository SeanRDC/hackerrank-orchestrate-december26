"""Row rendering (spec §3.3): Python renders every number-bearing column; the LLM only fills text.

* ``allocations_json``, ``unallocated_budget_usd``, ``decision_metrics_json`` — straight from the bundle.
* ``evidence_refs_json`` — the §1.9 mandatory + supporting citations with deterministic, template ``detail``
  sentences built from the visible records (no LLM tokens).
* ``comparisons_json`` — analyzed entries carry Python arm results; the LLM (or the skeleton) supplies
  ``varied``/``held_fixed``/``finding``. Proposed tests carry Python cost/timing; the LLM names arms and the
  decision rule (Python appends the numbers).
* ``creative_recommendations_json`` / ``rationale`` — LLM text after verification, or the skeleton.

``skeleton(...)`` is the deterministic ``FALLBACK_SKELETON``: template rationale, narrative-copied A/B lists,
template finding/decision rule, no creative claims (spec §3.2).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Iterable, Literal

from data.repository import CaseSnapshot
from data.visibility import id_key
from engine.metrics import to_decision_metric
from schemas.base import round_cents
from schemas.evidence import ComparisonFact, EvidenceBundle
from schemas.llm import AnalyzedOut, CreativeItem, ProposedOut
from schemas.output import (Allocation, ArmResult, Comparison, CreativeRecommendation, EvidenceRef, OutputRow,
                            ScopeRef)

from .prompts import wants_test

_FORMULA = ("=", "+", "-", "@")


@dataclass
class Synthesis:
    rationale: str
    analyzed: dict[str, AnalyzedOut] = field(default_factory=dict)
    proposed: ProposedOut | None = None
    creative: list[CreativeItem] = field(default_factory=list)
    source: Literal["llm", "skeleton"] = "llm"


def _money(x: Any) -> str:
    d = round_cents(Decimal(str(x)))
    return f"${int(d)}" if d == d.to_integral_value() else f"${d}"


def _pct(x: Any) -> str:
    d = round_cents(Decimal(str(x)))
    return f"{d.normalize():f}%"


def safe_text(text: str) -> str:
    t = " ".join(text.split())
    while t.startswith(_FORMULA):
        t = t[1:].lstrip()
    return t or "n/a"


# ------------------------------------------------------------------------------------------- evidence
def _scope_label(s) -> str:
    parts = [s.region or s.country, s.audience, s.platform, s.channel]
    return " ".join(p for p in parts if p)


def describe_ids(bundle: EvidenceBundle, snap: CaseSnapshot, ids: Iterable[str]) -> list[EvidenceRef]:
    req = bundle.request
    scopes = {s.scope_id: s for s in (*snap.eligible_scopes, *snap.ineligible_scopes, *snap.peers.scopes)}
    deliveries = {d.delivery_id: d for d in (*snap.deliveries, *snap.peers.deliveries)}
    outcomes = {o.report_id: o for o in (*snap.qualifying_outcomes.values(),
                                         *(x for rows in snap.funnel_outcomes.values() for x in rows), *snap.peers.outcomes)}
    secs = {s.report_id: s for s in (*snap.secondary.values(), *(x for rows in snap.other_secondaries.values() for x in rows),
                                     *snap.peers.secondaries)}
    limits = {x.limit_id: x for rows in snap.limit_history.values() for x in rows}
    ads = {a.ad_id: a for a in (*snap.campaign_ads, *snap.peers.ads)}
    segs = {s.segment_report_id: s for rows in snap.segments.values() for s in rows}
    comps = {c.comparison_id: c for c in bundle.comparisons}
    caps = {k.removeprefix("scope_cap."): v for k, v in bundle.facts.items() if k.startswith("scope_cap.")}
    out: list[EvidenceRef] = []
    for sid in dict.fromkeys(ids):
        d = None
        if sid == bundle.case_id:
            d = (f"{_money(req.budget_usd)} budget as of {req.as_of}; {req.secondary_metric} must be "
                 f"{req.secondary_operator} {_pct(req.secondary_limit_pct)}")
        elif sid in scopes:
            s = scopes[sid]
            cap = caps.get(sid)
            state = "eligible" if s.eligible else ("not eligible" if s.case_id else "peer benchmark")
            d = f"{_scope_label(s)} is {state}" + (f"; scope cap {_money(cap)}" if cap is not None else
                                                   ("; no scope cap" if s.eligible else ""))
        elif sid in outcomes:
            o = outcomes[sid]
            ad = deliveries[o.delivery_id].ad_id if o.delivery_id in deliveries else "the ad"
            d = (f"{ad} {o.event} is pending. Expected {o.settles_on}" if o.count is None else
                 f"{ad} had {o.count} {o.event} reported {o.reported_on}")
        elif sid in secs:
            s = secs[sid]
            ad = deliveries[s.delivery_id].ad_id if s.delivery_id in deliveries else "the ad"
            d = (f"{ad} {s.metric} is pending. Expected {s.settles_on}" if s.numerator is None or s.denominator is None
                 else f"{ad} {s.metric} was {s.numerator} of {s.denominator} over {s.window_days} days")
        elif sid in deliveries:
            x = deliveries[sid]
            d = f"{x.ad_id} on {x.scope_id} spent {_money(x.spend_usd)} through {x.delivery_date}"
        elif sid in limits:
            x = limits[sid]
            cap = f"capped at {_money(x.max_spend_usd)}" if x.max_spend_usd is not None else "has no dollar cap"
            d = f"{x.ad_id} on {x.scope_id} {cap} from {x.effective_on}"
        elif sid in comps:
            c = comps[sid]
            d = f"Completed comparison of {', '.join(a.arm_id for a in c.arms)} reported {c.reported_on}"
        elif sid.startswith("arm_") and any(a.arm_id == sid for c in comps.values() for a in c.arms):
            c, a = next((c, a) for c in comps.values() for a in c.arms if a.arm_id == sid)
            d = f"{sid} of {c.comparison_id}: {a.narrative_changed_element}"[:200]
        elif sid in segs:
            s = segs[sid]
            d = (f"{_mmss(s.segment_start_ms)}–{_mmss(s.segment_end_ms)}: {s.playbacks_at_start} to "
                 f"{s.playbacks_at_end} playbacks" + (f", {s.cta_clicks} CTA clicks" if s.cta_clicks is not None else ""))
        elif sid in ads:
            a = ads[sid]
            d = f"{a.brand} {a.ad_source} ad" + (f" with CTA {a.cta}" if a.cta else "") + (
                ", text only" if not a.media_path else "")
        if d:
            out.append(EvidenceRef(source_id=sid, detail=safe_text(d)))
    return out


def _mmss(ms: int) -> str:
    m, rem = divmod(int(ms), 60_000)
    s, r = divmod(rem, 1000)
    return f"{m:02d}:{s:02d}" + (f".{r // 100}" if r // 100 else "")


# ------------------------------------------------------------------------------------------- skeleton
def skeleton(bundle: EvidenceBundle) -> Synthesis:
    req = bundle.request
    funded = ", ".join(f"{x.ad_id} on {x.scope_id} ({_money(x.amount_usd)})" for x in bundle.rollout)
    s1 = f"Fund {funded}." if funded else "No placement can be funded at this cutoff."
    s2 = (f"{_money(bundle.unallocated_usd)} stays unallocated because no other placement has a confirmed "
          f"{req.objective.replace('_', ' ')} that meets {req.secondary_metric} {req.secondary_operator} "
          f"{_pct(req.secondary_limit_pct)} within its caps." if bundle.unallocated_usd else
          f"The full {_money(req.budget_usd)} is committed within the scope and ad caps.")
    rationale = safe_text(f"{s1} {s2}")[:300]
    analyzed = {}
    for c in bundle.comparisons:
        varied, held = narrative_lists(c)
        analyzed[c.comparison_id] = AnalyzedOut(
            comparison_id=c.comparison_id, varied=varied, held_fixed=held,
            single_change_isolated=c.single_change_candidate, finding=_finding(c))
    proposed = None
    if wants_test(req.question, bundle):
        metric = req.objective.replace("_", " ")
        proposed = ProposedOut(arms=["current creative", "test variant"], varied=["one creative element"],
                               held_fixed=["audience", "placement", "offer", "budget split"],
                               decision_rule=f"Switch only if the variant improves {metric} and {req.secondary_metric} "
                                             f"stays {req.secondary_operator} {_pct(req.secondary_limit_pct)} after both arms settle.")
    return Synthesis(rationale=rationale, analyzed=analyzed, proposed=proposed, creative=[], source="skeleton")


_SHARED = re.compile(r"\bshared ([^.]+)\.", re.I)
_CHANGED = re.compile(r"\b(?:The |the )?([\w\s-]{2,40}?) changed (from [^.]+|in [^.]+)\.")


def narrative_lists(c: ComparisonFact) -> tuple[list[str], list[str]]:
    """``varied`` / ``held_fixed`` phrases from the templated arm narratives (deterministic, grounded)."""
    held: list[str] = []
    for a in c.arms:
        m = _SHARED.search(a.narrative_held_fixed)
        if m:
            parts = re.split(r",\s*(?:and\s+)?|\s+and\s+", m.group(1))
            held = [p.strip().removeprefix("total arm ").strip() for p in parts if p.strip()]
            break
    varied: list[str] = []
    for a in c.arms:
        m = _CHANGED.search(a.narrative_changed_element)
        if m:
            varied = [f"{m.group(1).strip().lower()} changed {m.group(2).strip()}"]
            break
    if not varied:                                   # other templates: the treatment's own change sentence
        for a in c.arms:
            sents = [x.strip() for x in re.split(r"(?<=[.”])\s+(?=[A-Z])", a.narrative_changed_element) if x.strip()]
            tail = [x for x in sents if not x.startswith(("This is", "The caption", "The button", "The ad has", "Arm ",
                                                          "Use the", "The incumbent", "Verify"))]
            if tail:
                varied = [_clip(tail[-1].rstrip("."), 100)]
                break
    if not varied:                                   # last resort: compare what the arms show
        cap = [re.search(r"caption opens with “([^”]*)", a.narrative_changed_element) for a in c.arms]
        btn = [re.search(r"button reads “([^”]*)", a.narrative_changed_element) for a in c.arms]
        if all(cap) and len({m.group(1) for m in cap}) > 1:
            varied.append("caption")
        if all(btn) and len({m.group(1) for m in btn}) > 1:
            varied.append("CTA label")
    return (varied or [_clip(c.arms[0].narrative_changed_element)]), (held or [_clip(c.arms[0].narrative_held_fixed)])


def _clip(t: str, n: int = 120) -> str:
    t = safe_text(t)
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _finding(c: ComparisonFact) -> str:
    parts = []
    for a in c.arms:
        p = "pending" if a.primary_value is None else (_money(a.primary_value) if isinstance(a.primary_value, Decimal)
                                                       else str(a.primary_value))
        s = a.secondary_status if a.secondary_value is None else _pct(a.secondary_value)
        verdict = {True: "meets the limit", False: "misses the limit", None: "cannot be judged yet"}[a.meets_limit]
        parts.append(f"{a.arm_id} {p} with secondary {s}, {verdict}")
    return safe_text("; ".join(parts) + ".")[:300]


# ------------------------------------------------------------------------------------------- the row
def _decision_rule(rule: str, bundle: EvidenceBundle) -> str:
    q = bundle.test_quote
    tail = []
    if q is not None and q.estimated_cost_usd is not None:
        tail.append(f"Estimated cost {_money(q.estimated_cost_usd)} against {_money(q.available_for_test_usd)} available")
    if q is not None and q.result_date is not None:
        tail.append(f"results expected {q.result_date}")
    text = safe_text(rule)
    if tail:
        text = text.rstrip(".") + ". " + "; ".join(tail) + "."
    return text


def comparisons(bundle: EvidenceBundle, synth: Synthesis) -> list[Comparison]:
    out = []
    for c in bundle.comparisons:
        a = synth.analyzed.get(c.comparison_id) or skeleton(bundle).analyzed[c.comparison_id]
        out.append(Comparison(
            status="analyzed", comparison_id=c.comparison_id, arms=[x.arm_id for x in c.arms],
            varied=[safe_text(v) for v in a.varied], held_fixed=[safe_text(v) for v in a.held_fixed],
            finding=safe_text(a.finding),
            arm_results=[ArmResult(arm_id=x.arm_id, delivery_ids=list(x.delivery_ids), spend_usd=_n(x.spend_usd),
                                   qualifying_outcomes=x.qualifying_outcomes, primary_value=_n(x.primary_value),
                                   secondary_value=_n(x.secondary_value), secondary_status=x.secondary_status,
                                   meets_limit=x.meets_limit) for x in c.arms]))
    if synth.proposed is not None:
        p = synth.proposed
        q = bundle.test_quote
        kw: dict[str, Any] = {}
        if q is not None:
            if q.estimated_cost_usd is not None and q.available_for_test_usd is not None:
                kw.update(estimated_cost_usd=_n(q.estimated_cost_usd), available_for_test_usd=_n(q.available_for_test_usd),
                          fits_budget=q.fits_budget)
            if q.fits_deadline is not None:
                kw["fits_deadline"] = q.fits_deadline
            if q.sample_size_per_arm is not None:
                kw["sample_size_per_arm"] = q.sample_size_per_arm
            if q.result_date is not None:
                kw["expected_result_date"] = q.result_date.isoformat()
        if len(p.arms) != 2 or not p.varied or not p.held_fixed:      # malformed (unrepaired) → skeleton shape
            sk = skeleton(bundle).proposed
            if sk is not None:
                p = p.model_copy(update={"arms": p.arms if len(p.arms) == 2 else sk.arms,
                                         "varied": p.varied or sk.varied, "held_fixed": p.held_fixed or sk.held_fixed})
        out.append(Comparison(status="proposed", comparison_id=None, arms=[safe_text(x) for x in p.arms],
                              varied=[safe_text(x) for x in p.varied], held_fixed=[safe_text(x) for x in p.held_fixed],
                              decision_rule=_decision_rule(p.decision_rule, bundle), **kw))
    return out


def _n(x: Any) -> Any:
    if x is None or isinstance(x, int):
        return x
    return float(round_cents(Decimal(str(x))))


def render_row(bundle: EvidenceBundle, snap: CaseSnapshot, synth: Synthesis) -> OutputRow:
    creative = [CreativeRecommendation(ad_variant_id=c.ad_variant_id, element=safe_text(c.element),
                                       proposed_change=safe_text(c.proposed_change),
                                       reference=safe_text(c.reference) if c.reference else None,
                                       reason=safe_text(c.reason), source_id=c.source_id) for c in synth.creative]
    comps = comparisons(bundle, synth)
    cite = [*bundle.mandatory_citations, *bundle.supporting_citations]
    cite += [c.source_id for c in creative if c.source_id]
    cite += [c.comparison_id for c in comps if c.comparison_id]
    refs = describe_ids(bundle, snap, cite)
    return OutputRow(
        case_id=bundle.case_id,
        allocations=[Allocation(ad_variant_id=x.ad_id, scope=ScopeRef(scope_id=x.scope_id), allocation_usd=x.amount_usd)
                     for x in bundle.rollout],
        unallocated_budget_usd=bundle.unallocated_usd,
        decision_metrics=[to_decision_metric(m) for m in bundle.metrics],
        creative_recommendations=creative, comparisons=comps, evidence_refs=refs,
        rationale=safe_text(synth.rationale)[:300])


def sort_ids(ids: Iterable[str]) -> list[str]:
    return sorted(set(ids), key=id_key)


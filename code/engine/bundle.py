"""``build_evidence_bundle`` — the single deterministic entrypoint of the engine (spec §3.2 EVIDENCE/ENRICH).

snapshot (cutoff-safe, from data.repository) → taxonomy → params → caps & placement rules → metric facts →
compliance (deterministic checks; media/LLM verdicts may be supplied) → allocation → comparisons & test
feasibility → peer comparability → citations → numeric fact table → validated ``EvidenceBundle``.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Iterable, Mapping

from data.repository import CaseSnapshot
from data.visibility import id_key
from schemas.base import round_cents
from schemas.evidence import ComplianceVerdict, EvidenceBundle, MediaFact, PlacementRuleSet, Triage

from . import taxonomy
from .allocate import AllocationInputs, AllocationResult, allocate, deterministic_compliance
from .citations import mandatory_citations, supporting_citations
from .comparisons import aggregate_comparisons, choose_quote, experiment_quotes, peer_comparability
from .limits import ad_cap, placement_rules, resolved_limit
from .metrics import metric_fact, unit_value
from .params import resolve_question

ENGINE_VERSION = "engine-v1"


def build_evidence_bundle(snapshot: CaseSnapshot, media_facts: Iterable[MediaFact] | None = None,
                          compliance: Mapping[tuple[str, str], ComplianceVerdict] | None = None,
                          *, return_allocation: bool = False):
    snap = snapshot
    req = snap.request
    cls = taxonomy.classify(req.question)
    q = resolve_question(req.question, req.case_id, req.as_of)
    flags: list[str] = [f"family:{cls.family}", f"tier:{cls.tier}"]
    if cls.escalation:
        flags.append(f"escalation:{cls.escalation}")
    eligible = {s.scope_id: s for s in snap.eligible_scopes}
    ads = {a.ad_id: a for a in snap.campaign_ads}

    # -- caps, signed terms and placement rules (in-force rows only) ---------------------------------------
    deliveries = sorted((d for d in snap.deliveries if d.scope_id in eligible),
                        key=lambda d: (id_key(d.scope_id), id_key(d.ad_id), id_key(d.delivery_id)))
    caps, rules, contribution = {}, {}, {}
    for d in deliveries:
        key = (d.scope_id, d.ad_id)
        o = snap.qualifying_outcomes.get(d.delivery_id)
        cap = ad_cap(snap.effective_limits.get(key), d.spend_usd, o.count if o else None, req.as_of)
        caps[key] = cap
        flags.extend(cap.flags)
        pr = placement_rules(cap)
        if pr is not None:
            rules[key] = pr
        if cap.terms is not None and cap.terms.contribution_usd is not None:
            contribution[key] = cap.terms.contribution_usd

    # -- metric facts: one per delivery on an eligible scope, sorted by (scope_id, ad_id) -------------------
    metrics = []
    for d in deliveries:
        key = (d.scope_id, d.ad_id)
        unit = unit_value(req, d.ad_id, q.per_ad_contribution, contribution.get(key))
        fact, f_flags = metric_fact(req, d, snap.qualifying_outcomes.get(d.delivery_id), snap.secondary.get(d.delivery_id),
                                    unit=unit, worst_case=q.worst_case)
        metrics.append(fact)
        flags.extend(f_flags)
    metrics_t = tuple(metrics)

    # -- compliance: question-level cues apply to every placement; supplied verdicts override ---------------
    verdicts: dict[tuple[str, str], ComplianceVerdict] = {}
    q_cues = (*q.required_cues, *q.excluded_creative) + ((f"crop_top_pct {q.crop_top_pct}",) if q.crop_top_pct else ())
    for d in deliveries:
        key = (d.scope_id, d.ad_id)
        if key in rules or q_cues:
            base = rules.get(key) or PlacementRuleSet(scope_id=d.scope_id, ad_id=d.ad_id, limit_id=(
                snap.effective_limits[key].limit_id if key in snap.effective_limits else "ad-limit_0"))
            if d.ad_id in ads:
                verdicts[key] = deterministic_compliance(base, ads[d.ad_id], snap.segments.get(d.delivery_id, ()), q_cues)
    for key, v in (compliance or {}).items():
        verdicts[key] = v
    tier = cls.tier
    if tier != "C" and any(v.unverified for v in verdicts.values()):
        tier = "C"   # data-driven escalation: in-force placement rules need media judgement
        flags.append(f"escalation:{cls.tier}->C placement rules require creative verification")
        flags[1] = "tier:C"

    # -- allocation -----------------------------------------------------------------------------------------
    inp = AllocationInputs(request=req, metrics=metrics_t, scopes=eligible, caps=caps, q=q, family=cls.family,
                           modifiers=cls.modifiers, ads=ads, rules=rules, compliance=verdicts,
                           contribution_override=contribution)
    result: AllocationResult = allocate(inp)
    flags.append(f"solver:{result.solver}")
    flags.extend(result.flags)
    if q.zero_count_gate_ad is not None:
        gated = any(m.ad_id == q.zero_count_gate_ad and m.qualifying_outcomes == 0 and m.primary_status in ("confirmed", "unavailable")
                    for m in metrics_t)
        flags.append(f"zero_count_gate:{q.zero_count_gate_ad}:{'open' if gated else 'closed'}")
    for key, reason in sorted(result.excluded.items(), key=lambda kv: (id_key(kv[0][0]), id_key(kv[0][1]))):
        flags.append(f"excluded:{key[0]}/{key[1]}:{reason}")
    rollout = tuple(result.lines)

    # -- comparisons, test feasibility, peers ----------------------------------------------------------------
    comparisons = aggregate_comparisons(snap, q.per_ad_contribution)
    available = Decimal(req.budget_int - sum(line.amount_usd for line in rollout))
    terms = [(c.limit.limit_id, c.terms) for k, c in caps.items() if c.terms is not None and c.limit is not None]
    quotes = experiment_quotes(q, terms, available)
    quote = choose_quote(quotes)
    peers = peer_comparability(snap)

    # -- citations & numeric facts ---------------------------------------------------------------------------
    mandatory = mandatory_citations(snap, metrics_t, rollout, comparisons)
    supporting = supporting_citations(snap, metrics_t, comparisons, peers, q.reference_delivery, mandatory)
    facts: dict[str, str] = {"budget_usd": str(req.budget_int), "unallocated_usd": str(result.unallocated),
                             "secondary_limit_pct": str(req.secondary_limit_pct)}
    for m in metrics_t:
        p = f"{m.scope_id}/{m.ad_id}"
        facts[f"{p}.spend_usd"] = str(m.spend_usd)
        if m.qualifying_outcomes is not None:
            facts[f"{p}.qualifying_outcomes"] = str(m.qualifying_outcomes)
        if isinstance(m.primary_value, Decimal):
            facts[f"{p}.primary"] = str(round_cents(m.primary_value))
        elif m.primary_value is not None:
            facts[f"{p}.primary"] = str(m.primary_value)
        if m.secondary_value is not None:
            facts[f"{p}.secondary_pct"] = str(round_cents(m.secondary_value))
        if m.secondary_numerator is not None:
            facts[f"{p}.secondary_counts"] = f"{m.secondary_numerator}/{m.secondary_denominator}"
    for line in rollout:
        facts[f"alloc.{line.scope_id}/{line.ad_id}"] = str(line.amount_usd)
    for k, c in caps.items():
        if c.cap_usd is not None:
            facts[f"cap.{k[0]}/{k[1]}"] = str(c.cap_usd)
    for s in snap.eligible_scopes:
        if s.max_spend_usd is not None:
            facts[f"scope_cap.{s.scope_id}"] = str(s.max_spend_usd)
    if quote is not None and quote.estimated_cost_usd is not None:
        facts["test.estimated_cost_usd"] = str(quote.estimated_cost_usd)
        facts["test.available_for_test_usd"] = str(quote.available_for_test_usd)
    allowed = frozenset((*mandatory, *supporting, *(a for a in ads), *(s.scope_id for s in snap.ineligible_scopes),
                         *(d.delivery_id for d in snap.deliveries)))

    bundle = EvidenceBundle(
        request=req, case_id=req.case_id,
        triage=Triage(family=cls.family, tier=tier, modifiers=cls.modifiers, params=tuple(q.extraction.params),
                      unresolved_sentences=tuple(q.extraction.residual)),
        eligible_scope_ids=tuple(eligible), ineligible_scope_ids=tuple(s.scope_id for s in snap.ineligible_scopes),
        metrics=metrics_t, limits=tuple(x for x in (resolved_limit(c) for c in caps.values()) if x is not None),
        candidates=tuple(result.candidates), rollout=rollout, unallocated_usd=result.unallocated,
        test_quote=quote, test_options=quotes, comparisons=comparisons, placement_rules=tuple(rules.values()),
        compliance=tuple(verdicts.values()), peer_benchmarks=peers,
        segments=tuple(sorted({s.segment_report_id for rows in snap.segments.values() for s in rows}, key=id_key)),
        media=tuple(media_facts or ()), mandatory_citations=mandatory, supporting_citations=supporting,
        allowed_ids=allowed, facts=facts, flags=tuple(dict.fromkeys(flags)))
    return (bundle, result) if return_allocation else bundle

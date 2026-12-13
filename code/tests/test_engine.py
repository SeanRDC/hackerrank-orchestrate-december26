"""Deterministic engine: golden 37/37 regression, 500-case invariant sweep, and targeted family/edge tests."""
from __future__ import annotations

import json
from collections import Counter
from datetime import date
from decimal import Decimal

import pytest

from data.loaders import load_briefs, load_requests
from data.repository import Repository
from engine import taxonomy
from engine.bundle import build_evidence_bundle
from engine.limits import ad_cap
from engine.metrics import is_fundable, metric_fact, required_window_days, to_decision_metric
from engine.params import coverage, extract, resolve_question
from schemas.inputs import AdLimit, Delivery, MarketingRequest, OutcomeReport, SecondaryReport
from schemas.output import Allocation, ScopeRef
from tests.conftest import DATASET, read_dataset_csv

WORKED = {r["case_id"]: r for r in read_dataset_csv("sample_output.csv")}


@pytest.fixture(scope="module")
def built():
    briefs = load_briefs(DATASET / "campaign_briefs")
    samples = load_requests(DATASET / "sample_marketing_requests.csv")
    scored = load_requests(DATASET / "marketing_requests.csv")
    out = {}
    with Repository(DATASET) as repo:
        for r in samples + scored:
            snap = repo.case_snapshot(r, briefs[r.campaign_id])
            bundle, result = build_evidence_bundle(snap, return_allocation=True)
            out[r.case_id] = (snap, bundle, result)
    return {"samples": [r.case_id for r in samples], "scored": [r.case_id for r in scored], "b": out}


# ------------------------------------------------------------------------------------ golden 37/37
def test_golden_decision_metrics_all_270_entries(built) -> None:
    entries = 0
    for cid in built["samples"]:
        _, b, _ = built["b"][cid]
        got = {(m.scope_id, m.ad_id): to_decision_metric(m).model_dump(mode="json") for m in b.metrics}
        exp = json.loads(WORKED[cid]["decision_metrics_json"])
        assert len(got) == len(exp), cid
        for e in exp:
            g = got[(e["scope"]["scope_id"], e["ad_variant_id"])]
            for k in ("spend_usd", "qualifying_outcomes"):
                if k in e:
                    assert g[k] == e[k], (cid, k)
            for side in ("primary", "secondary"):
                for k, v in e[side].items():
                    assert g[side][k] == v, (cid, e["ad_variant_id"], side, k)
            entries += 1
    assert entries == 270


def test_golden_allocations_and_unallocated(built) -> None:
    for cid in built["samples"]:
        _, b, _ = built["b"][cid]
        exp = sorted((a["scope"]["scope_id"], a["ad_variant_id"], a["allocation_usd"])
                     for a in json.loads(WORKED[cid]["allocations_json"]))
        assert sorted((x.scope_id, x.ad_id, x.amount_usd) for x in b.rollout) == exp, cid
        assert str(b.unallocated_usd) == WORKED[cid]["unallocated_budget_usd"], cid


def test_golden_citation_recall(built) -> None:
    cited = hit = 0
    for cid in built["samples"]:
        _, b, _ = built["b"][cid]
        refs = {e["source_id"] for e in json.loads(WORKED[cid]["evidence_refs_json"])}
        ours = set(b.mandatory_citations) | set(b.supporting_citations)
        cited, hit = cited + len(refs), hit + len(refs & ours)
        assert set(b.mandatory_citations) <= b.allowed_ids
    recall = hit / cited
    assert cited == 752 and recall >= 0.95, f"citation recall {recall:.4f}"
    assert hit == 731   # 97.21 %: misses are 14 ads, 4 video segments, 3 deliveries cited for creative claims


# ---------------------------------------------------------------------------------- 500-case sweep
def test_scored_sweep_invariants(built) -> None:
    solvers = Counter()
    for cid in built["scored"]:
        snap, b, res = built["b"][cid]
        req = snap.request
        solvers[res.solver] += 1
        eligible = {s.scope_id: s for s in snap.eligible_scopes}
        ads = {a.ad_id: a for a in snap.campaign_ads}
        assert sum(x.amount_usd for x in b.rollout) + b.unallocated_usd == req.budget_int
        assert b.unallocated_usd >= 0
        assert len(b.metrics) == sum(d.scope_id in eligible for d in snap.deliveries)
        assert [(m.scope_id, m.ad_id) for m in b.metrics] == sorted(
            [(m.scope_id, m.ad_id) for m in b.metrics], key=lambda k: (int(k[0][6:]), int(k[1][3:])))
        metric = {(m.scope_id, m.ad_id): m for m in b.metrics}
        per_scope = Counter()
        for line in b.rollout:
            key = (line.scope_id, line.ad_id)
            assert line.scope_id in eligible and line.ad_id in ads and ads[line.ad_id].ad_source == "campaign"
            assert ads[line.ad_id].campaign_id == req.campaign_id
            Allocation(ad_variant_id=line.ad_id, scope=ScopeRef(scope_id=line.scope_id), allocation_usd=line.amount_usd)
            per_scope[line.scope_id] += line.amount_usd
            cap = snap.effective_limits.get(key)
            if cap is not None and cap.max_spend_usd is not None:
                assert line.amount_usd <= cap.max_spend_usd, (cid, key)
            if res.solver != "booking_options":
                assert is_fundable(metric[key]), (cid, key)
        for sid, total in per_scope.items():
            if eligible[sid].max_spend_usd is not None:
                assert total <= eligible[sid].max_spend_usd, (cid, sid)
        if res.solver in ("block", "reservation"):
            assert len(b.rollout) <= 1
        for m in b.metrics:
            to_decision_metric(m)              # every entry satisfies the output contract
        for p in b.peer_benchmarks:
            assert all(m.delivery_id != p.delivery_id for m in b.metrics)
    assert solvers == Counter({"greedy": 478, "block": 10, "reservation": 10, "booking_options": 2})


def test_params_regex_coverage_zero_residual(built) -> None:
    qx = [extract(built["b"][c][0].request.question, "question", c, built["b"][c][0].request.as_of) for c in built["scored"]]
    reasons = {}
    for cid in built["samples"] + built["scored"]:
        snap = built["b"][cid][0]
        for hist in snap.limit_history.values():
            for x in hist:
                reasons[x.limit_id] = extract(x.reason, "ad_limit_reason", x.limit_id, snap.as_of)
    qc, rc = coverage(qx), coverage(reasons.values())
    assert qc["texts"] == 500 and rc["texts"] == 608
    assert qc["residual"] == 0 and rc["residual"] == 0, (qc, rc)
    assert rc["recognized"] == rc["sentences"] == 1224
    for e in [*qx, *reasons.values()]:
        for p in e.params:
            assert p.span and p.template_id.endswith("@params-v1")


def test_taxonomy_counts_and_escalations(built) -> None:
    base = Counter(taxonomy.classify(built["b"][c][0].request.question).tier for c in built["scored"])
    assert base == Counter({"A": 246, "B": 163, "C": 91})
    fam = Counter(taxonomy.classify(built["b"][c][0].request.question).family for c in built["scored"])
    assert len(fam) == 18 and sum(fam.values()) == 500
    assert taxonomy.classify("Use the clip and give the timestamp").escalation == "A->C timestamp/footage demand"
    assert taxonomy.classify("Check the Spanish language copy").tier == "B"
    escalated = [c for c in built["scored"] if any(f.startswith("escalation:A->C placement") or
                                                   f.startswith("escalation:B->C placement") for f in built["b"][c][1].flags)]
    assert "case_162" in escalated and "case_237" in escalated


# -------------------------------------------------------------------------------- family solvers
def _alloc(built, cid):
    return sorted((x.scope_id, x.ad_id, x.amount_usd) for x in built["b"][cid][1].rollout), built["b"][cid][1].unallocated_usd


@pytest.mark.parametrize("cid,lines,unalloc", [
    ("case_54", [("scope_336", "ad_41", 150)], 10),                                   # block: 11 vs 7 projected
    ("case_59", [("scope_340", "ad_101", 135)], 0),                                   # reservation: net 46.65 vs 26
    ("case_470", [], 135),                                                            # reservation: both nets < 0
    ("case_36", [("scope_1379", "ad_09", 125)], 0),                                   # per-ad signed contribution
    ("case_82", [("scope_1381", "ad_135", 72), ("scope_1382", "ad_136", 38)], 15),    # shared cap $110 in force
    ("case_43", [("scope_333", "ad_41", 160)], 0),                                    # n >= 9 threshold
    ("case_55", [("scope_338", "ad_47", 60)], 60),                                    # zero-count ad unfundable
    ("case_76", [("scope_353", "ad_23", 135)], 0),                                    # >= 88% floor
    ("case_429", [], 140),                                                            # both fail the floor
    ("case_50", [("scope_287", "ad_01", 47), ("scope_288", "ad_05", 68)], 51),        # priced test rollout
    ("case_293", [("scope_291", "ad_13", 60), ("scope_292", "ad_12", 60)], 0),        # booking options, combined 10 %
    ("case_442", [("scope_293", "ad_13", 42), ("scope_294", "ad_12", 58)], 20),       # + 12 % per-market cap → bundle
    ("case_642", [("scope_1462", "ad_191", 140)], 0),                                 # worst case 2 % passes
    ("case_643", [], 140),                                                            # worst case 3 % fails
])
def test_family_solvers(built, cid, lines, unalloc) -> None:
    assert _alloc(built, cid) == (sorted(lines), unalloc)


def test_zero_count_gate_and_measurement_reconciliation(built) -> None:
    b55 = built["b"]["case_55"][1]
    assert "zero_count_gate:ad_46:open" in b55.flags
    m = next(x for x in b55.metrics if x.ad_id == "ad_46")
    assert m.qualifying_outcomes == 0 and m.primary_status == "unavailable" and m.primary_value is None
    b164 = built["b"]["case_164"][1]
    m923 = next(x for x in b164.metrics if x.delivery_id == "delivery_923")
    assert m923.qualifying_outcomes == 23 and m923.outcome_report_id == "outcome-report_1879"


def test_priced_test_cost_and_deadline_math(built) -> None:
    q50 = built["b"]["case_50"][1].test_quote
    assert (q50.estimated_cost_usd, q50.available_for_test_usd, q50.fits_budget) == (Decimal(50), Decimal(51), True)
    assert (q50.result_date, q50.fits_deadline, q50.fits_sample) == (date(2026, 1, 31), True, True)
    q138 = built["b"]["case_138"][1].test_quote                     # exact boundary on both axes
    assert (q138.estimated_cost_usd, q138.available_for_test_usd, q138.result_date) == (Decimal(46), Decimal(46), date(2026, 12, 13))
    assert q138.fits_budget and q138.fits_deadline
    b433 = built["b"]["case_433"][1]
    assert {o.label for o in b433.test_options} == {"standard", "accelerated"}
    std = next(o for o in b433.test_options if o.label == "standard")
    assert std.result_date == date(2026, 2, 26) and std.fits_deadline is False     # 2 delivery + 2 review days
    assert b433.test_quote.label == "accelerated" and b433.test_quote.fits_deadline is True
    q636 = built["b"]["case_636"][1].test_quote
    assert (q636.estimated_cost_usd, q636.available_for_test_usd, q636.fits_budget) == (Decimal(50), Decimal(60), True)
    q637 = built["b"]["case_637"][1].test_quote
    assert (q637.available_for_test_usd, q637.fits_budget) == (Decimal(30), False)


def test_pooled_two_delivery_arms(built) -> None:
    pooled = [(cid, c) for cid in built["samples"] + built["scored"] for c in built["b"][cid][1].comparisons if c.pooled]
    assert pooled
    for cid, c in pooled:
        snap = built["b"][cid][0]
        spend = {d.delivery_id: d.spend_usd for d in snap.deliveries}
        for arm in c.arms:
            assert arm.spend_usd == sum(spend[d] for d in arm.delivery_ids)
            if arm.pooled and arm.settled:
                assert arm.qualifying_outcomes == sum(snap.qualifying_outcomes[d].count for d in arm.delivery_ids)
                assert arm.secondary_denominator == sum(snap.secondary[d].denominator for d in arm.delivery_ids)
            if not arm.settled:
                assert arm.primary_value is None or arm.secondary_value is None


def test_peer_comparability_mismatches(built) -> None:
    verdicts = [p for cid in built["scored"] for p in built["b"][cid][1].peer_benchmarks]
    assert verdicts and any(not p.comparable for p in verdicts)
    reasons = Counter(m.split(":")[0] for p in verdicts for m in p.mismatches)
    assert {"success_event", "audience", "market"} <= set(reasons)


# --------------------------------------------------------------------------------- unit edge cases
REQ = dict(case_id="case_1", campaign_id="campaign_1", question="q", as_of="2026-01-10", decision_deadline="2026-01-12",
           budget_usd="100", objective="cost_per_outcome", success_event="e", secondary_metric="seven_day_uninstall_rate",
           secondary_operator="<=", secondary_limit_pct="10")
DEL = Delivery(delivery_id="delivery_1", scope_id="scope_1", delivery_date="2026-01-01", impressions=1, clicks=1,
               spend_usd="82", ad_id="ad_1")


def _out(count, settles=None):
    return OutcomeReport(report_id="outcome-report_1", delivery_id="delivery_1", event="e", stage="outcome", count=count,
                         reported_on="2026-01-05", settles_on=settles)


def _sec(num, den, window=7, settles=None):
    return SecondaryReport(report_id="secondary-report_1", delivery_id="delivery_1", metric="seven_day_uninstall_rate",
                           numerator=num, denominator=den, window_days=window, reported_on="2026-01-06", settles_on=settles)


def test_round_half_even_and_state_table() -> None:
    req = MarketingRequest(**REQ)
    f, _ = metric_fact(req, DEL, _out(16), _sec(1, 8), unit=Decimal(0))
    dm = to_decision_metric(f)
    assert dm.primary.value == 5.12 and dm.secondary.value == 12.5 and dm.secondary.meets_limit is False   # 5.125 → 5.12
    pend, _ = metric_fact(req, DEL, _out(None, "2026-01-14"), _sec(1, 25), unit=Decimal(0))
    assert (pend.primary_status, pend.primary_value, pend.qualifying_outcomes) == ("pending", None, None)
    assert pend.secondary_status == "confirmed" and pend.meets_limit is True and not is_fundable(pend)
    zero, flags = metric_fact(req, DEL, _out(0), _sec(0, 10), unit=Decimal(0))
    assert zero.primary_status == "unavailable" and zero.qualifying_outcomes == 0 and zero.secondary_value == 0
    assert to_decision_metric(zero).secondary.value == 0.0 and not is_fundable(zero)
    partial, _ = metric_fact(req, DEL, _out(10), _sec(1, 25, window=3), unit=Decimal(0))
    assert partial.secondary_status == "partial_window" and partial.meets_limit is None and not is_fundable(partial)
    assert required_window_days("seven_day_uninstall_rate") == 7 and required_window_days("substitution_rate") is None
    none_sec, _ = metric_fact(req, DEL, _out(10), None, unit=Decimal(0))
    assert none_sec.secondary_status == "unavailable" and none_sec.meets_limit is None
    floor = MarketingRequest(**{**REQ, "secondary_operator": ">=", "secondary_limit_pct": "94"})
    eq, _ = metric_fact(floor, DEL, _out(10), _sec(47, 50), unit=Decimal(0))
    assert eq.meets_limit is True                                       # equality passes a floor


def test_remaining_capacity_closed_vs_positive() -> None:
    base = dict(limit_id="ad-limit_1", scope_id="scope_1", ad_id="ad_1", effective_on="2026-01-01",
                reported_on="2026-01-01", reason="Current approved ceiling for this delivery line.")
    closed = ad_cap(AdLimit(**base, max_spend_usd=0, remaining_capacity=0), Decimal(82), 16, date(2026, 1, 10))
    assert closed.cap_usd == 0 and any("closed" in f for f in closed.flags)
    loose = ad_cap(AdLimit(**base, max_spend_usd=55, remaining_capacity=12), Decimal(72), 8, date(2026, 1, 10))
    assert loose.cap_usd == 55 and not loose.units_binding               # 12 × $9 = $108 > $55
    tight = ad_cap(AdLimit(**base, max_spend_usd=200, remaining_capacity=3), Decimal(72), 8, date(2026, 1, 10))
    assert tight.cap_usd == 27 and tight.units_binding                  # floor(3 × 9) = 27, flagged


def test_shared_cap_and_contribution_respect_as_of() -> None:
    q = ("The shared cap covers ad_1 and ad_2 together. The shared cap published and effective on 2026-01-05 was $80. "
         "The shared cap published and effective on 2026-01-20 is $40. The signed contribution terms published and "
         "effective on 2026-01-25 are $9 per qualifying unit for ad_1 and $7 for ad_2.")
    p = resolve_question(q, "case_1", date(2026, 1, 10))
    assert p.shared_cap_usd == Decimal(80) and p.shared_cap_param.span.endswith("$80")
    assert p.per_ad_contribution == {}                                    # effective after as_of → not in force
    p2 = resolve_question(q, "case_1", date(2026, 1, 30))
    assert p2.shared_cap_usd == Decimal(40) and p2.per_ad_contribution == {"ad_1": Decimal(9), "ad_2": Decimal(7)}

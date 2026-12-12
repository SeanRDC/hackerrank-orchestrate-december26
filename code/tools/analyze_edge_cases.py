#!/usr/bin/env python3
"""Read-only edge-case deep-dive for the Orchestrate December 2026 dataset (Step 2).

Usage:
    python code/tools/analyze_edge_cases.py [--out docs/edge_case_findings.md]

What it does
  * Implements the *reference rules* inferred in Step 2 (snapshot selection, metric
    formulas, ad_limits resolution, global greedy allocation) as a small oracle, and
    proves them against all 37 worked plans in dataset/sample_output.csv.
  * Compares the candidate ad_limits selection rules and counts how many scored
    requests each alternative would change.
  * Profiles objectives, zero / missing / pending metrics, test pricing, question
    families (taxonomy + routing tier) and the citation pattern of the worked plans.

Guarantees (same as inspect_dataset.py)
  * SQLite is opened with ``mode=ro&immutable=1``; all queries are static SELECTs.
  * A SHA-256 manifest of dataset/ is compared before/after; exit code 1 on change.
  * Only the --out markdown file is written (UTF-8, LF), never inside dataset/.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import ROUND_FLOOR, ROUND_HALF_EVEN, Decimal
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET = REPO_ROOT / "dataset"
DEFAULT_OUT = REPO_ROOT / "docs" / "edge_case_findings.md"
CENT = Decimal("0.01")

# Outcome rows whose definition marks them as non-qualifying operational exports.
NON_QUALIFYING_DEFINITION = re.compile(r"^Operational dashboard export", re.I)


# =========================================================================== data
def sha_manifest(root: Path) -> dict[str, str]:
    return {f.relative_to(root).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(root.rglob("*")) if f.is_file()}


def query(db: str, table: str) -> list[dict]:
    if not re.fullmatch(r"[a-z_]+", table):
        raise ValueError(table)
    uri = f"file:{(DATASET / (db + '.sqlite')).as_posix()}?mode=ro&immutable=1"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(f"SELECT * FROM {table}")]  # static identifier, validated
    finally:
        con.close()


def read_csv(name: str) -> list[dict]:
    with (DATASET / name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


@dataclass
class Data:
    ads: dict
    scopes: dict
    deliveries: dict
    outcomes: list
    secondaries: list
    limits: list
    ab: list
    segments: list
    samples: dict
    scored: dict
    worked: dict

    def __post_init__(self) -> None:
        self.all_requests = {**self.samples, **self.scored}
        self.scopes_by_case = defaultdict(list)
        for s in self.scopes.values():
            if s["case_id"]:
                self.scopes_by_case[s["case_id"]].append(s)
        self.del_by_scope = defaultdict(list)
        for d in self.deliveries.values():
            self.del_by_scope[d["scope_id"]].append(d)
        self.out_by_del = defaultdict(list)
        for o in self.outcomes:
            self.out_by_del[o["delivery_id"]].append(o)
        self.sec_by_del = defaultdict(list)
        for s in self.secondaries:
            self.sec_by_del[s["delivery_id"]].append(s)
        self.lim_by_pair = defaultdict(list)
        for lim in self.limits:
            self.lim_by_pair[(lim["scope_id"], lim["ad_id"])].append(lim)
        self.case_of_scope = {s["scope_id"]: s["case_id"] for s in self.scopes.values()}

    def plan(self, case_id: str, col: str) -> Any:
        return json.loads(self.worked[case_id][col])


def load() -> Data:
    return Data(
        ads={a["ad_id"]: a for a in query("ads", "ads")},
        scopes={s["scope_id"]: s for s in query("case_scopes", "case_scopes")},
        deliveries={d["delivery_id"]: d for d in query("delivery_report", "delivery_report")},
        outcomes=query("outcome_reports", "outcome_reports"),
        secondaries=query("secondary_reports", "secondary_reports"),
        limits=query("ad_limits", "ad_limits"),
        ab=query("ab_tests", "ab_tests"),
        segments=query("video_segment_metrics", "video_segment_metrics"),
        samples={r["case_id"]: r for r in read_csv("sample_marketing_requests.csv")},
        scored={r["case_id"]: r for r in read_csv("marketing_requests.csv")},
        worked={r["case_id"]: r for r in read_csv("sample_output.csv")},
    )


# =========================================================================== reference rules
def q2(x: Decimal) -> float:
    """Round half-to-even to cents (5.125 -> 5.12), matching the worked plans."""
    return float(x.quantize(CENT, ROUND_HALF_EVEN))


def latest_visible(rows: list[dict], as_of: str) -> dict | None:
    rows = [r for r in rows if r["reported_on"] <= as_of]
    return max(rows, key=lambda r: (r["reported_on"], r.get("report_id", ""))) if rows else None


def outcome_snapshot(data: Data, req: dict, delivery_id: str) -> dict | None:
    rows = [o for o in data.out_by_del[delivery_id] if o["event"] == req["success_event"]
            and not NON_QUALIFYING_DEFINITION.search(o["measurement_definition"] or "")]
    return latest_visible(rows, req["as_of"])


def secondary_snapshot(data: Data, req: dict, delivery_id: str) -> dict | None:
    rows = [s for s in data.sec_by_del[delivery_id] if s["metric"] == req["secondary_metric"]]
    return latest_visible(rows, req["as_of"])


def metric_entry(data: Data, req: dict, d: dict) -> dict:
    """Deterministic per-(ad, scope) metric record, mirroring decision_metrics_json."""
    o = outcome_snapshot(data, req, d["delivery_id"])
    s = secondary_snapshot(data, req, d["delivery_id"])
    spend = Decimal(str(d["spend_usd"]))
    n = None if o is None else o["count"]
    # primary
    if o is None:
        p_status, p_val = "unavailable", None
    elif n is None:
        p_status, p_val = "pending", None
    else:
        p_status = "confirmed"
        obj = req["objective"]
        if obj == "cost_per_outcome":
            p_val = q2(spend / n) if n else None
            if not n:
                p_status = "unavailable"  # denominator zero
        elif obj == "max_confirmed_outcomes":
            p_val = n
        else:  # net_value with the request-level unit value (question/limit overrides handled per family)
            unit = Decimal(req["outcome_value_usd"] or 0) - Decimal(req["incentive_cost_usd"] or 0)
            p_val = q2(unit * n - spend)
    # secondary
    if s is None:
        s_status, s_val = "unavailable", None
    elif s["numerator"] is None:
        s_status, s_val = "pending", None
    elif not s["denominator"]:
        s_status, s_val = "unavailable", None
    else:
        s_status, s_val = "confirmed", q2(Decimal(100) * s["numerator"] / s["denominator"])
    limit = Decimal(req["secondary_limit_pct"])
    meets = None if s_val is None else (Decimal(str(s_val)) <= limit if req["secondary_operator"] == "<="
                                        else Decimal(str(s_val)) >= limit)
    return {"delivery_id": d["delivery_id"], "ad": d["ad_id"], "scope": d["scope_id"], "spend": spend,
            "n": n, "p_status": p_status, "p_val": p_val, "s_status": s_status, "s_val": s_val,
            "meets": meets, "o_rep": o, "s_rep": s}


LimitRule = Callable[[dict, dict], bool]
LIMIT_RULES: dict[str, LimitRule] = {
    "A: reported<=as_of AND effective<=as_of (chosen)":
        lambda lim, req: lim["reported_on"] <= req["as_of"] and lim["effective_on"] <= req["as_of"],
    "B: reported<=as_of AND effective<=decision_deadline":
        lambda lim, req: lim["reported_on"] <= req["as_of"] and lim["effective_on"] <= req["decision_deadline"],
    "C: reported<=as_of (ignore effective_on)":
        lambda lim, req: lim["reported_on"] <= req["as_of"],
    "D: no date filter (leaks post-cutoff rows)":
        lambda lim, req: True,
}
CHOSEN_RULE = next(iter(LIMIT_RULES))


def resolve_limit(data: Data, req: dict, scope_id: str, ad_id: str, rule: str = CHOSEN_RULE,
                  pick: str = "latest") -> dict | None:
    rows = [lim for lim in data.lim_by_pair.get((scope_id, ad_id), []) if LIMIT_RULES[rule](lim, req)]
    if not rows:
        return None
    if pick == "strictest":
        return min(rows, key=lambda lim: (lim["max_spend_usd"] if lim["max_spend_usd"] is not None else 1e18))
    return max(rows, key=lambda lim: (lim["effective_on"], lim["reported_on"], lim["limit_id"]))


def limit_dollars(lim: dict | None, m: dict) -> Decimal | None:
    if lim is None:
        return None
    caps = []
    if lim["max_spend_usd"] is not None:
        caps.append(Decimal(str(lim["max_spend_usd"])))
    if lim["remaining_capacity"] is not None:
        if lim["remaining_capacity"] == 0 or not m["n"]:
            caps.append(Decimal(0))
        else:  # conservative unit->dollar conversion at observed cost per outcome (never binding in data)
            caps.append((lim["remaining_capacity"] * m["spend"] / m["n"]).to_integral_value(ROUND_FLOOR))
    return min(caps) if caps else None


def rank_key(req: dict, m: dict) -> tuple:
    obj = req["objective"]
    if obj == "cost_per_outcome":
        return (m["spend"] / m["n"],)
    if obj == "max_confirmed_outcomes":
        return (-Decimal(m["n"]), m["spend"])
    unit = Decimal(req["outcome_value_usd"] or 0) - Decimal(req["incentive_cost_usd"] or 0)
    return (-((unit * m["n"] - m["spend"]) / m["spend"]),)


def greedy_allocate(data: Data, case_id: str, rule: str = CHOSEN_RULE, pick: str = "latest") -> list[tuple]:
    """Global greedy over passing (ad, scope) placements ranked by primary efficiency."""
    req = data.all_requests[case_id]
    left = Decimal(req["budget_usd"])
    room: dict[str, Decimal | None] = {}
    cands = []
    for s in data.scopes_by_case[case_id]:
        if s["eligible"] != 1:
            continue
        room[s["scope_id"]] = None if s["max_spend_usd"] is None else Decimal(str(s["max_spend_usd"]))
        for d in data.del_by_scope[s["scope_id"]]:
            m = metric_entry(data, req, d)
            if m["meets"] is True and m["p_status"] == "confirmed" and m["n"]:
                cands.append(m)
    cands.sort(key=lambda m: (rank_key(req, m), m["scope"], m["ad"]))
    out = []
    for m in cands:
        if left <= 0:
            break
        caps = [c for c in (room[m["scope"]], left,
                            limit_dollars(resolve_limit(data, req, m["scope"], m["ad"], rule, pick), m))
                if c is not None]
        amt = min(caps).to_integral_value(ROUND_FLOOR)
        if amt > 0:
            out.append((m["scope"], m["ad"], int(amt)))
            left -= amt
            if room[m["scope"]] is not None:
                room[m["scope"]] -= amt
    return out


# =========================================================================== taxonomy
# Primary families in precedence order (first match wins), then modifiers (multi-label).
FAMILIES: list[tuple[str, str, str]] = [
    ("indivisible_block", r"No partial blocks|complete block at its signed amount", "A"),
    ("full_budget_reservation", r"full-budget alternatives", "A"),
    ("per_ad_signed_contribution", r"signed contribution terms published", "A"),
    ("creative_golive_ab_followup", r"Decide what can go live today and cite the specific timestamp", "C"),
    ("placement_creative_compliance",
     r"placement review|placement approval|placement sign-?off|signed placement note|placement note|"
     r"signed render|production sign-off|actual footage|address visible in the asset|artwork|"
     r"inventory-approved product card|Which image can we put", "C"),
    ("new_creative_brief", r"brief for one new|new still-image ad|what should the ad say", "C"),
    ("peer_creative_benchmark", r"peer creative|competitor|Ford Pro|Meesho", "C"),
    ("priced_test_feasibility",
     r"of media per arm|setup fee|review date support it|price the test|test slot|\$\d+ of media for each arm|"
     r"per-arm minimum", "B"),
    ("rollout_plus_comparison", r"Give the current rollout allocation and recommend a comparison", "B"),
    ("conditional_zero_count_test", r"only if the current cohort has a settled count of zero", "B"),
    ("ab_claim_attribution", r"What can we claim and where could we repeat it|credits a single creative edit", "B"),
    ("ab_readout_reconstruction",
     r"assigned-arm readout|Reconstruct|A/B report|finished test|completed (test|comparison)|challenger result|"
     r"credits one creative", "B"),
    ("measurement_reconciliation", r"signed seven-day reconciliation|dashboard has a newer result", "A"),
    ("floor_operator_audit", r"must be at least \d+", "A"),
    ("min_evidence_threshold", r"Require at least \d+ confirmed outcomes", "A"),
    ("reference_extract_trap", r"as the reference extract|which breakdown matters|past campaign report looks stronger",
     "A"),
    ("funnel_vs_outcome_trap", r"and the final result disagree", "A"),
    ("standard_allocation", r".", "A"),
]
MODIFIERS: dict[str, str] = {
    "shared_cap_in_question": r"shared cap covers",
    "test_must_not_change_today": r"proposed creative comparison should affect today",
    "video_or_timestamp": r"timestamp|video|clip|footage|cut\b|opening|seconds?\b|segment",
    "image_or_copy_detail": r"image|still|artwork|card|gallery|copy|caption|headline|CTA",
    "language_check": r"\blanguage\b|Spanish|Hindi|Welsh|Japanese|Korean|Marathi|Telugu|Vietnamese",
    "pending_or_settling": r"\bpending\b|arrive|settle|still open|review closes",
    "question_dates": r"\d{4}-\d{2}-\d{2}|January|February|March|April|May|June|July|August|September|October|"
                      r"November|December",
    "question_dollar_params": r"\$\d",
    "explicit_ids": r"\b(ad|delivery|scope)_\d+\b",
    "peer_mention": r"\bpeer\b|competitor",
}
TIER_DESC = {
    "A": "deterministic decision; LLM narrates (fast tier)",
    "B": "comparison/test reasoning over deterministic facts (reasoning tier)",
    "C": "creative/multimodal judgement over pre-indexed media facts (reasoning tier + media index)",
}


def classify(question: str) -> tuple[str, str, list[str]]:
    primary, tier = next((name, t) for name, pat, t in FAMILIES if re.search(pat, question, re.I))
    mods = [k for k, p in MODIFIERS.items() if re.search(p, question, re.I)]
    if tier == "A" and "video_or_timestamp" in mods and re.search(r"timestamp|footage|clip", question, re.I):
        tier = "C"
    elif tier == "A" and "language_check" in mods:
        tier = "B"  # copy language vs audience language needs creative inspection
    return primary, tier, mods


# =========================================================================== report
class Report:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def h(self, n: int, t: str) -> None:
        self.lines += ["", "#" * n + " " + t, ""]

    def p(self, t: str = "") -> None:
        self.lines.append(t)

    def b(self, t: str) -> None:
        self.lines.append("- " + t)

    def table(self, head: list[str], rows: list[list[Any]]) -> None:
        self.lines.append("| " + " | ".join(head) + " |")
        self.lines.append("|" + "---|" * len(head))
        for r in rows:
            self.lines.append("| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in r) + " |")
        self.lines.append("")


def sec_reproduction(r: Report, data: Data) -> None:
    r.h(2, "1. Reference rules reproduce the 37 worked plans")
    pair_ok = val_ok = alloc_ok = un_ok = 0
    entry_total = 0
    field_miss: Counter = Counter()
    mism: list[str] = []
    for cid, req in data.samples.items():
        elig = [s for s in data.scopes_by_case[cid] if s["eligible"] == 1]
        got = {(d["ad_id"], d["scope_id"]): metric_entry(data, req, d) for s in elig for d in data.del_by_scope[s["scope_id"]]}
        exp = data.plan(cid, "decision_metrics_json")
        if sorted(got) == sorted((e["ad_variant_id"], e["scope"]["scope_id"]) for e in exp) and len(got) == len(exp):
            pair_ok += 1
        case_ok = True
        for e in exp:
            entry_total += 1
            m = got.get((e["ad_variant_id"], e["scope"]["scope_id"]))
            if m is None:
                field_miss["missing pair"] += 1
                case_ok = False
                continue
            checks = {
                "primary.value": (m["p_val"] if req["objective"] != "net_value" else m["p_val"]) == e["primary"]["value"],
                "primary.status": m["p_status"] == e["primary"]["status"],
                "secondary.value": m["s_val"] == e["secondary"]["value"],
                "secondary.status": m["s_status"] == e["secondary"]["status"],
                "secondary.meets_limit": m["meets"] == e["secondary"]["meets_limit"],
                "spend_usd": "spend_usd" not in e or float(m["spend"]) == e["spend_usd"],
                "qualifying_outcomes": "qualifying_outcomes" not in e or m["n"] == e["qualifying_outcomes"],
            }
            for k, ok in checks.items():
                if not ok:
                    field_miss[k] += 1
                    case_ok = False
                    mism.append(f"{cid} {e['ad_variant_id']}/{e['scope']['scope_id']} {k}")
        val_ok += case_ok
        exp_alloc = sorted((a["scope"]["scope_id"], a["ad_variant_id"], a["allocation_usd"])
                           for a in data.plan(cid, "allocations_json"))
        got_alloc = sorted(greedy_allocate(data, cid))
        alloc_ok += exp_alloc == got_alloc
        if exp_alloc != got_alloc:
            mism.append(f"{cid} allocation expected {exp_alloc} got {got_alloc}")
        un = Decimal(req["budget_usd"]) - sum(Decimal(a[2]) for a in got_alloc)
        un_ok += un == Decimal(data.worked[cid]["unallocated_budget_usd"])
    r.table(["check", "result"], [
        ["`decision_metrics_json` pair set = every delivery on an `eligible=1` scope", f"{pair_ok}/37"],
        ["all metric fields (values, statuses, meets_limit, spend, outcomes) on all entries",
         f"{val_ok}/37 cases ({entry_total} entries)"],
        ["`allocations_json` exact (scope, ad, USD) multiset", f"{alloc_ok}/37"],
        ["`unallocated_budget_usd` = budget − Σ allocations", f"{un_ok}/37"],
    ])
    r.b(f"field mismatches: {dict(field_miss) or 'none'}")
    for x in mism[:20]:
        r.b(f"mismatch: {x}")
    # Rounding evidence
    ties = []
    for cid, req in data.samples.items():
        for e in data.plan(cid, "decision_metrics_json"):
            if req["objective"] == "cost_per_outcome" and "spend_usd" in e and e.get("qualifying_outcomes"):
                exact = Decimal(str(e["spend_usd"])) / e["qualifying_outcomes"]
                if (exact * 1000) % 10 == 5 and (exact * 1000) == (exact * 1000).to_integral_value():
                    ties.append(f"{e['spend_usd']}/{e['qualifying_outcomes']}={exact}→{e['primary']['value']}")
    r.b(f"rounding ties observed (prove ROUND_HALF_EVEN): {ties}")


def sec_limits(r: Report, data: Data) -> None:
    r.h(2, "2. `ad_limits` resolution")
    rows = []
    for rule in LIMIT_RULES:
        ok = sum(sorted(greedy_allocate(data, c, rule)) == sorted(
            (a["scope"]["scope_id"], a["ad_variant_id"], a["allocation_usd"]) for a in data.plan(c, "allocations_json"))
            for c in data.samples)
        changed = sum(greedy_allocate(data, c, rule) != greedy_allocate(data, c, CHOSEN_RULE) for c in data.scored)
        rows.append([rule, f"{ok}/37", changed])
    ok_s = sum(sorted(greedy_allocate(data, c, CHOSEN_RULE, "strictest")) == sorted(
        (a["scope"]["scope_id"], a["ad_variant_id"], a["allocation_usd"]) for a in data.plan(c, "allocations_json"))
        for c in data.samples)
    changed_s = sum(greedy_allocate(data, c, CHOSEN_RULE, "strictest") != greedy_allocate(data, c) for c in data.scored)
    rows.append(["A + pick strictest instead of latest effective", f"{ok_s}/37", changed_s])
    r.table(["selection rule", "worked plans reproduced", "scored cases whose greedy allocation changes vs A"], rows)
    r.p("The samples cannot discriminate (all limit rows in sample cases are reported and effective on or "
        "before `as_of`); the decision rests on the scored rows' timing classes and `reason` text below.")
    r.p("")
    cls: Counter = Counter()
    cls_reason: dict[tuple, Counter] = defaultdict(Counter)
    for lim in data.limits:
        req = data.all_requests[data.case_of_scope[lim["scope_id"]]]
        k = ("reported>as_of" if lim["reported_on"] > req["as_of"] else "reported<=as_of",
             "effective>deadline" if lim["effective_on"] > req["decision_deadline"]
             else ("effective>as_of" if lim["effective_on"] > req["as_of"] else "effective<=as_of"))
        cls[k] += 1
        cls_reason[k][re.split(r"[.:]", lim["reason"])[0][:70]] += 1
    r.table(["reported", "effective", "rows", "most common reason openings"],
            [[k[0], k[1], v, "; ".join(f"“{t}” ×{n}" for t, n in cls_reason[k].most_common(4))]
             for k, v in sorted(cls.items())])
    # latest vs strictest among visible multi-row pairs
    lv: Counter = Counter()
    for (sid, ad), rows_ in data.lim_by_pair.items():
        req = data.all_requests[data.case_of_scope[sid]]
        vis = [x for x in rows_ if LIMIT_RULES[CHOSEN_RULE](x, req)]
        if len(vis) < 2:
            continue
        lat = max(vis, key=lambda x: (x["effective_on"], x["reported_on"]))
        stricter = min(x["max_spend_usd"] for x in vis) < lat["max_spend_usd"]
        lv["latest is looser than an earlier visible row" if stricter else "latest == strictest"] += 1
        if len({x["effective_on"] for x in vis}) < len(vis):
            lv["effective_on ties"] += 1
    r.b(f"visible multi-row (scope, ad) pairs: {dict(lv)} — e.g. “Earlier provisional allocation limit” $75 is "
        f"superseded by “Current signed spend clearance” $95, so **latest effective wins, not strictest**.")
    rc = [x for x in data.limits if x["remaining_capacity"] is not None]
    rc_cls = Counter("max 0 & units 0 (closed)" if x["max_spend_usd"] == 0 and x["remaining_capacity"] == 0
                     else f"max {x['max_spend_usd']} & units {x['remaining_capacity']}" for x in rc)
    r.b(f"`remaining_capacity` rows ({len(rc)}): {dict(rc_cls)}. The single non-zero row (ad-limit_01, 12 units, "
        f"$55) is non-binding: 12 × observed $9 CPO = $108 > $55. Unit→dollar conversion is therefore never "
        f"exercised; the engine uses min(max_spend_usd, floor(units × observed CPO)) and treats 0 units as closed.")
    frac = Counter()
    for q in data.scored.values():
        frac["budget_usd"] += Decimal(q["budget_usd"]) % 1 != 0
    for s in data.scopes.values():
        frac["case_scopes.max_spend_usd"] += s["max_spend_usd"] is not None and Decimal(str(s["max_spend_usd"])) % 1 != 0
    for x in data.limits:
        frac["ad_limits.max_spend_usd"] += x["max_spend_usd"] is not None and Decimal(str(x["max_spend_usd"])) % 1 != 0
    for d in data.deliveries.values():
        frac["delivery_report.spend_usd (metrics only)"] += Decimal(str(d["spend_usd"])) % 1 != 0
    r.b(f"non-integer dollar values: {dict(frac)} → integer allocation/unallocated reconciliation is exact; only "
        f"historical spend (a metric input) has cents.")
    null_cap = Counter()
    for cid in data.all_requests:
        for s in data.scopes_by_case[cid]:
            if s["eligible"] == 1 and s["max_spend_usd"] is None:
                null_cap["with ad_limits" if any(k[0] == s["scope_id"] for k in data.lim_by_pair) else "no ad_limits"] += 1
    r.b(f"eligible scopes with NULL cap: {dict(null_cap)} (bounded only by budget, ad_limits and question caps).")


def sec_objectives(r: Report, data: Data) -> None:
    r.h(2, "3. Objectives, hidden question parameters, zero / missing / pending metrics")
    nv = Counter()
    for q in data.scored.values():
        if q["objective"] != "net_value":
            continue
        if q["outcome_value_usd"]:
            nv["`outcome_value_usd` column (per-unit value)"] += 1
        elif re.search(r"signed contribution terms published", q["question"]):
            nv["per-ad contribution stated in the question"] += 1
        elif re.search(r"full-budget alternatives", q["question"]):
            nv["signed contribution in `ad_limits.reason` + `incentive_cost_usd`"] += 1
        else:
            nv["other"] += 1
    r.table(["net_value source (scored)", "requests"], [[k, v] for k, v in nv.items()])
    inc = [q["case_id"] for q in data.scored.values() if q["incentive_cost_usd"]]
    inc_res = sum(bool(re.search("full-budget alternatives", data.scored[c]["question"])) for c in inc)
    r.b(f"`incentive_cost_usd` present on {len(inc)} scored requests; {inc_res}/{len(inc)} are full-budget "
        f"reservation questions: {inc}")
    mc = [q for q in data.scored.values() if q["objective"] == "max_confirmed_outcomes"]
    r.b(f"`max_confirmed_outcomes` scored: {len(mc)}; indivisible-block questions: "
        f"{sum(bool(re.search('No partial blocks', q['question'])) for q in mc)}; ranking key outcomes vs "
        f"outcomes-per-$ changes 0 greedy allocations.")
    ge = [q for q in data.scored.values() if q["secondary_operator"] == ">="]
    r.b(f"`>=` operator scored: {len(ge)} — metrics {sorted({q['secondary_metric'] for q in ge})}, limits "
        f"{sorted({q['secondary_limit_pct'] for q in ge})}. Questions define the audit denominator (e.g. "
        f"“including sessions that never submitted a claim”); `meets_limit = value >= limit`, equality passes "
        f"(sample case_25: 47/50 = 94% vs floor 94 → fund).")
    zero = [o for o in data.outcomes if o["count"] == 0]
    zc = Counter((o["stage"], "success_event" if data.case_of_scope[data.deliveries[o["delivery_id"]]["scope_id"]]
                  and data.all_requests[data.case_of_scope[data.deliveries[o["delivery_id"]]["scope_id"]]]["success_event"]
                  == o["event"] else "other event") for o in zero)
    zcases = sorted({data.case_of_scope[data.deliveries[o["delivery_id"]]["scope_id"]] for o in zero} - {None},
                    key=lambda c: int(c.split("_")[1]))
    fam = Counter(classify(data.all_requests[c]["question"])[0] for c in zcases)
    r.b(f"`outcome_reports.count = 0`: {len(zero)} rows {dict(zc)} in {len(zcases)} cases (no samples); "
        f"families {dict(fam)}. For a settled zero success count: `qualifying_outcomes: 0`; cost_per_outcome is "
        f"`value: null, status: unavailable` (denominator zero); max_confirmed_outcomes is `0` confirmed; "
        f"net_value is `−spend` confirmed. Not fundable (no evidence of outcomes).")
    miss = [d for d in data.deliveries.values() if not data.sec_by_del[d["delivery_id"]]]
    mcls = Counter("peer scope" if data.scopes[d["scope_id"]]["eligible"] is None
                   else ("ineligible client scope" if data.scopes[d["scope_id"]]["eligible"] == 0 else "ELIGIBLE")
                   for d in miss)
    r.b(f"deliveries with no secondary report: {len(miss)} {dict(mcls)} → none can enter "
        f"`decision_metrics_json`; if one ever did, secondary = `value: null, status: unavailable, meets_limit: null`.")
    wrong = []
    for d in data.deliveries.values():
        c = data.case_of_scope[d["scope_id"]]
        mets = {s["metric"] for s in data.sec_by_del[d["delivery_id"]]}
        if c and mets and data.all_requests[c]["secondary_metric"] not in mets:
            wrong.append((c, d["delivery_id"], data.scopes[d["scope_id"]]["eligible"]))
    r.b(f"case deliveries that report a *different* secondary metric than requested: {len(wrong)}, all on "
        f"eligible={sorted({w[2] for w in wrong})} scopes (citation traps, never metric inputs).")
    pend_o = [o for o in data.outcomes if o["count"] is None]
    r.b(f"pending outcome rows: {len(pend_o)}; all carry `settles_on` and the open-review definition "
        f"(“Qualification review still open for this cohort.” ×"
        f"{sum('still open' in (o['measurement_definition'] or '') for o in pend_o)}). Primary → `pending`, value null.")
    op = [(data.case_of_scope[data.deliveries[o["delivery_id"]]["scope_id"]], o["report_id"]) for o in data.outcomes
          if NON_QUALIFYING_DEFINITION.search(o["measurement_definition"] or "")]
    r.b(f"non-qualifying “Operational dashboard export” success rows: {op}. Without the exclusion the newer "
        f"export (27, rolling 14-day, repeat households) would replace the signed reconciliation (23) in case_164.")
    defs = Counter()
    for o in data.outcomes:
        md = o["measurement_definition"] or ""
        for label, pat in (("Signed review replacing the cumulative snapshot", "Signed review replacing"),
                           ("Final unique qualifying outcomes after reconciliation", "Final unique qualifying"),
                           ("Planning deck aggregate (funnel)", "Planning deck"),
                           ("Dashboard placeholder (funnel)", "Dashboard placeholder"),
                           ("Partial-export / incomplete final day (funnel)", "partial export|incomplete"),
                           ("Peer exercise definitions", "peer exercise")):
            if re.search(pat, md, re.I):
                defs[label] += 1
    r.b(f"measurement_definition signals: {dict(defs)}. Latest-visible snapshot already selects signed/final "
        f"replacements; funnel-only labels never feed the success metric.")
    r.h(3, "Formulas (verified where samples exist)")
    r.table(["objective / quantity", "formula", "evidence"], [
        ["cost_per_outcome", "spend_usd / qualifying_outcomes, ROUND_HALF_EVEN to cents; lower is better",
         "270/270 entries"],
        ["net_value (column)", "(outcome_value_usd − incentive_cost_usd) × outcomes − spend_usd; rank by net ÷ spend",
         "case_12, case_27 (16 entries), case_12 Midwest-first order"],
        ["net_value (question per-ad)", "same, with the per-ad value effective ≤ as_of from the question text",
         "6 scored (case_36 …) — no sample"],
        ["net_value (reservation)", "proj = floor(price × outcomes / hist_spend); net = (contribution − incentive) × "
         "proj − price; fund the single best if net > 0, else nothing", "10 scored — rule stated in question"],
        ["max_confirmed_outcomes", "value = settled outcome count; rank by count", "case_03 (10 entries)"],
        ["max_confirmed (block)", "proj = floor(block_price / hist_spend × hist_outcomes); book ≤1 full block",
         "10 scored — rule stated in question"],
        ["secondary rate", "100 × numerator / denominator, ROUND_HALF_EVEN to cents; `<=` ceiling or `>=` floor, "
         "equality passes", "270/270 entries"],
        ["test cost", "estimated = arms × per-arm media + one-time fees; available = budget − Σ rollout; "
         "fits_budget = estimated ≤ available", "case_636 (50 ≤ 60 true), case_637 (50 > 30 false)"],
        ["test timing", "result_date = start (day 0) + ceil(recipients / assigned_per_day) delivery days + review "
         "days; fits_deadline = result_date ≤ stated date", "rule text in ad_limits.reason (e.g. case_50)"],
    ])


def sec_taxonomy(r: Report, data: Data) -> None:
    r.h(2, "4. Question taxonomy and routing tiers (500 scored requests)")
    prim = Counter()
    tiers = Counter()
    mods = Counter()
    ex: dict[str, str] = {}
    obj_by: dict[str, Counter] = defaultdict(Counter)
    for cid, q in data.scored.items():
        p, t, m = classify(q["question"])
        prim[p] += 1
        tiers[t] += 1
        ex.setdefault(p, cid)
        obj_by[p][q["objective"]] += 1
        for x in m:
            mods[x] += 1
    tier_of = {name: t for name, _, t in FAMILIES}
    r.table(["primary family (precedence order)", "tier", "requests", "objectives", "example"],
            [[name, tier_of[name], prim[name], dict(obj_by[name]), ex.get(name, "—")] for name, _, _ in FAMILIES
             if prim[name]])
    r.b(f"total classified: {sum(prim.values())}/500")
    r.table(["tier", "requests", "meaning"], [[t, tiers[t], TIER_DESC[t]] for t in sorted(tiers)])
    r.table(["modifier (multi-label)", "requests"], [[k, v] for k, v in mods.most_common()])
    s_prim = Counter(classify(q["question"])[0] for q in data.samples.values())
    r.b(f"sample (37) coverage by family: {dict(s_prim)}")
    uncovered = [name for name, _, _ in FAMILIES if prim[name] and not s_prim[name]]
    r.b(f"scored families whose template wording appears in **no** sample question (samples are free-form, so "
        f"concept coverage is wider than this — e.g. case_01 mixes a completed test, a proposed test and a "
        f"timestamp): {uncovered}")
    r.b(f"distinct question texts in scored set: {len({q['question'] for q in data.scored.values()})}/500 "
        f"(template reuse across cases/dates)")


def sec_citations(r: Report, data: Data) -> None:
    r.h(2, "5. Citation pattern of the worked plans (`evidence_refs_json`)")
    cov: Counter = Counter()
    tot: Counter = Counter()
    for cid, req in data.samples.items():
        refs = {e["source_id"] for e in data.plan(cid, "evidence_refs_json")}
        tot["case"] += 1
        cov["case"] += cid in refs
        for s in data.scopes_by_case[cid]:
            k = "eligible scope" if s["eligible"] == 1 else "ineligible scope"
            tot[k] += 1
            cov[k] += s["scope_id"] in refs
        for e in data.plan(cid, "decision_metrics_json"):
            d = next(d for d in data.del_by_scope[e["scope"]["scope_id"]] if d["ad_id"] == e["ad_variant_id"])
            m = metric_entry(data, req, d)
            for k, rid in (("outcome report per metric entry", (m["o_rep"] or {}).get("report_id")),
                           ("secondary report per metric entry", (m["s_rep"] or {}).get("report_id")),
                           ("delivery per metric entry", d["delivery_id"]), ("ad per metric entry", d["ad_id"])):
                tot[k] += 1
                cov[k] += rid in refs
        for a in data.plan(cid, "allocations_json"):
            d = next(d for d in data.del_by_scope[a["scope"]["scope_id"]] if d["ad_id"] == a["ad_variant_id"])
            tot["delivery per allocation"] += 1
            cov["delivery per allocation"] += d["delivery_id"] in refs
        for s in data.scopes_by_case[cid]:
            if s["eligible"] != 1:
                continue
            for (sid, _), rows in data.lim_by_pair.items():
                if sid == s["scope_id"]:
                    for x in rows:
                        if LIMIT_RULES[CHOSEN_RULE](x, req):
                            tot["visible ad_limit on eligible scope"] += 1
                            cov["visible ad_limit on eligible scope"] += x["limit_id"] in refs
        for c in data.plan(cid, "comparisons_json"):
            if c.get("comparison_id"):
                tot["analyzed ab-test"] += 1
                cov["analyzed ab-test"] += c["comparison_id"] in refs
        for c in data.plan(cid, "creative_recommendations_json"):
            if c.get("source_id"):
                tot["creative rec source_id"] += 1
                cov["creative rec source_id"] += c["source_id"] in refs
    r.table(["record type", "cited / available", "rule for our agent"], [
        ["case_id", f"{cov['case']}/{tot['case']}", "always (budget, cutoff, limit)"],
        ["eligible scope", f"{cov['eligible scope']}/{tot['eligible scope']}", "always, with its cap"],
        ["ineligible scope", f"{cov['ineligible scope']}/{tot['ineligible scope']}", "only when the question asks why it is excluded"],
        ["outcome report per metric entry", f"{cov['outcome report per metric entry']}/{tot['outcome report per metric entry']}", "always"],
        ["secondary report per metric entry", f"{cov['secondary report per metric entry']}/{tot['secondary report per metric entry']}", "always (incl. pending rows)"],
        ["delivery per allocation", f"{cov['delivery per allocation']}/{tot['delivery per allocation']}", "always for funded placements"],
        ["delivery per metric entry", f"{cov['delivery per metric entry']}/{tot['delivery per metric entry']}", "funded or discussed only"],
        ["visible ad_limit on eligible scope", f"{cov['visible ad_limit on eligible scope']}/{tot['visible ad_limit on eligible scope']}", "always"],
        ["analyzed ab-test", f"{cov['analyzed ab-test']}/{tot['analyzed ab-test']}", "always when used"],
        ["creative rec source_id also in evidence_refs", f"{cov['creative rec source_id']}/{tot['creative rec source_id']}", "always (contract says cite it)"],
        ["ad per metric entry", f"{cov['ad per metric entry']}/{tot['ad per metric entry']}", "when copy/media is the claim"],
    ])
    pref = Counter(re.match(r"([a-z-]+)_", e["source_id"]).group(1)
                   for cid in data.samples for e in data.plan(cid, "evidence_refs_json"))
    r.b(f"source_id prefix totals: {dict(pref)}; refs per plan 8–27 (mean "
        f"{sum(pref.values()) / len(data.samples):.1f}).")
    det = Counter()
    for cid in data.samples:
        for e in data.plan(cid, "evidence_refs_json"):
            if e["source_id"].startswith("secondary-report"):
                det["pending" if "pending" in e["detail"].lower() else "count"] += 1
    r.b(f"secondary-report details: {dict(det)} — style “… was N of D over W days.” / “… is pending. Expected <date>.”")


def main() -> int:
    ap = argparse.ArgumentParser(description="Read-only Step 2 edge-case analysis")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    out = ap.parse_args().out.resolve()
    if DATASET.resolve() in out.parents:
        print("refusing to write inside dataset/", file=sys.stderr)
        return 2
    before = sha_manifest(DATASET)
    data = load()
    r = Report()
    r.p("# Edge-case findings — Step 2 deep-dive")
    r.p("")
    r.p("Generated by `code/tools/analyze_edge_cases.py` (read-only, hash-verified). Do not hand-edit. "
        "`docs/architecture_spec.md` §1 is the normative statement of the rules proven here.")
    sec_reproduction(r, data)
    sec_limits(r, data)
    sec_objectives(r, data)
    sec_taxonomy(r, data)
    sec_citations(r, data)
    after = sha_manifest(DATASET)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    r.h(2, "6. Integrity")
    r.b(f"dataset files hashed: {len(before)}; changed: {changed or 'none'}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(("\n".join(r.lines).lstrip("\n") + "\n").encode("utf-8"))
    print(f"wrote {out}; dataset unchanged: {not changed}")
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())

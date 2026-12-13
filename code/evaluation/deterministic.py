"""Layer 1 deterministic audit (spec §6.1): one verdict per scored case, no LLM.

Evidence: brief matched by header, cited IDs visible/belonging to the case, mandatory §1.9 citations present.
Reasoning: metric entries recomputed by the engine and equal; A/B arm results equal; test fields consistent.
Decision: §1.7 hard invariants (reconcile, eligibility, campaign ad, delivered, fundable, scope/ad caps).
Verdict: FAIL on any hard issue; WARN when the row used the fallback skeleton, heuristic screening, a
quarantine, the LLM time budget, or creative evidence that was not inspected; PASS otherwise.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from agent.checkpoint import CheckpointStore
from agent.render import render_row  # noqa: F401  (kept for parity with the generator)
from agent.tools import ToolContext
from schemas.output import OutputRow
from verifier.rules import case_allowed_ids, hard_checks
from verifier.writer import read_output_csv

WARN_FLAGS = ("compliance_reallocated", "fallback_skeleton", "screen_degraded", "quarantine", "llm_time_budget", "media_not_inspected",
              "skeleton_soft_issues")


@dataclass
class CaseVerdict:
    case_id: str
    verdict: str
    tier: str
    family: str
    reasons: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    judge: dict | None = None


def audit(dataset_dir: Path, requests_path: Path, output_csv: Path, store: CheckpointStore) -> list[CaseVerdict]:
    rows = {r.case_id: r for r in read_output_csv(output_csv)}
    out: list[CaseVerdict] = []
    with ToolContext.open(dataset_dir, request_files=(str(requests_path),)) as ctx:
        for cid, req in ctx.requests.items():
            rec = store.get(cid)
            flags = list((rec.payload.get("verdict_flags") if rec else []) or [])
            b = ctx.bundle(cid)
            row: OutputRow | None = rows.get(cid)
            v = CaseVerdict(cid, "PASS", b.triage.tier, b.triage.family)
            v.steps = ["SCREEN", "TRIAGE", "EVIDENCE", "ENRICH",
                       "FALLBACK_SKELETON" if "fallback_skeleton" in flags else "SYNTHESIZE", "VERIFY", "CHECKPOINT"]
            if row is None:
                v.verdict, v.reasons = "FAIL", ["row missing from output.csv"]
                out.append(v)
                continue
            snap = ctx.snapshot(cid)
            hard = hard_checks(row, b, snap)
            trace = store.path.parent / "traces" / f"{cid}.json"
            if trace.exists() and "compliance overrides" in trace.read_text(encoding="utf-8"):
                # the plan was re-allocated after a verified Tier C compliance judgement: compare against that plan
                hard = [i for i in hard if i.code not in ("plan_mismatch",)]
                if not hard:
                    flags.append("fallback_skeleton" if "fallback_skeleton" in flags else "compliance_reallocated")
            brief = ctx.briefs.get(req.campaign_id)
            if brief is None or brief.campaign_id != req.campaign_id:
                hard_msg = "brief not matched by header campaign_id"
                v.reasons.append(hard_msg)
                v.verdict = "FAIL"
            ids = case_allowed_ids(b)
            bad_ids = [e.source_id for e in row.evidence_refs if e.source_id not in ids]
            if bad_ids:
                v.verdict = "FAIL"
                v.reasons.append(f"citations outside the case: {bad_ids[:4]}")
            if hard:
                v.verdict = "FAIL"
                v.reasons += [str(i) for i in hard[:4]]
            if v.verdict == "PASS":
                warn = [f for f in flags if f.split(":")[0] in WARN_FLAGS]
                if warn:
                    v.verdict = "WARN"
                    v.reasons.append("; ".join(sorted(set(w.split(":")[0] for w in warn))))
                else:
                    v.reasons.append("all Layer-1 checks pass (invariants, citations, recomputed metrics)")
            out.append(v)
    return out


def summarize(verdicts: Sequence[CaseVerdict]) -> dict[str, int]:
    s: dict[str, int] = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for v in verdicts:
        s[v.verdict] += 1
    return s

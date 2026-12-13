"""Deterministic question taxonomy and tier routing (docs/architecture_spec.md §2.1).

18 primary families in precedence order (first match wins; `standard_allocation` is the fallback), plus
multi-label modifiers. Escalations: A→C when the text demands timestamps/footage/a clip; A→B on a
language check. The patterns are identical to `tools/analyze_edge_cases.py` (which produced the spec
counts: A 246 · B 163 · C 91 over the 500 scored requests).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

TAXONOMY_VERSION = "taxonomy-v1"
Tier = Literal["A", "B", "C"]

FAMILIES: tuple[tuple[str, str, Tier], ...] = (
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
    ("reference_extract_trap", r"as the reference extract|which breakdown matters|past campaign report looks stronger", "A"),
    ("funnel_vs_outcome_trap", r"and the final result disagree", "A"),
    ("standard_allocation", r".", "A"),
)
FAMILY_NAMES: tuple[str, ...] = tuple(f for f, _, _ in FAMILIES)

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
_FAMILY_RX = tuple((name, re.compile(p, re.I), tier) for name, p, tier in FAMILIES)
_MODIFIER_RX = {k: re.compile(p, re.I) for k, p in MODIFIERS.items()}
_ESCALATE_C = re.compile(r"timestamp|footage|clip", re.I)


@dataclass(frozen=True)
class Classification:
    family: str
    tier: Tier
    base_tier: Tier
    modifiers: tuple[str, ...]
    escalation: str | None


def classify(question: str) -> Classification:
    family, base = next((name, tier) for name, rx, tier in _FAMILY_RX if rx.search(question))
    mods = tuple(k for k, rx in _MODIFIER_RX.items() if rx.search(question))
    tier: Tier = base
    escalation = None
    if base == "A" and "video_or_timestamp" in mods and _ESCALATE_C.search(question):
        tier, escalation = "C", "A->C timestamp/footage demand"
    elif base == "A" and "language_check" in mods:
        tier, escalation = "B", "A->B language check"
    return Classification(family, tier, base, mods, escalation)

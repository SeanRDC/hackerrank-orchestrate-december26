"""Deterministic verifier (spec §1.7 invariants, §3.4 numeric claims, §5.3 output validation).

``verify(...)`` returns ``Issue`` objects. ``hard`` issues are invariant violations in the Python-rendered
columns (they must never happen; if the skeleton still has one the case FAILS and the run fails closed).
Soft issues concern LLM-written text and are repairable (``field`` names the synthesis field to fix):

* numbers not present in the facts the model was shown (§3.4), IDs outside the allowlist,
* leading ``= + - @`` (formula injection), rationale length / sentence count,
* A/B: an analyzed entry per completed comparison, isolation claimed only when the narratives allow it,
  ``varied``/``held_fixed`` phrases grounded in the arm narratives,
* creative: timestamps inside the referenced video and its delivered segments; source IDs allowlisted,
* Tier C compliance: judgements only for listed placements, supporting media-fact keys must exist and
  belong to that ad, ``complies = true`` needs evidence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, Mapping, Sequence

from data.repository import CaseSnapshot
from engine.metrics import is_fundable, to_decision_metric
from schemas.base import SOURCE_ID_PATTERN
from schemas.evidence import EvidenceBundle
from schemas.llm import ComplianceJudgement
from schemas.output import OutputRow

FORMULA = ("=", "+", "-", "@")
ID_RE = re.compile(r"\b(?:case|campaign|scope|delivery|ad|ad-limit|outcome-report|secondary-report|ab-test|arm|"
                   r"video-segment)_\d+\b")
TS_RE = re.compile(r"\b(\d{1,2}):(\d{2})(?:\.(\d))?\s*(?:[–\-]|to)\s*(\d{1,2}):(\d{2})(?:\.(\d))?\b")
TS_ANY = re.compile(r"\b\d{1,2}:\d{2}(?:\.\d+)?\b")
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
NUM_RE = re.compile(r"(?<![\w.])\$?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?%?")
_WORD = re.compile(r"[a-z0-9]+")
STOP = frozenset("a an the and or of to in on for with by at is are was were be as vs versus only same both each".split())


@dataclass(frozen=True)
class Issue:
    code: str
    field: str
    message: str
    hard: bool = False

    def __str__(self) -> str:
        return f"{self.field}: {self.message}"


# ------------------------------------------------------------------------------------------- helpers
def canon(int_part: str, frac: str | None = None) -> str:
    i = int_part.replace(",", "").lstrip("0") or "0"
    f = (frac or "").rstrip("0")
    return f"{i}.{f}" if f else i


def numbers(text: str) -> list[str]:
    t = ID_RE.sub(" ", text)
    t = TS_ANY.sub(" ", t)
    t = DATE_RE.sub(" ", t)
    return [canon(m.group(1), m.group(2)) for m in NUM_RE.finditer(t)]


def number_universe(texts: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for t in texts:
        t2 = ID_RE.sub(" ", t)
        for d in DATE_RE.findall(t2):                    # dates shown: allow their parts and the day number
            y, m, dd = d.split("-")
            out |= {canon(y), canon(m), canon(dd)}
        for m in NUM_RE.finditer(DATE_RE.sub(" ", TS_ANY.sub(" ", t2))):
            v = canon(m.group(1), m.group(2))
            out.add(v)
            if m.group(2):                               # 12.0 shown ⇒ "12" is the same number
                out.add(canon(m.group(1)))
                try:                                     # 6.125 ⇒ 6.12 / 6.13 (rounded mentions)
                    q = Decimal(v)
                    out |= {canon(*str(q.quantize(Decimal("0.01"))).split(".")), canon(str(round(q)))}
                except ArithmeticError:  # pragma: no cover
                    pass
    out |= {"1", "2", "3", "0", "100"}                   # counting words / percent base
    return out


def content_words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in STOP and len(w) > 2}


def grounded(phrase: str, corpus: str) -> bool:
    words = content_words(phrase)
    if not words:
        return True
    have = content_words(corpus)
    hits = sum(1 for w in words if w in have or any(h.startswith(w[:5]) for h in have if len(w) >= 5))
    return hits / len(words) >= 0.6


def _ms(m: str, s: str, d: str | None) -> int:
    return int(m) * 60_000 + int(s) * 1000 + (int(d) * 100 if d else 0)


# ------------------------------------------------------------------------------------------- hard checks
def hard_checks(row: OutputRow, bundle: EvidenceBundle, snap: CaseSnapshot) -> list[Issue]:
    issues: list[Issue] = []
    req = bundle.request

    def bad(code: str, msg: str, fld: str = "row") -> None:
        issues.append(Issue(code, fld, msg, hard=True))

    if row.case_id != req.case_id:
        bad("case_id", f"row case {row.case_id} != request {req.case_id}")
    if not row.reconciles(req.budget_usd):
        bad("reconcile", f"allocations {row.allocated_usd} + unallocated {row.unallocated_budget_usd} != budget {req.budget_int}")
    eligible = {s.scope_id: s for s in snap.eligible_scopes}
    campaign_ads = {a.ad_id: a for a in snap.campaign_ads if a.ad_source == "campaign" and a.campaign_id == req.campaign_id}
    delivered = {(m.scope_id, m.ad_id): m for m in bundle.metrics}
    scope_sum: dict[str, int] = {}
    for a in row.allocations:
        key = (a.scope.scope_id, a.ad_variant_id)
        if a.scope.scope_id not in eligible:
            bad("eligibility", f"{key} is not on an eligible scope of this case", "allocations")
        if a.ad_variant_id not in campaign_ads:
            bad("campaign_ad", f"{a.ad_variant_id} is not a campaign ad of {req.campaign_id}", "allocations")
        m = delivered.get(key)
        if m is None:
            bad("not_delivered", f"{key} never delivered on that scope", "allocations")
        elif not is_fundable(m):
            bad("not_fundable", f"{key} lacks a confirmed primary with a passing secondary", "allocations")
        scope_sum[a.scope.scope_id] = scope_sum.get(a.scope.scope_id, 0) + a.allocation_usd
    for sid, total in scope_sum.items():
        cap = eligible[sid].max_spend_usd if sid in eligible else None
        if cap is not None and Decimal(total) > cap:
            bad("scope_cap", f"{sid} allocated {total} > cap {cap}", "allocations")
    ad_caps = {(x.scope_id, x.ad_id): x.cap_usd for x in bundle.limits}
    for a in row.allocations:
        cap = ad_caps.get((a.scope.scope_id, a.ad_variant_id))
        if cap is not None and Decimal(a.allocation_usd) > cap:
            bad("ad_cap", f"{a.scope.scope_id}/{a.ad_variant_id} allocated {a.allocation_usd} > ad cap {cap}", "allocations")
    if sorted((a.scope.scope_id, a.ad_variant_id, a.allocation_usd) for a in row.allocations) != sorted(
            (x.scope_id, x.ad_id, x.amount_usd) for x in bundle.rollout) or row.unallocated_budget_usd != bundle.unallocated_usd:
        bad("plan_mismatch", "allocations / unallocated differ from the deterministic plan")
    if [d.model_dump(mode="json") for d in row.decision_metrics] != [
            to_decision_metric(m).model_dump(mode="json") for m in bundle.metrics]:
        bad("metrics_mismatch", "decision_metrics differ from the deterministic metric facts", "decision_metrics")
    cited = {e.source_id for e in row.evidence_refs}
    allowed = set(bundle.allowed_ids) | {bundle.case_id} | set(bundle.segments) | {c.comparison_id for c in bundle.comparisons}
    allowed |= {a.arm_id for c in bundle.comparisons for a in c.arms}
    for e in row.evidence_refs:
        if e.source_id not in allowed:
            bad("unknown_citation", f"{e.source_id} is not a visible record of this case", "evidence_refs")
        if e.detail.startswith(FORMULA):
            bad("formula", f"evidence detail for {e.source_id} starts with a formula character", "evidence_refs")
    missing = [x for x in bundle.mandatory_citations if x not in cited]
    if missing:
        bad("mandatory_citation", f"missing mandatory citations {missing[:6]}", "evidence_refs")
    for c in row.creative_recommendations:
        if c.source_id and c.source_id not in cited:
            bad("creative_citation", f"creative source {c.source_id} not in evidence_refs", "evidence_refs")
    for c in row.comparisons:
        if c.comparison_id and c.comparison_id not in cited:
            bad("comparison_citation", f"{c.comparison_id} not in evidence_refs", "evidence_refs")
    if row.rationale.startswith(FORMULA):
        bad("formula", "rationale starts with a formula character", "rationale")
    return issues


# ------------------------------------------------------------------------------------------- soft checks
def text_checks(field: str, text: str | None, allowed_nums: set[str], allowed_ids: set[str], *,
                max_len: int | None = None, max_sentences: int | None = None) -> list[Issue]:
    if not text:
        return []
    out = []
    if text.lstrip().startswith(FORMULA):
        out.append(Issue("formula", field, "must not start with = + - or @"))
    if "\n" in text or "\r" in text:
        out.append(Issue("newline", field, "must be a single line"))
    if max_len is not None and len(text) > max_len:
        out.append(Issue("too_long", field, f"{len(text)} characters (max {max_len})"))
    if max_sentences is not None:
        n = len([s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s])
        if n > max_sentences:
            out.append(Issue("too_many_sentences", field, f"{n} sentences (max {max_sentences})"))
    unknown = sorted({i for i in ID_RE.findall(text) if i not in allowed_ids})
    if unknown:
        out.append(Issue("unknown_id", field, f"mentions IDs not in the facts: {unknown[:5]}"))
    unsupported = sorted({n for n in numbers(text) if n not in allowed_nums}, key=lambda x: (len(x), x))
    if unsupported:
        out.append(Issue("unsupported_number", field, f"numbers not in the facts: {unsupported[:6]}"))
    return out


def synthesis_checks(synth, bundle: EvidenceBundle, *, allowed_nums: set[str], allowed_ids: set[str],
                     media_keys: Mapping[str, object] | None = None, media_ad: Mapping[str, str] | None = None,
                     durations_ms: Mapping[str, int] | None = None,
                     compliance: Sequence[ComplianceJudgement] = ()) -> list[Issue]:
    issues: list[Issue] = []
    issues += text_checks("rationale", synth.rationale, allowed_nums, allowed_ids, max_len=300, max_sentences=3)
    comps = {c.comparison_id: c for c in bundle.comparisons}
    if synth.source == "llm":
        missing = sorted(set(comps) - set(synth.analyzed))
        if missing:
            issues.append(Issue("missing_analysis", "analyzed", f"no entry for completed comparisons {missing}"))
    for cid, a in synth.analyzed.items():
        f = f"analyzed[{cid}]"
        c = comps.get(cid)
        if c is None:
            issues.append(Issue("unknown_comparison", f, f"{cid} is not a completed comparison in the facts"))
            continue
        corpus = " ".join(f"{x.narrative_changed_element} {x.narrative_held_fixed} {x.narrative_assignment}" for x in c.arms)
        if a.single_change_isolated and not c.single_change_candidate:
            issues.append(Issue("isolation", f + ".single_change_isolated",
                                "the narratives do not state a single change; set false"))
        if not a.varied or not a.held_fixed:
            issues.append(Issue("empty_list", f, "varied and held_fixed each need at least one phrase"))
        for kind, items in (("varied", a.varied), ("held_fixed", a.held_fixed)):
            ungrounded = [x for x in items if not grounded(x, corpus)]
            if ungrounded:
                issues.append(Issue("ungrounded_phrase", f"{f}.{kind}", f"not backed by the arm narratives: {ungrounded[:3]}"))
        issues += text_checks(f + ".finding", a.finding, allowed_nums, allowed_ids, max_len=300)
        if len(a.varied) > 4 or len(a.held_fixed) > 8:
            issues.append(Issue("too_many_items", f, "at most 4 varied and 8 held_fixed items"))
        for x in [*a.varied, *a.held_fixed]:
            if len(x) > 120:
                issues.append(Issue("too_long", f, f"list item over 120 characters: {x[:40]}…"))
    if synth.proposed is not None:
        p = synth.proposed
        issues += text_checks("proposed.decision_rule", p.decision_rule, allowed_nums, allowed_ids, max_len=300)
        if len(p.arms) != 2 or not p.varied or not p.held_fixed:
            issues.append(Issue("proposed_shape", "proposed", "needs exactly 2 arms and at least one varied and one "
                                                              "held_fixed phrase"))
        if len(p.varied) > 3 or len(p.held_fixed) > 8:
            issues.append(Issue("too_many_items", "proposed", "at most 3 varied and 8 held_fixed items"))
        for i, x in enumerate([*p.arms, *p.varied, *p.held_fixed]):
            issues += text_checks(f"proposed.text[{i}]", x, allowed_nums, allowed_ids)
    durations_ms = durations_ms or {}
    seg_ids = set(bundle.segments)
    if len(synth.creative) > 2:
        issues.append(Issue("too_many_items", "creative", f"{len(synth.creative)} recommendations (max 2)"))
    for i, c in enumerate(synth.creative):
        f = f"creative[{i}]"
        for name, cap in (("element", 80), ("proposed_change", 240), ("reason", 240)):
            issues += text_checks(f"{f}.{name}", getattr(c, name), allowed_nums, allowed_ids, max_len=cap)
        if c.ad_variant_id is not None and c.ad_variant_id not in allowed_ids:
            issues.append(Issue("unknown_id", f + ".ad_variant_id", f"{c.ad_variant_id} is not an ad of this case"))
        if c.source_id is not None and c.source_id not in allowed_ids | seg_ids:
            issues.append(Issue("unknown_id", f + ".source_id", f"{c.source_id} is not a record of this case"))
        if c.source_id is not None and not re.match(SOURCE_ID_PATTERN, c.source_id):
            issues.append(Issue("bad_id", f + ".source_id", "malformed source id"))
        ref = c.reference or ""
        if ref.lstrip().startswith(FORMULA):
            issues.append(Issue("formula", f + ".reference", "must not start with = + - or @"))
        for m in TS_RE.finditer(ref):
            start, end = _ms(m.group(1), m.group(2), m.group(3)), _ms(m.group(4), m.group(5), m.group(6))
            dur = durations_ms.get(c.ad_variant_id or "")
            if end < start:
                issues.append(Issue("timestamp", f + ".reference", f"range {m.group(0)} ends before it starts"))
            elif dur is None:
                issues.append(Issue("timestamp", f + ".reference", "timestamp given for an ad without an indexed video"))
            elif end > dur + 500:
                issues.append(Issue("timestamp", f + ".reference", f"{m.group(0)} exceeds the video length {dur} ms"))
    judge = {(v.scope_id, v.ad_id) for v in bundle.compliance if v.complies is None}
    for i, j in enumerate(compliance):
        f = f"compliance[{i}]"
        if (j.scope_id, j.ad_variant_id) not in judge:
            issues.append(Issue("unknown_placement", f, f"{j.scope_id}/{j.ad_variant_id} was not listed for judgement"))
            continue
        keys = media_keys or {}
        bad = [k for k in j.supporting_fact_keys if k not in keys or (media_ad or {}).get(k) != j.ad_variant_id]
        if bad:
            issues.append(Issue("unknown_fact_key", f, f"supporting keys not in this ad's media facts: {bad[:4]}"))
        if j.complies is True and not j.supporting_fact_keys:
            issues.append(Issue("unsupported_compliance", f, "complies=true needs supporting media fact keys"))
    return issues


def case_allowed_ids(bundle: EvidenceBundle) -> set[str]:
    """IDs the model may mention / cite for this case."""
    ids = set(bundle.allowed_ids) | {bundle.case_id} | set(bundle.segments)
    ids |= {c.comparison_id for c in bundle.comparisons} | {a.arm_id for c in bundle.comparisons for a in c.arms}
    ids |= set(bundle.eligible_scope_ids) | set(bundle.ineligible_scope_ids)
    return ids


def verify(row: OutputRow, bundle: EvidenceBundle, snap: CaseSnapshot, synth=None, **kw) -> list[Issue]:
    issues = hard_checks(row, bundle, snap)
    if synth is not None:
        issues += synthesis_checks(synth, bundle, **kw)
    return issues

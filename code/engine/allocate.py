"""Allocation solvers (docs/architecture_spec.md §1.6, §2.1). Pure Python; whole-dollar integer output.

Dispatch is driven by extracted parameters (not by family name), in this order:
  1. fixed booking options (question lists priced options with projected counts)   → exhaustive best subset
  2. indivisible blocks (signed block prices on in-force limits)                     → at most one full block
  3. full-budget reservations (signed price + contribution)                          → single best, net > 0
  4. global greedy over passing (ad, scope) placements with intra-scope spill        → proven 37/37
Every solver shares the candidate filters: fundable metrics, `n >= N` threshold, placement compliance
(OPEN-7: unverified required cue → not fundable), language hook, shared caps and max bookings.
"""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from decimal import ROUND_FLOOR, Decimal
from typing import Mapping

from data.visibility import id_key
from schemas.evidence import AllocationLine, Candidate, ComplianceVerdict, MetricFact, PlacementRuleSet
from schemas.inputs import Ad, CaseScope, MarketingRequest, VideoSegment

from .limits import AdCap
from .metrics import is_fundable, unit_value
from .params import BookingOption, QuestionParams

# ------------------------------------------------------------------------------------- language hook
_SCRIPTS = (("te", "ఀ", "౿"), ("hi", "ऀ", "ॿ"), ("ko", "가", "힯"),
            ("ja", "぀", "ヿ"), ("ta", "஀", "௿"))
_STOPWORDS = {
    "es": {"el", "la", "los", "las", "de", "del", "en", "tu", "con", "para", "y", "prueba", "modo", "comparte", "ábrelo"},
    "cy": {"yn", "eich", "gyda", "ar", "gyfer", "chi", "a'r", "ein"},
    "vi": {"của", "và", "cho", "những", "với", "bạn"},
    "fr": {"le", "les", "des", "avec", "pour", "vous", "votre"},
    "de": {"der", "die", "das", "und", "mit", "für", "ihr"},
    "en": {"the", "and", "your", "with", "for", "to", "of", "in", "a"},
}
LANGUAGE_CODES = {"English": "en", "Telugu": "te", "Hindi": "hi", "Spanish": "es", "Marathi": "mr", "Welsh": "cy",
                  "Japanese": "ja", "Korean": "ko", "Vietnamese": "vi", "French": "fr", "German": "de"}


def detect_language(text: str | None) -> str | None:
    if not text:
        return None
    for code, lo, hi in _SCRIPTS:
        if sum(lo <= ch <= hi for ch in text) >= 3:
            return code
    words = re.findall(r"[a-zà-ỹ']+", text.lower())
    scores = {code: sum(w in sw for w in words) for code, sw in _STOPWORDS.items()}
    best = max(scores, key=lambda c: scores[c])
    return best if scores[best] >= 2 else None


def _primary_subtag(lang: str | None) -> str | None:
    return lang.split("-")[0].lower() if lang else None


# ------------------------------------------------------------------------------------- compliance
def deterministic_compliance(rules: PlacementRuleSet, ad: Ad, segments: tuple[VideoSegment, ...],
                             q_cues: tuple[str, ...] = ()) -> ComplianceVerdict:
    checks: list[str] = []
    unverified: list[str] = []
    ok = True
    fmt = ad.creative_format
    if rules.caption_only:
        passed = fmt == "text"
        checks.append(f"caption_only: format={fmt} -> {'pass' if passed else 'fail'}")
        ok &= passed
    if rules.required_cta:
        passed = (ad.cta or "").casefold() == rules.required_cta.casefold()
        checks.append(f"required_cta {rules.required_cta!r}: ad cta={ad.cta!r} -> {'pass' if passed else 'fail'}")
        ok &= passed
    if rules.max_images is not None:
        passed = fmt != "carousel" and len(ad.media_paths) <= rules.max_images
        checks.append(f"max_images {rules.max_images}: {len(ad.media_paths)} -> {'pass' if passed else 'fail'}")
        ok &= passed
    if rules.max_video_seconds is not None:
        if fmt == "video" and segments:
            played = max(s.segment_end_ms for s in segments) / Decimal(1000)
            passed = played <= rules.max_video_seconds
            checks.append(f"max_video_seconds {rules.max_video_seconds}: played {played}s -> {'pass' if passed else 'fail'}")
            ok &= passed
        elif fmt != "video":
            checks.append(f"max_video_seconds {rules.max_video_seconds}: not a video -> fail")
            ok = False
        else:
            unverified.append(f"max_video_seconds {rules.max_video_seconds}: no segment report for played window")
    if rules.required_copy_language:
        want = LANGUAGE_CODES.get(rules.required_copy_language, rules.required_copy_language.lower())
        got = detect_language(ad.ad_copy)
        if got is None:
            unverified.append(f"required_copy_language {rules.required_copy_language}: copy language undetermined")
        else:
            passed = got == want
            checks.append(f"required_copy_language {rules.required_copy_language}: copy={got} -> {'pass' if passed else 'fail'}")
            ok &= passed
    for cue in (*rules.required_cues, *q_cues):
        unverified.append(f"required_cue: {cue}")
    for ex in rules.excluded_creative:
        unverified.append(f"excluded_creative: {ex}")
    for un in rules.unparsed_placement_requirements:
        unverified.append(f"unparsed_placement_requirement: {un}")
    if rules.crop_top_pct is not None:
        unverified.append(f"crop_top_pct {rules.crop_top_pct}: requires the rendered crop")
    complies: bool | None = False if not ok else (None if unverified else True)
    return ComplianceVerdict(scope_id=rules.scope_id, ad_id=rules.ad_id, complies=complies, checks=tuple(checks),
                             unverified=tuple(unverified), source="deterministic")


# --------------------------------------------------------------------------------------- results
@dataclass
class AllocationResult:
    solver: str
    lines: list[AllocationLine]
    unallocated: int
    candidates: list[Candidate]
    excluded: dict[tuple[str, str], str]
    flags: list[str] = field(default_factory=list)
    choice: str | None = None


@dataclass(frozen=True)
class AllocationInputs:
    request: MarketingRequest
    metrics: tuple[MetricFact, ...]
    scopes: Mapping[str, CaseScope]                      # eligible scopes only
    caps: Mapping[tuple[str, str], AdCap]
    q: QuestionParams
    family: str
    modifiers: tuple[str, ...]
    ads: Mapping[str, Ad]
    rules: Mapping[tuple[str, str], PlacementRuleSet]
    compliance: Mapping[tuple[str, str], ComplianceVerdict]
    contribution_override: Mapping[tuple[str, str], Decimal]


def _efficiency(inp: AllocationInputs, m: MetricFact) -> Decimal:
    spend, n = m.spend_usd, Decimal(m.qualifying_outcomes or 0)
    if inp.request.objective == "cost_per_outcome":
        return -(spend / n)
    if inp.request.objective == "max_confirmed_outcomes":
        return n
    unit = unit_value(inp.request, m.ad_id, dict(inp.q.per_ad_contribution), inp.contribution_override.get((m.scope_id, m.ad_id)))
    return (unit * n - spend) / spend


def _exclusion(inp: AllocationInputs, m: MetricFact, *, settled_only: bool = False) -> str | None:
    if m.primary_status == "pending":
        return "primary pending (not fundable today)"
    if m.primary_status != "confirmed" or not m.qualifying_outcomes:
        return "no confirmed qualifying outcomes" if m.qualifying_outcomes == 0 else f"primary {m.primary_status}"
    if m.secondary_status == "partial_window":
        return "secondary covers a partial window"
    if m.secondary_status not in ("confirmed", "projected") or m.meets_limit is None:
        return f"secondary {m.secondary_status}"
    if settled_only and m.secondary_status != "confirmed":
        return "secondary not settled (rule requires the settled historical rate)"
    if m.meets_limit is False:
        return "secondary fails the limit"
    if inp.q.min_outcomes is not None and m.qualifying_outcomes < inp.q.min_outcomes:
        return f"below the {inp.q.min_outcomes}-outcome evidence threshold"
    key = (m.scope_id, m.ad_id)
    verdict = inp.compliance.get(key)
    if verdict is not None and verdict.complies is not True:
        return "creative non-compliant with the placement" if verdict.complies is False else \
            "awaiting creative verification (OPEN-7)"
    if "language_check" in inp.modifiers and (key not in inp.rules or not inp.rules[key].required_copy_language):
        want = _primary_subtag(inp.scopes[m.scope_id].language)
        got = detect_language(inp.ads[m.ad_id].ad_copy) if m.ad_id in inp.ads else None
        if want and want != "en" and got is not None and got != want:
            return f"copy language {got} does not match audience language {want}"
    assert is_fundable(m)
    return None


def _ad_cap(inp: AllocationInputs, key: tuple[str, str]) -> Decimal | None:
    cap = inp.caps.get(key)
    return None if cap is None else cap.cap_usd


def _delivery(inp: AllocationInputs, key: tuple[str, str]) -> str:
    return next(m.delivery_id for m in inp.metrics if (m.scope_id, m.ad_id) == key)


# -------------------------------------------------------------------------------------------- solve
def allocate(inp: AllocationInputs) -> AllocationResult:
    budget = Decimal(inp.request.budget_int)
    excluded: dict[tuple[str, str], str] = {}
    fundable: list[MetricFact] = []
    settled_only = inp.q.settled_secondary_required
    for m in inp.metrics:
        reason = _exclusion(inp, m, settled_only=settled_only)
        if reason:
            excluded[(m.scope_id, m.ad_id)] = reason
        else:
            fundable.append(m)
    if inp.q.booking_options:
        return _booking(inp, budget, excluded)
    block_keys = [k for k, c in inp.caps.items() if c.terms is not None and c.terms.block_price_usd is not None]
    if block_keys and (inp.family == "indivisible_block" or inp.q.block_rule):
        return _single_choice(inp, budget, fundable, excluded, kind="block")
    res_keys = [k for k, c in inp.caps.items() if c.terms is not None and c.terms.reservation_price_usd is not None]
    if res_keys and (inp.family == "full_budget_reservation" or inp.q.reservation_rule):
        return _single_choice(inp, budget, fundable, excluded, kind="reservation")
    return _greedy(inp, budget, fundable, excluded)


def _greedy(inp, budget, fundable, excluded) -> AllocationResult:
    left = budget
    room = {sid: s.max_spend_usd for sid, s in inp.scopes.items()}
    shared_room = inp.q.shared_cap_usd if inp.q.shared_cap_ads else None
    ranked = sorted(fundable, key=lambda m: (-_efficiency(inp, m), id_key(m.scope_id), id_key(m.ad_id)))
    lines: list[AllocationLine] = []
    cands: list[Candidate] = []
    flags: list[str] = []
    for rank, m in enumerate(ranked, start=1):
        key = (m.scope_id, m.ad_id)
        ad_cap = _ad_cap(inp, key)
        cands.append(Candidate(rank=rank, ad_id=m.ad_id, scope_id=m.scope_id, delivery_id=m.delivery_id,
                               efficiency=_efficiency(inp, m), scope_cap_usd=inp.scopes[m.scope_id].max_spend_usd,
                               ad_cap_usd=ad_cap))
        if left <= 0 or (inp.q.max_bookings is not None and len(lines) >= inp.q.max_bookings):
            continue
        limits = {"budget": left, "scope_cap": room[m.scope_id], "ad_limit": ad_cap}
        if shared_room is not None and m.ad_id in inp.q.shared_cap_ads:
            limits["shared_cap"] = shared_room
        present = {k: v for k, v in limits.items() if v is not None}
        binding = min(present, key=lambda k: present[k])
        amount = present[binding].to_integral_value(ROUND_FLOOR)
        if binding == "budget" and len(present) == 1:
            binding = "uncapped"
            flags.append(f"{key[0]}/{key[1]}:no_scope_or_ad_cap")
        if amount <= 0:
            continue
        cap = inp.caps.get(key)
        if cap is not None and cap.units_binding and binding == "ad_limit":
            flags.append(f"{key[0]}/{key[1]}:remaining_capacity_binding")
        lines.append(AllocationLine(ad_id=m.ad_id, scope_id=m.scope_id, amount_usd=int(amount),
                                    binding_constraint=binding, delivery_id=m.delivery_id))
        left -= amount
        if room[m.scope_id] is not None:
            room[m.scope_id] -= amount
        if "shared_cap" in limits:
            shared_room -= amount
    return AllocationResult("greedy", lines, int(left), cands, excluded, flags)


def _single_choice(inp, budget, fundable, excluded, *, kind: str) -> AllocationResult:
    """At most one full block (max projected outcomes) or one reservation (max net value, must be > 0)."""
    options = []
    flags: list[str] = []
    for m in fundable:
        key = (m.scope_id, m.ad_id)
        terms = inp.caps.get(key).terms if inp.caps.get(key) else None
        price = None if terms is None else (terms.block_price_usd if kind == "block" else terms.reservation_price_usd)
        if price is None:
            excluded.setdefault(key, f"no signed {kind} price in force")
            continue
        scope_cap = inp.scopes[m.scope_id].max_spend_usd
        if price > budget or (scope_cap is not None and price > scope_cap):
            excluded[key] = f"{kind} price {price} exceeds budget or scope cap"
            continue
        n = m.qualifying_outcomes
        if kind == "block":
            proj = int((price / m.spend_usd * n).to_integral_value(ROUND_FLOOR))
            score = (Decimal(proj), -price)
            options.append((score, m, price, proj, None))
        else:
            if terms.contribution_usd is None:
                excluded[key] = "reservation has no signed contribution"
                continue
            proj = int((price * n / m.spend_usd).to_integral_value(ROUND_FLOOR))
            net = (terms.contribution_usd - (inp.request.incentive_cost_usd or Decimal(0))) * proj - price
            options.append(((net, -price), m, price, proj, net))
    options.sort(key=lambda o: (o[0], -id_key(o[1].scope_id)[1], -id_key(o[1].ad_id)[1]), reverse=True)
    cands = [Candidate(rank=i, ad_id=o[1].ad_id, scope_id=o[1].scope_id, delivery_id=o[1].delivery_id,
                       efficiency=o[0][0], scope_cap_usd=inp.scopes[o[1].scope_id].max_spend_usd, ad_cap_usd=o[2])
             for i, o in enumerate(options, start=1)]
    for o in options:
        flags.append(f"{kind}:{o[1].scope_id}/{o[1].ad_id}:price={o[2]}:projected={o[3]}" + (f":net={o[4]}" if o[4] is not None else ""))
    if not options or (kind == "reservation" and options[0][4] <= 0):
        if options:
            flags.append("reservation: best net value is not positive; budget left unallocated")
        return AllocationResult(kind, [], int(budget), cands, excluded, flags, choice=None)
    _, m, price, proj, net = options[0]
    line = AllocationLine(ad_id=m.ad_id, scope_id=m.scope_id, amount_usd=int(price),
                          binding_constraint="block_price" if kind == "block" else "reservation_price",
                          delivery_id=m.delivery_id)
    return AllocationResult(kind, [line], int(budget - price), cands, excluded, flags, choice=f"{m.scope_id}/{m.ad_id}")


def _booking(inp, budget, excluded) -> AllocationResult:
    """Best subset of fixed options: each at most once, no overlapping (market, ad) legs, within budget, caps and
    the projected secondary rules (combined limit and optional per-market cap). Maximize orders, then spend less."""
    scope_by_market = {(s.region or "").casefold(): s for s in inp.scopes.values()}
    flags: list[str] = []
    valid: list[tuple[BookingOption, list[tuple[str, str, Decimal]]]] = []
    for opt in inp.q.booking_options:
        legs = []
        for ad, market, spend, *_ in opt.legs:
            scope = scope_by_market.get(market.casefold())
            if scope is None:
                flags.append(f"booking:{opt.key}: no eligible scope for market {market}")
                break
            key = (scope.scope_id, ad)
            cap = _ad_cap(inp, key)
            if (scope.max_spend_usd is not None and spend > scope.max_spend_usd) or (cap is not None and spend > cap):
                flags.append(f"booking:{opt.key}: {market} leg ${spend} exceeds caps")
                break
            legs.append((scope.scope_id, ad, spend))
        else:
            valid.append((opt, legs))
    best = None
    for r in range(1, len(valid) + 1):
        for combo in itertools.combinations(valid, r):
            keys = [(leg[0], leg[1]) for _, legs in combo for leg in legs]
            if len(keys) != len(set(keys)):
                continue  # overlapping buys
            spend = sum((o.spend for o, _ in combo), Decimal(0))
            if spend > budget:
                continue
            legs_all = [leg for o, _ in combo for leg in o.legs]
            if any(leg[4] is None for leg in legs_all):
                continue
            inst, unin = sum(leg[4] for leg in legs_all), sum(leg[5] for leg in legs_all)
            lim = inp.q.combined_projected_limit_pct or inp.request.secondary_limit_pct
            if inst == 0 or Decimal(100) * unin / inst > lim:
                continue
            if inp.q.per_market_secondary_cap_pct is not None and any(
                    Decimal(100) * leg[5] / leg[4] > inp.q.per_market_secondary_cap_pct for leg in legs_all):
                continue
            score = (sum(o.orders for o, _ in combo), -spend)
            if best is None or score > best[0]:
                best = (score, combo, inst, unin)
    if best is None:
        flags.append("booking: no feasible option set")
        return AllocationResult("booking_options", [], int(budget), [], excluded, flags)
    (orders, neg_spend), combo, inst, unin = best
    lines = [AllocationLine(ad_id=ad, scope_id=sid, amount_usd=int(spend), binding_constraint="booking_option",
                            delivery_id=_delivery(inp, (sid, ad))) for _, legs in combo for sid, ad, spend in legs]
    flags.append(f"booking: chose {[o.key for o, _ in combo]} orders={orders} projected_secondary={unin}/{inst}")
    return AllocationResult("booking_options", lines, int(budget + neg_spend), [], excluded, flags,
                            choice="+".join(o.key for o, _ in combo))

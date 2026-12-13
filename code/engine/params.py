"""Versioned regex parameter extraction with verbatim span anchoring (docs/architecture_spec.md §1.2, §2.3).

Two sources: the request `question` and visible `ad_limits.reason` text. Every sentence is classified by
the first template group that recognizes it:

* ``context``  — recognized boilerplate that carries no constraint (definitions, superseded notes, asks);
* ``param``    — a typed value (USD, count, date, days, percent, seconds) with the exact source span;
* ``rule``     — a creative / placement rule kept verbatim (required cue, excluded creative, CTA, language…).

A sentence is *residual* when it is constraint-bearing (amount, standalone number, date, or
must/only/at least) and no template recognized it — those are queued for optional LLM extraction (Step 9).
Digits inside tokens such as `Fold8` or `delivery_1963` are not treated as constraint numbers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Callable, Iterable, Literal

from schemas.evidence import ExtractedParam

PARAMS_VERSION = "params-v1"
Source = Literal["question", "ad_limit_reason"]
Unit = Literal["USD", "count", "date", "days", "percent", "seconds", "text"]

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
_MONTH_RX = "(" + "|".join(MONTHS) + ")"
WORD_NUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
            "nine": 9, "ten": 10}
_MONEY = r"\$([\d,]+(?:\.\d+)?)"
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"“‘(])")
CONSTRAINT = re.compile(r"\$\d|(?<![\w.])\d+(?:\.\d+)?%?(?![\w])|\d{4}-\d{2}-\d{2}|\b(?:must|only|at least)\b", re.I)
CTA_LABELS = ("Learn More", "Shop Now", "Install Now", "Download", "Sign Up", "Book Now", "Request a demo",
              "See Details", "Check trade-in value", "Schedule a test post", "Open the starter exercise",
              "Check availability", "Get Directions", "See available sizes", "See first-order offer",
              "Try the campaign exercise")
LANGUAGES = ("English", "Telugu", "Hindi", "Spanish", "Marathi", "Welsh", "Japanese", "Korean", "Vietnamese",
             "French", "German", "Dutch", "Swedish", "Portuguese")


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_SPLIT.split(text.replace("\r\n", "\n").replace("\n", " ")) if s.strip()]


def is_constraint_bearing(sentence: str) -> bool:
    return bool(CONSTRAINT.search(sentence))


def money(s: str) -> str:
    return str(Decimal(s.replace(",", "")))


def word_or_int(s: str) -> str:
    return str(WORD_NUM[s.lower()]) if s.lower() in WORD_NUM else str(int(s))


def resolve_month_day(month: str, day: str, as_of: date) -> date:
    """'January 31' relative to as_of: same year unless that lands > 60 days before as_of (then next year)."""
    d = date(as_of.year, MONTHS.index(month) + 1, int(day))
    return d.replace(year=d.year + 1) if d < as_of - timedelta(days=60) else d


# --------------------------------------------------------------------------------------- templates
@dataclass(frozen=True)
class _Ctx:
    source: Source
    source_ref: str
    as_of: date


Builder = Callable[[re.Match[str], _Ctx], list[tuple[str, str, Unit, date | None]]]


@dataclass(frozen=True)
class Template:
    id: str
    source: Source
    kind: Literal["context", "param", "rule"]
    pattern: re.Pattern[str]
    build: Builder | None = None


def _t(id_: str, source: Source, kind: str, pattern: str, build: Builder | None = None, flags: int = re.I) -> Template:
    return Template(f"{id_}@{PARAMS_VERSION}", source, kind, re.compile(pattern, flags), build)  # type: ignore[arg-type]


def _one(name: str, unit: Unit, conv: Callable[[str], str] = str, group: int = 1) -> Builder:
    return lambda m, c: [(name, conv(m.group(group)), unit, None)]


def _rule(name: str) -> Builder:
    return lambda m, c: [(name, m.string.strip(), "text", None)]


def _target_date(m: re.Match[str], c: _Ctx) -> list:
    return [("target_result_date", resolve_month_day(m.group(1), m.group(2), c.as_of).isoformat(), "date", None)]


def _shared_cap(m: re.Match[str], c: _Ctx) -> list:
    return [("shared_cap_usd", money(m.group(2)), "USD", date.fromisoformat(m.group(1)))]


def _per_ad_contrib(m: re.Match[str], c: _Ctx) -> list:
    eff = date.fromisoformat(m.group(1))
    return [(f"contribution_usd:{m.group(3)}", money(m.group(2)), "USD", eff),
            (f"contribution_usd:{m.group(5)}", money(m.group(4)), "USD", eff)]


def _per_arm(m: re.Match[str], c: _Ctx) -> list:
    out = [("per_arm_media_usd", money(m.group(1)), "USD", None)]
    out.append(("one_time_fees_usd", money(m.group(2)) if m.lastindex and m.lastindex >= 2 and m.group(2) else "0", "USD", None))
    return out


def _booking_option(m: re.Match[str], c: _Ctx) -> list:
    key = re.sub(r"[^a-z0-9]+", "_", m.group(1).lower()).strip("_")
    p = f"booking_option:{key}"
    return [(f"{p}:ad", m.group(3), "text", None), (f"{p}:market", m.group(4).strip(), "text", None),
            (f"{p}:spend_usd", money(m.group(2)), "USD", None), (f"{p}:orders", m.group(5), "count", None),
            (f"{p}:installs", m.group(6), "count", None), (f"{p}:uninstalls", m.group(7), "count", None)]


def _bundle(m: re.Match[str], c: _Ctx) -> list:
    p = "booking_option:bundle"
    return [(f"{p}:legs", "2", "count", None),
            (f"{p}:leg1_market", m.group(3), "text", None), (f"{p}:leg1_ad", m.group(4), "text", None),
            (f"{p}:leg1_spend_usd", money(m.group(2)), "USD", None), (f"{p}:leg1_orders", m.group(5), "count", None),
            (f"{p}:leg2_market", m.group(7), "text", None), (f"{p}:leg2_ad", m.group(8), "text", None),
            (f"{p}:leg2_spend_usd", money(m.group(6)), "USD", None), (f"{p}:leg2_orders", m.group(9), "count", None)]


def _bundle_sec(m: re.Match[str], c: _Ctx) -> list:
    p = "booking_option:bundle"
    return [(f"{p}:leg1_uninstalls", m.group(1), "count", None), (f"{p}:leg1_installs", m.group(2), "count", None),
            (f"{p}:leg2_uninstalls", m.group(4), "count", None), (f"{p}:leg2_installs", m.group(5), "count", None)]


def _cadence(m: re.Match[str], c: _Ctx) -> list:
    return [("recipients_per_arm", m.group(1), "count", None), ("available_per_arm", m.group(2), "count", None),
            ("assigned_per_arm_per_day", m.group(3), "count", None)]


def _slot_standard(m: re.Match[str], c: _Ctx) -> list:
    return [("slot:standard:total_cost_usd", money(m.group(1)), "USD", None),
            ("slot:standard:recipients_per_arm", m.group(2), "count", None),
            ("slot:standard:available_per_arm", m.group(3), "count", None),
            ("slot:standard:assigned_per_arm_per_day", m.group(4), "count", None)]


def _slot_accel(m: re.Match[str], c: _Ctx) -> list:
    return [("slot:accelerated:total_cost_usd", money(m.group(1)), "USD", None),
            ("slot:accelerated:recipients_per_arm", m.group(2), "count", None),
            ("slot:accelerated:assigned_per_arm_per_day", m.group(3), "count", None),
            ("slot:accelerated:available_per_arm", m.group(4), "count", None)]


def _start_month(m: re.Match[str], c: _Ctx) -> list:
    return [("start_date", resolve_month_day(m.group(1), m.group(2), c.as_of).isoformat(), "date", None)]


def _worst_cohort(m: re.Match[str], c: _Ctx) -> list:
    return [("audit_cohort_size", m.group(1), "count", None), ("audit_adjudicated", m.group(2), "count", None),
            ("audit_unresolved", word_or_int(m.group(3)), "count", None)]


def _worst_rule(m: re.Match[str], c: _Ctx) -> list:
    return [("audit_max_add_per_unresolved", word_or_int(m.group(1)), "count", None),
            ("audit_denominator", m.group(2), "count", None)]


def _worst_obs(m: re.Match[str], c: _Ctx) -> list:
    return [("audit_events_adjudicated", m.group(1), "count", None), ("audit_adjudicated_check", m.group(2), "count", None)]


def _cta(m: re.Match[str], c: _Ctx) -> list:
    for label in CTA_LABELS:
        if re.search(rf"\b{re.escape(label)}\b", m.string, re.I):
            return [("required_cta", label, "text", None)]
    return []


QUESTION_TEMPLATES: tuple[Template, ...] = (
    # -- context (recognized, no constraint) ---------------------------------------------------------
    _t("q.outcome_definition", "question", "context",
       r"^(?:Count|Credit|Only (?:eligible|confirmed)|An? [\w\- ]+ (?:order|claim|workspace|download|household)? ?counts?|"
       r"The general and finance guides each count|A workspace counts|A gift claim counts|A first app order counts|"
       r"An Air Monarch IV order counts|Treat an?)\b"),
    _t("q.plan_before_deadline", "question", "context", r"wants a plan before the booking deadline"),
    _t("q.task_ask", "question", "context",
       r"\b(?:say|which|what) .*\bmust (?:be displayed|be retained|survive)|can we use the existing gallery or only|"
       r"even if the better sales result cannot ship|corrected retry can count|account-wide \d+(?:\.\d+)?% rate|"
       r"assume no new reports after the request cutoff|text-only A/B test|must commit today\S* budget"),
    _t("q.single_booking", "question", "param",
       r"can reserve only one|can take one [\w\- ]+ booking|must reserve one [\w\- ]+ creative",
       lambda m, c: [("max_bookings", "1", "count", None)]),
    # -- params ------------------------------------------------------------------------------------------
    _t("q.reference_extract", "question", "param", r"Use (delivery_\d+) as the reference extract",
       _one("reference_delivery", "text")),
    _t("q.budget_mention", "question", "param",
       r"(?:the last|has|the next|split|one more|with|reserve the)\s+" + _MONEY, _one("budget_mention_usd", "USD", money)),
    _t("q.min_outcomes", "question", "param", r"Require at least (\d+) confirmed outcomes before funding an unproven option",
       _one("min_outcomes", "count")),
    _t("q.zero_gate", "question", "param",
       r"Recommend a follow-up creative test for (ad_\d+) only if the current cohort has a settled count of zero",
       _one("zero_count_gate_ad", "text")),
    _t("q.shared_cap_ads", "question", "param", r"The shared cap covers (ad_\d+) and (ad_\d+) together",
       lambda m, c: [("shared_cap_ads", f"{m.group(1)},{m.group(2)}", "text", None)]),
    _t("q.shared_cap_value", "question", "param",
       r"The shared cap published and effective on (\d{4}-\d{2}-\d{2}) (?:was|is) " + _MONEY, _shared_cap),
    _t("q.audit_floor", "question", "param", r"The audited rate must be at least (\d+(?:\.\d+)?)%",
       _one("audit_floor_pct", "percent")),
    _t("q.audit_denominator", "question", "param", r"^Divide audited .+ by all audited .+",
       lambda m, c: [("audit_denominator_note", m.group(0).strip(), "text", None)]),
    _t("q.caps_rate", "question", "param", r"caps the [\w\- ]+? rate at (\d+(?:\.\d+)?)%",
       _one("secondary_limit_restated_pct", "percent")),
    _t("q.per_arm", "question", "param",
       r"requires at least " + _MONEY + r" of media per arm(?: plus a one-time " + _MONEY + r" setup fee)?", _per_arm),
    _t("q.per_arm_each", "question", "param", r"experiment at " + _MONEY + r" of media for each arm", _per_arm),
    _t("q.per_arm_minimum", "question", "param", _MONEY + r"-per-arm minimum", _per_arm),
    _t("q.per_ad_contribution", "question", "param",
       r"The signed contribution terms published and effective on (\d{4}-\d{2}-\d{2}) are " + _MONEY +
       r" per qualifying unit for (ad_\d+) and " + _MONEY + r" for (ad_\d+)", _per_ad_contrib),
    _t("q.target_date", "question", "param",
       r"(?:report|settle|settled result|readout|result deadline|review is on|have a result)\D{0,40}?" + _MONTH_RX + r" (\d{1,2})\b|"
       r"\b" + _MONTH_RX + r" (\d{1,2}) (?:result deadline|readout)",
       lambda m, c: _target_date(re.search(_MONTH_RX + r" (\d{1,2})", m.group(0)), c)),
    _t("q.booking_option", "question", "param",
       r"([A-Z][\w\- ]+?): spend " + _MONEY + r" on (ad_\d+) in ([A-Z][\w ]+?) for (\d+) qualifying orders from (\d+) "
       r"installs with (\d+) expected uninstalls?", _booking_option, flags=0),
    _t("q.bundle", "question", "param",
       r"(Two-market bundle): spend " + _MONEY + r" on ([A-Z]\w+) (ad_\d+) for (\d+) qualifying orders and " + _MONEY +
       r" on ([A-Z]\w+) (ad_\d+) for (\d+)", _bundle, flags=0),
    _t("q.bundle_secondary", "question", "param",
       r"The bundle projects (\d+) uninstalls? from (\d+) (\w+) installs and (\d+) from (\d+) (\w+) installs", _bundle_sec),
    _t("q.combined_limit", "question", "param",
       r"Apply the (\d+(?:\.\d+)?)% secondary limit to the rollout using its combined projected",
       _one("combined_projected_limit_pct", "percent")),
    _t("q.no_prorate", "question", "rule", r"cannot be prorated|Buy each option at most once|overlaps both standalone buys",
       _rule("booking_option_rule")),
    _t("q.per_market_cap", "question", "param", r"There is also an? (\d+(?:\.\d+)?)% ([\w\- ]+?) cap in every funded market",
       lambda m, c: [("per_market_secondary_cap_pct", m.group(1), "percent", None),
                     ("per_market_secondary_cap_metric", m.group(2), "text", None)]),
    _t("q.worst_cohort", "question", "param",
       r"covers a fixed (\d+)-\w+ cohort: (\d+) have been adjudicated and (\w+) are unresolved", _worst_cohort),
    _t("q.worst_rule", "question", "param",
       r"each unresolved \w+ can add at most (\w+) \w+ and that the denominator stays (\d+)", _worst_rule),
    _t("q.worst_obs", "question", "param", r"records (\d+) \w+ among the (\d+) adjudicated", _worst_obs),
    _t("q.worst_limit", "question", "param", r"worst-case rate to be at or below the (\d+(?:\.\d+)?)% limit",
       _one("worst_case_limit_pct", "percent")),
    _t("q.crop", "question", "param", r"display only the top (\d+(?:\.\d+)?)% of the image",
       _one("crop_top_pct", "percent")),
    _t("q.full_image", "question", "rule", r"must run in full", _rule("required_cue")),
    _t("q.no_alternate", "question", "rule", r"No alternate artwork, crop, or text-only version is approved",
       _rule("excluded_creative")),
    _t("q.required_creative", "question", "rule", r"Placement approval requires the shipped creative to use .+",
       _rule("required_cue")),
    _t("q.block_rule", "question", "rule",
       r"Book at most one complete block|No partial blocks|For each block, divide|Round the projected count down",
       _rule("block_rule")),
    _t("q.reservation_rule", "question", "rule",
       r"reservations are full-budget alternatives|Use at most one and leave the budget unallocated|"
       r"project whole qualifying outcomes|subtract the per-order incentive", _rule("reservation_rule")),
    _t("q.settled_secondary", "question", "rule", r"Use the settled historical secondary rate", _rule("settled_secondary_rule")),
    _t("q.spend_all_checks", "question", "rule", r"Spend only if both safety checks pass", _rule("all_checks_rule")),
)

REASON_TEMPLATES: tuple[Template, ...] = (
    # -- context ------------------------------------------------------------------------------------------
    _t("r.boilerplate", "ad_limit_reason", "context",
       r"^(?:Placement approval for this variant and segment|Current signed spend clearance for this placement|"
       r"Current approved ceiling for this delivery line|Preliminary slot spec superseded by the signed handoff|"
       r"Signed trafficking handoff for both trial variants|The approved package uses the delivered ad|"
       r"Availability is local and cannot be transferred|Approved local backup capacity|Earlier provisional allocation limit|"
       r"Provisional clearance before the placement review|Signed placement clearance for the current rollout|"
       r"Check the media as served|A preview master is available|Cross-check this unit against the same placement sign-off|"
       r"Earlier provisional booking quote|The signed quote supersedes it|Capacity is already included in the quote|"
       r"Use these terms for this reservation only|This is the full block price|Provisional allocation before review of|"
       r"Updated operations approval for|Next allocation window|Next release for|Next booking proposal|"
       r"Next-cycle finance revision|Signed Northeast rollout clearance|Compute the result date by adding|"
       r"The start date is day zero|The slots are mutually exclusive|Both slots attach to this general PDF|"
       r"The audience roster had not been deduplicated|Apply the limit to the footage that actually played|"
       r"Seattle mobile video clearance|The existing booth cut remains approved|Rate-card renewal is still pending|"
       r"This renewal is for|The full-length presentation is approved|Both historical arms used|The first quote was for|"
       r"This awareness placement is for|The working draft still describes|Provider-monitoring follow-up only|"
       r"Preliminary art request was for|The provisional layout was for|The mock-up initially used|"
       r"The initial request was for|Preliminary inventory assumed|The earlier pickup brief requested|"
       r"The preliminary quote assumed|The initial order called for|The unsigned version assumed|"
       r"Direct dealer-calendar bookings are a separate placement|An ingredient inset is fine|The picture may carry|"
       r"Talent window for the live postal booth is cleared|The destination remains|"
       r"The destination and the reported qualifying event remain|Swipe inventory is signed for|"
       r"Provisional accelerated quote|A shared image and \w+ button do not establish body-copy language)"),
    # -- structured params --------------------------------------------------------------------------------
    _t("r.stated_cap", "ad_limit_reason", "param",
       r"(?:cleared up to|supports only|can support) " + _MONEY + r" of additional spend",
       _one("stated_cap_usd", "USD", money)),
    _t("r.closed", "ad_limit_reason", "param", r"has no remaining eligible appointments",
       lambda m, c: [("stated_cap_usd", "0", "USD", None)]),
    _t("r.block", "ad_limit_reason", "param", r"Signed indivisible booking for the next flight: " + _MONEY + r" total",
       _one("block_price_usd", "USD", money)),
    _t("r.indivisible", "ad_limit_reason", "rule", r"^No partial placement", _rule("indivisible_rule")),
    _t("r.finance_price", "ad_limit_reason", "param", r"Signed account finance terms for this full " + _MONEY + r" booking",
       _one("reservation_price_usd", "USD", money)),
    _t("r.contribution", "ad_limit_reason", "param", r"Contribution is " + _MONEY + r" per qualifying order",
       _one("contribution_usd", "USD", money)),
    _t("r.media_floor", "ad_limit_reason", "param",
       r"media floor is " + _MONEY + r" for each arm and the experiment readout setup is " + _MONEY + r" once", _per_arm),
    _t("r.media_no_setup", "ad_limit_reason", "param", r"Media is " + _MONEY + r" per arm with no setup charge", _per_arm),
    _t("r.cadence_book", "ad_limit_reason", "param",
       r"Each arm must book (\d+) distinct eligible recipients, with (\d+) available per arm in total and (\d+) assigned per arm per day",
       _cadence),
    _t("r.cadence_slot", "ad_limit_reason", "param",
       r"The slot takes (\d+) unique eligible people per arm, with (\d+) available per arm and room to assign (\d+) per arm each day",
       _cadence),
    _t("r.review_days", "ad_limit_reason", "param", r"[Aa]llow (\w+) (?:more )?days after delivery",
       _one("review_days", "days", word_or_int)),
    _t("r.start_slot", "ad_limit_reason", "param", r"test slot is " + _MONTH_RX + r" (\d{1,2})", _start_month),
    _t("r.start_iso", "ad_limit_reason", "param", r"clearance for the new overlay begins (\d{4}-\d{2}-\d{2})",
       _one("start_date", "date")),
    _t("r.start_month", "ad_limit_reason", "param", r"^Start " + _MONTH_RX + r" (\d{1,2})", _start_month),
    _t("r.slot_standard", "ad_limit_reason", "param",
       r"Standard costs " + _MONEY + r" total, needs (\d+) assigned users per arm, has (\d+) available per arm in total, "
       r"and delivers (\d+) per arm per day", _slot_standard),
    _t("r.slot_accelerated", "ad_limit_reason", "param",
       r"Accelerated costs " + _MONEY + r" total, needs (\d+) per arm, can deliver (\d+) per arm per day, and has (\d+) "
       r"approved unique users per arm", _slot_accel),
    _t("r.max_seconds", "ad_limit_reason", "param", r"maximum (\d+(?:\.\d+)?)-second video slot",
       _one("max_video_seconds", "seconds")),
    _t("r.caption_only", "ad_limit_reason", "param",
       r"caption-only placement|send no attached image or video|temporary text placement",
       lambda m, c: [("caption_only", "true", "text", None)]),
    _t("r.motion_paused", "ad_limit_reason", "rule", r"Motion inventory is paused", _rule("excluded_creative")),
    _t("r.one_image", "ad_limit_reason", "param", r"accepts exactly one image", lambda m, c: [("max_images", "1", "count", None)]),
    _t("r.crop", "ad_limit_reason", "param", r"top (\d+(?:\.\d+)?)% of its height", _one("crop_top_pct", "percent")),
    _t("r.language", "ad_limit_reason", "param", r"\b(" + "|".join(LANGUAGES) + r") body copy",
       _one("required_copy_language", "text")),
    _t("r.cta", "ad_limit_reason", "param",
       r"\b(?:uses|requires|Keep the [\w\- ]+|with|use)\s+(?:the\s+)?(?:" + "|".join(re.escape(x) for x in CTA_LABELS) + r")\b", _cta),
    _t("r.other_market", "ad_limit_reason", "rule", r"names the other market", _rule("excluded_creative")),
    # -- generic creative rules (kept verbatim for Tier C judgement) -----------------------------------------
    _t("r.excluded", "ad_limit_reason", "rule",
       r"\b(?:cannot|excluded|outside|not approved|insufficient|does not satisfy|do not|not in this booking|"
       r"is not the accepted|booked separately|does not count|does not establish)\b", _rule("excluded_creative")),
    _t("r.required", "ad_limit_reason", "rule",
       r"\b(?:must|requires?|needs?|keep|show|shows|cleared only|cleared the|is cleared for|is the only approved|"
       r"is reserved for|use the|use a|start on|during the first second|only cleared|can safely show|"
       r"is the version cleared|reserve only|match the visible|stay as served|is available if)\b", _rule("required_cue")),
)


_NON_CREATIVE_PARAM_TEMPLATES = ("r.stated_cap", "r.closed", "r.block", "r.finance_price", "r.contribution", "r.media_floor",
                                 "r.media_no_setup", "r.cadence_", "r.review_days", "r.start_", "r.slot_")


# ------------------------------------------------------------------------------------------- extraction
@dataclass
class Extraction:
    source: Source
    source_ref: str
    params: list[ExtractedParam] = field(default_factory=list)
    recognized: list[tuple[str, str]] = field(default_factory=list)      # (sentence, template ids)
    residual: list[str] = field(default_factory=list)                    # constraint-bearing, unrecognized
    unrecognized_plain: list[str] = field(default_factory=list)          # not constraint-bearing, unrecognized

    def first(self, name: str) -> ExtractedParam | None:
        return next((p for p in self.params if p.name == name), None)

    def all(self, name: str) -> list[ExtractedParam]:
        return [p for p in self.params if p.name == name]

    def with_prefix(self, prefix: str) -> list[ExtractedParam]:
        return [p for p in self.params if p.name.startswith(prefix)]


def extract(text: str, source: Source, source_ref: str, as_of: date) -> Extraction:
    templates = QUESTION_TEMPLATES if source == "question" else REASON_TEMPLATES
    ctx = _Ctx(source, source_ref, as_of)
    out = Extraction(source, source_ref)
    for sentence in split_sentences(text):
        hits: list[str] = []
        context = [t for t in templates if t.kind == "context" and t.pattern.search(sentence)]
        if context:
            out.recognized.append((sentence, context[0].id))
            continue
        for t in templates:
            if t.kind == "context":
                continue
            m = t.pattern.search(sentence)
            if not m:
                continue
            built = t.build(m, ctx) if t.build else []
            if t.id.startswith(("r.excluded", "r.required")) and any(
                    h.startswith(("r.excluded", "r.required") + _NON_CREATIVE_PARAM_TEMPLATES) for h in hits):
                continue  # one generic creative rule per sentence; never on test/price/cap sentences
            hits.append(t.id)
            for name, value, unit, eff in built:
                span = m.group(0) if t.kind == "param" else sentence
                out.params.append(ExtractedParam(name=name, value=value, unit=unit, source=source, source_ref=source_ref,
                                                 span=span, effective_on=eff, extracted_by="regex", template_id=t.id))
        if hits:
            out.recognized.append((sentence, ",".join(hits)))
        elif is_constraint_bearing(sentence):
            out.residual.append(sentence)
        else:
            out.unrecognized_plain.append(sentence)
    return out


# ------------------------------------------------------------------------------------- typed resolution
def _dec(p: ExtractedParam | None) -> Decimal | None:
    return None if p is None else Decimal(p.value)


def _int(p: ExtractedParam | None) -> int | None:
    return None if p is None else int(Decimal(p.value))


@dataclass(frozen=True)
class BookingOption:
    key: str
    legs: tuple[tuple[str, str, Decimal, int, int | None, int | None], ...]   # (ad, market, spend, orders, installs, uninstalls)

    @property
    def spend(self) -> Decimal:
        return sum((leg[2] for leg in self.legs), Decimal(0))

    @property
    def orders(self) -> int:
        return sum(leg[3] for leg in self.legs)


@dataclass(frozen=True)
class WorstCaseAudit:
    cohort: int
    adjudicated: int
    unresolved: int
    events: int
    max_add_per_unresolved: int
    denominator: int
    limit_pct: Decimal | None

    @property
    def best_pct(self) -> Decimal:
        return Decimal(100) * self.events / self.denominator

    @property
    def worst_pct(self) -> Decimal:
        return Decimal(100) * (self.events + self.unresolved * self.max_add_per_unresolved) / self.denominator


@dataclass(frozen=True)
class QuestionParams:
    extraction: Extraction
    min_outcomes: int | None
    zero_count_gate_ad: str | None
    shared_cap_ads: tuple[str, ...]
    shared_cap_usd: Decimal | None
    shared_cap_param: ExtractedParam | None
    per_arm_media_usd: Decimal | None
    one_time_fees_usd: Decimal | None
    per_ad_contribution: dict[str, Decimal]
    target_result_date: date | None
    max_bookings: int | None
    booking_options: tuple[BookingOption, ...]
    combined_projected_limit_pct: Decimal | None
    per_market_secondary_cap_pct: Decimal | None
    worst_case: WorstCaseAudit | None
    crop_top_pct: Decimal | None
    required_cues: tuple[str, ...]
    excluded_creative: tuple[str, ...]
    block_rule: bool
    reservation_rule: bool
    settled_secondary_required: bool
    audit_floor_pct: Decimal | None
    reference_delivery: str | None
    budget_mentions: tuple[Decimal, ...]


def resolve_question(question: str, case_id: str, as_of: date) -> QuestionParams:
    ex = extract(question, "question", case_id, as_of)
    caps = [p for p in ex.all("shared_cap_usd") if p.effective_on is not None and p.effective_on <= as_of]
    cap = max(caps, key=lambda p: p.effective_on) if caps else None
    contrib: dict[str, tuple[date, Decimal]] = {}
    for p in ex.with_prefix("contribution_usd:"):
        if p.effective_on is not None and p.effective_on <= as_of:
            ad = p.name.split(":", 1)[1]
            if ad not in contrib or p.effective_on >= contrib[ad][0]:
                contrib[ad] = (p.effective_on, Decimal(p.value))
    options: list[BookingOption] = []
    keys = sorted({p.name.split(":")[1] for p in ex.with_prefix("booking_option:")})
    for key in keys:
        vals = {p.name.split(":", 2)[2]: p.value for p in ex.with_prefix(f"booking_option:{key}:")}
        if key == "bundle":
            legs = tuple((vals[f"leg{i}_ad"], vals[f"leg{i}_market"], Decimal(vals[f"leg{i}_spend_usd"]),
                          int(vals[f"leg{i}_orders"]), int(vals[f"leg{i}_installs"]) if f"leg{i}_installs" in vals else None,
                          int(vals[f"leg{i}_uninstalls"]) if f"leg{i}_uninstalls" in vals else None) for i in (1, 2))
        else:
            legs = ((vals["ad"], vals["market"], Decimal(vals["spend_usd"]), int(vals["orders"]), int(vals["installs"]),
                     int(vals["uninstalls"])),)
        options.append(BookingOption(key, legs))
    worst = None
    if ex.first("audit_cohort_size") and ex.first("audit_max_add_per_unresolved") and ex.first("audit_events_adjudicated"):
        worst = WorstCaseAudit(cohort=_int(ex.first("audit_cohort_size")), adjudicated=_int(ex.first("audit_adjudicated")),
                               unresolved=_int(ex.first("audit_unresolved")),
                               events=_int(ex.first("audit_events_adjudicated")),
                               max_add_per_unresolved=_int(ex.first("audit_max_add_per_unresolved")),
                               denominator=_int(ex.first("audit_denominator")),
                               limit_pct=_dec(ex.first("worst_case_limit_pct")))
    shared_ads = tuple(ex.first("shared_cap_ads").value.split(",")) if ex.first("shared_cap_ads") else ()
    tgt = ex.first("target_result_date")
    return QuestionParams(
        extraction=ex, min_outcomes=_int(ex.first("min_outcomes")),
        zero_count_gate_ad=ex.first("zero_count_gate_ad").value if ex.first("zero_count_gate_ad") else None,
        shared_cap_ads=shared_ads, shared_cap_usd=_dec(cap), shared_cap_param=cap,
        per_arm_media_usd=_dec(ex.first("per_arm_media_usd")), one_time_fees_usd=_dec(ex.first("one_time_fees_usd")),
        per_ad_contribution={k: v for k, (_, v) in contrib.items()},
        target_result_date=date.fromisoformat(tgt.value) if tgt else None,
        max_bookings=_int(ex.first("max_bookings")), booking_options=tuple(options),
        combined_projected_limit_pct=_dec(ex.first("combined_projected_limit_pct")),
        per_market_secondary_cap_pct=_dec(ex.first("per_market_secondary_cap_pct")), worst_case=worst,
        crop_top_pct=_dec(ex.first("crop_top_pct")),
        required_cues=tuple(p.value for p in ex.all("required_cue")),
        excluded_creative=tuple(p.value for p in ex.all("excluded_creative")),
        block_rule=bool(ex.all("block_rule")), reservation_rule=bool(ex.all("reservation_rule")),
        settled_secondary_required=bool(ex.all("settled_secondary_rule")),
        audit_floor_pct=_dec(ex.first("audit_floor_pct")),
        reference_delivery=ex.first("reference_delivery").value if ex.first("reference_delivery") else None,
        budget_mentions=tuple(Decimal(p.value) for p in ex.all("budget_mention_usd")))


@dataclass(frozen=True)
class LimitTerms:
    """Structured terms from one in-force ad_limits.reason."""
    extraction: Extraction
    block_price_usd: Decimal | None
    reservation_price_usd: Decimal | None
    contribution_usd: Decimal | None
    stated_cap_usd: Decimal | None
    per_arm_media_usd: Decimal | None
    one_time_fees_usd: Decimal | None
    recipients_per_arm: int | None
    available_per_arm: int | None
    assigned_per_arm_per_day: int | None
    review_days: int | None
    start_date: date | None
    slot_options: tuple[dict[str, Decimal], ...]
    caption_only: bool
    max_video_seconds: Decimal | None
    max_images: int | None
    crop_top_pct: Decimal | None
    required_cta: str | None
    required_copy_language: str | None
    required_cues: tuple[str, ...]
    excluded_creative: tuple[str, ...]
    unparsed: tuple[str, ...]


def resolve_reason(reason: str, limit_id: str, as_of: date) -> LimitTerms:
    ex = extract(reason, "ad_limit_reason", limit_id, as_of)
    slots = []
    for label in ("standard", "accelerated"):
        vals = {p.name.rsplit(":", 1)[1]: Decimal(p.value) for p in ex.with_prefix(f"slot:{label}:")}
        if vals:
            slots.append({"label": label, **vals})  # type: ignore[dict-item]
    start = ex.first("start_date")
    return LimitTerms(
        extraction=ex, block_price_usd=_dec(ex.first("block_price_usd")),
        reservation_price_usd=_dec(ex.first("reservation_price_usd")), contribution_usd=_dec(ex.first("contribution_usd")),
        stated_cap_usd=_dec(ex.first("stated_cap_usd")), per_arm_media_usd=_dec(ex.first("per_arm_media_usd")),
        one_time_fees_usd=_dec(ex.first("one_time_fees_usd")), recipients_per_arm=_int(ex.first("recipients_per_arm")),
        available_per_arm=_int(ex.first("available_per_arm")),
        assigned_per_arm_per_day=_int(ex.first("assigned_per_arm_per_day")), review_days=_int(ex.first("review_days")),
        start_date=date.fromisoformat(start.value) if start else None, slot_options=tuple(slots),
        caption_only=bool(ex.first("caption_only")), max_video_seconds=_dec(ex.first("max_video_seconds")),
        max_images=_int(ex.first("max_images")), crop_top_pct=_dec(ex.first("crop_top_pct")),
        required_cta=ex.first("required_cta").value if ex.first("required_cta") else None,
        required_copy_language=ex.first("required_copy_language").value if ex.first("required_copy_language") else None,
        required_cues=tuple(dict.fromkeys(p.value for p in ex.all("required_cue"))),
        excluded_creative=tuple(dict.fromkeys(p.value for p in ex.all("excluded_creative"))),
        unparsed=tuple(ex.residual))


def coverage(extractions: Iterable[Extraction]) -> dict[str, int]:
    exs = list(extractions)
    return {"texts": len(exs), "sentences": sum(len(e.recognized) + len(e.residual) + len(e.unrecognized_plain) for e in exs),
            "recognized": sum(len(e.recognized) for e in exs), "residual": sum(len(e.residual) for e in exs),
            "texts_with_residual": sum(bool(e.residual) for e in exs),
            "unrecognized_non_constraint": sum(len(e.unrecognized_plain) for e in exs)}

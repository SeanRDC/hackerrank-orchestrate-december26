"""Cache-friendly prompt builder (spec §4.2, §5.3; Step 8 token budget).

* **System prefix** = ``_rules.txt`` + ``tier_{a,b,c}.txt`` (or ``repair.txt``): static bytes per role, no
  timestamps, no case data → Groq prompt-cache hits across cases of one role. Versions are content hashes.
* **User turn** = ``<task family=… tier=…/>`` + ``<untrusted_data>`` holding one compact, key-sorted JSON fact
  object, XML-escaped (``& < >``). Every number the model may use is in it; nothing else is.
* Quarantined texts (prompt-guard verdict) are replaced by ``"[withheld: failed screening]"``.
* Media facts get short keys (``m1``…) so Tier C compliance judgements can be checked against them.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from pydantic import BaseModel

from data.visibility import id_key
from schemas.evidence import EvidenceBundle, MediaFact
from schemas.llm import TierAOut, TierBOut, TierCOut, wire_schema

from .redaction import redact_text

PROMPT_DIR = Path(__file__).resolve().parents[1] / "config" / "prompts"
ROLE_OF_TIER = {"A": "narrate", "B": "reason", "C": "creative"}
SCHEMA_OF_TIER: Mapping[str, type[BaseModel]] = {"A": TierAOut, "B": TierBOut, "C": TierCOut}
WITHHELD = "[withheld: failed screening]"
SMALL_COUNTS = frozenset({"0", "1", "2", "3"})       # "2 arms", "1 change": counting words, not metric claims
TEST_RE = re.compile(r"\b(?:test|experiment|a/b|split)\b", re.I)
MAX_MEDIA_LINES = 8
MAX_LINE = 140
MAX_MEDIA_LINE = 100
MAX_SEGMENTS = 4


def _read(name: str) -> str:
    return (PROMPT_DIR / name).read_text(encoding="utf-8").replace("\r\n", "\n").strip()


@lru_cache(maxsize=None)
def system_prompt(kind: str) -> str:
    """kind ∈ {A, B, C, repair}: byte-identical for every case of that role."""
    body = _read("repair.txt") if kind == "repair" else _read(f"tier_{kind.lower()}.txt")
    return _read("_rules.txt") + "\n\n" + body


@lru_cache(maxsize=None)
def prompt_versions() -> dict[str, str]:
    return {k: hashlib.sha256(system_prompt(k).encode()).hexdigest()[:12] for k in ("A", "B", "C", "repair")}


def xml_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def compact(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _num(x: Any) -> Any:
    if x is None or isinstance(x, (int, str, bool)):
        return x
    f = float(x)
    return int(f) if f.is_integer() else round(f, 2)


def _clip(text: str | None, n: int = MAX_LINE) -> str:
    t = " ".join((text or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


@dataclass
class PromptPack:
    tier: str
    role: str
    schema: type[BaseModel]
    facts: dict[str, Any]
    media_keys: dict[str, MediaFact] = field(default_factory=dict)
    media_ad: dict[str, str] = field(default_factory=dict)        # key -> ad_id

    def user_text(self) -> str:
        fam = self.facts["case"]["family"]
        return (f'<task family="{fam}" tier="{self.tier}"/>\n<untrusted_data>\n{xml_escape(compact(self.facts))}\n'
                f"</untrusted_data>")

    def messages(self) -> list[dict[str, str]]:
        return [{"role": "system", "content": system_prompt(self.tier)}, {"role": "user", "content": self.user_text()}]

    def repair_messages(self, previous: Mapping[str, Any], issues: Sequence[str]) -> list[dict[str, str]]:
        body = (self.user_text() + "\n<previous_answer>\n" + xml_escape(compact(previous)) + "\n</previous_answer>\n"
                "<issues>\n" + "\n".join(f"- {xml_escape(i)}" for i in issues) + "\n</issues>")
        return [{"role": "system", "content": system_prompt("repair")}, {"role": "user", "content": body}]

    def est_tokens(self, chars_per_token: float = 3.5) -> dict[str, int]:
        sys_t = len(system_prompt(self.tier)) / chars_per_token
        usr_t = len(self.user_text()) / chars_per_token
        sch_t = len(compact(wire_schema(self.schema))) / chars_per_token
        return {"system": round(sys_t), "user": round(usr_t), "schema": round(sch_t)}


def wants_test(question: str, bundle: EvidenceBundle) -> bool:
    return bool(bundle.test_options) or bool(TEST_RE.search(question))


def _metric_row(m) -> list[Any]:
    p = "pending" if m.primary_status in ("pending", "unavailable") else f"{_num(m.primary_value)} {m.primary_status}"
    s = (m.secondary_status if m.secondary_value is None else f"{_num(m.secondary_value)} {m.secondary_status}")
    row = [m.scope_id, m.ad_id, _num(m.spend_usd), m.qualifying_outcomes, p, s, m.meets_limit]
    if m.secondary_settles_on and m.secondary_status != "confirmed":
        row.append(f"settles {m.secondary_settles_on}")
    return row


def build_pack(bundle: EvidenceBundle, *, question_allowed: bool = True, allowed_text: Mapping[str, bool] | None = None,
               media: Mapping[str, Sequence[MediaFact]] | None = None, ads: Mapping[str, Any] | None = None,
               segments: Mapping[str, Any] | None = None, tier: str | None = None,
               scopes: Mapping[str, Any] | None = None) -> PromptPack:
    """Compact per-case facts. ``allowed_text[label]`` False ⇒ that untrusted text is withheld."""
    tier = tier or bundle.triage.tier
    req = bundle.request
    ok = (lambda label: True) if allowed_text is None else (lambda label: allowed_text.get(label, True))
    question = req.question if question_allowed else WITHHELD
    facts: dict[str, Any] = {
        "case": {"id": bundle.case_id, "family": bundle.triage.family, "objective": req.objective,
                 "event": req.success_event, "budget": req.budget_int, "as_of": req.as_of.isoformat(),
                 "deadline": req.decision_deadline.isoformat(),
                 "secondary": f"{req.secondary_metric} {req.secondary_operator} {_num(req.secondary_limit_pct)}"},
        "q": question,
        "plan": [[x.scope_id, x.ad_id, x.amount_usd, x.binding_constraint] for x in bundle.rollout],
        "unallocated": bundle.unallocated_usd,
        "allocated": sum(x.amount_usd for x in bundle.rollout),
        "metric_columns": ["scope", "ad", "spend_usd", "outcomes", req.objective, f"{req.secondary_metric}_pct",
                           "meets_limit"],
        "metrics": [_metric_row(m) for m in bundle.metrics][:14],
    }
    excluded = [f.removeprefix("excluded:") for f in bundle.flags if f.startswith("excluded:")
                and not (tier == "C" and "awaiting creative verification" in f)]   # implied by placements_to_judge
    if excluded:
        facts["excluded"] = [_clip(e, 110) for e in excluded[:8]]
    if scopes:                                   # place names, so the model never guesses which scope is where
        used = list(dict.fromkeys([*(x.scope_id for x in bundle.rollout), *(m.scope_id for m in bundle.metrics)]))
        facts["scope_labels"] = {sid: _clip(" ".join(p for p in (scopes[sid].region or scopes[sid].country,
                                                                    scopes[sid].audience, scopes[sid].platform) if p), 60)
                                 for sid in used[:10] if sid in scopes}
    caps = {k.removeprefix("scope_cap."): _num(v) for k, v in bundle.facts.items() if k.startswith("scope_cap.")}
    if caps:
        facts["scope_caps"] = caps
    if bundle.comparisons or tier in ("B", "C"):
        if bundle.comparisons:
            from .render import narrative_lists       # parsed from the templated narratives (Step 9)
            comps = []
            for c in bundle.comparisons[:3]:
                entry: dict[str, Any] = {
                    "id": c.comparison_id, "single_change_isolated": c.single_change_candidate,
                    "arms": [{"arm": a.arm_id, "ads": list(a.ad_ids), "spend_usd": _num(a.spend_usd),
                              "outcomes": a.qualifying_outcomes, req.objective: _num(a.primary_value),
                              "secondary_pct": _num(a.secondary_value), "secondary_status": a.secondary_status,
                              "meets_limit": a.meets_limit, "settled": a.settled} for a in c.arms]}
                if tier != "C":                          # Tier C does not write A/B analyses: numbers only
                    if ok(f"ab:{c.comparison_id}"):
                        varied, held = narrative_lists(c)
                        entry["varied"], entry["held_fixed"] = varied, held
                    else:
                        entry["varied"] = entry["held_fixed"] = WITHHELD
                comps.append(entry)
            facts["comparisons"] = comps
        q = bundle.test_quote
        if q is not None:
            facts["test"] = {k: _num(v) if not hasattr(v, "isoformat") else v.isoformat() for k, v in {
                "label": q.label, "cost": q.estimated_cost_usd, "available": q.available_for_test_usd,
                "fits_budget": q.fits_budget, "start": q.start_date, "result_date": q.result_date,
                "result_deadline": q.result_deadline, "fits_deadline": q.fits_deadline,
                "sample_per_arm": q.sample_size_per_arm, "available_per_arm": q.available_per_arm}.items() if v is not None}
            if q.estimated_cost_usd is not None and q.available_for_test_usd is not None:
                gap = q.estimated_cost_usd - q.available_for_test_usd
                facts["test"]["shortfall" if gap > 0 else "spare"] = _num(abs(gap))
        if wants_test(req.question, bundle):
            facts["wants_test"] = True
    pack = PromptPack(tier=tier, role=ROLE_OF_TIER[tier], schema=SCHEMA_OF_TIER[tier], facts=facts)
    if tier == "C":
        _add_media(pack, bundle, media or {}, ads or {}, segments or {}, ok)
    return pack


def _add_media(pack: PromptPack, bundle: EvidenceBundle, media: Mapping[str, Sequence[MediaFact]],
               ads: Mapping[str, Any], segments: Mapping[str, Any], ok) -> None:
    judge = [v for v in bundle.compliance if v.complies is None]
    rules = {(r.scope_id, r.ad_id): r for r in bundle.placement_rules}
    if judge:
        cue_sets: dict[tuple[str, ...], str] = {}
        rows = []
        for v in judge[:6]:
            r = rules.get((v.scope_id, v.ad_id))
            cues = tuple(_clip(u, 100) for u in v.unverified[:4]) + tuple(
                _clip(x, 100) for x in (r.unparsed_placement_requirements[:2] if r else ()))
            ref = cue_sets.setdefault(cues, f"c{len(cue_sets) + 1}")
            row = {"scope": v.scope_id, "ad": v.ad_id, "cues": ref}
            if v.checks:
                row["passed"] = [_clip(c, 60) for c in v.checks[:3]]
            rows.append(row)
        pack.facts["cue_sets"] = {ref: list(cues) for cues, ref in cue_sets.items()}
        pack.facts["placements_to_judge"] = rows
    order: list[str] = []
    for ad in [*(v.ad_id for v in judge), *(x.ad_id for x in bundle.rollout), *(c.ad_id for c in bundle.candidates)]:
        if ad not in order:
            order.append(ad)
    order = order[:3]
    ad_info = {}
    for a in order:
        ad = ads.get(a)
        if ad is not None:
            ad_info[a] = {"copy": _clip(ad.ad_copy, 200) if ok(f"ad_copy:{a}") else WITHHELD, "cta": ad.cta,
                          "media": "text_only" if not ad.media_path else ("video" if ".mp4" in ad.media_path else "image")}
    if ad_info:
        pack.facts["ads"] = ad_info
    lines: dict[str, str] = {}
    n = 0
    per_ad = max(2, MAX_MEDIA_LINES // max(1, len(order)))
    for a in order:
        for f in _relevant_media(media.get(a, ()))[:per_ad]:
            if n >= MAX_MEDIA_LINES:
                break
            n += 1
            key = f"m{n}"
            pack.media_keys[key] = f
            pack.media_ad[key] = a
            when = "" if f.start_ms is None or f.kind == "video_meta" else " " + _mmss(f.start_ms) + (
                f"-{_mmss(f.end_ms)}" if f.end_ms not in (None, f.start_ms) else "")
            body = f.text or f.description
            if f.kind == "video_transcript":
                body = f'says "{f.text}"'
            lines[key] = _clip(f"{a}{when} {redact_text(body)}", MAX_MEDIA_LINE)
    if lines:
        pack.facts["media"] = lines
    if segments:
        pack.facts["segments"] = dict(sorted(segments.items(), key=lambda kv: id_key(kv[0]))[:MAX_SEGMENTS])


def _relevant_media(facts: Sequence[MediaFact]) -> list[MediaFact]:
    """Dense, case-relevant media facts: frames with on-screen text first, then spoken lines, then stills/meta.
    Duplicate texts and no-speech transcript segments are dropped."""
    seen: set[str] = set()
    ranked: list[tuple[int, int, MediaFact]] = []
    for i, f in enumerate(facts):
        if f.kind == "video_transcript" and (f.description == "likely no speech" or not any(c.isalnum() for c in f.text)):
            continue
        body = " ".join((f.text or f.description).split()).casefold()
        if not body or body in seen:
            continue
        seen.add(body)
        rank = {"video_frame": 0 if f.text else 2, "video_transcript": 1, "image": 0, "video_meta": 3}[f.kind]
        ranked.append((rank, i, f))
    return [f for _, _, f in sorted(ranked, key=lambda t: (t[0], t[1]))]


def _mmss(ms: int | None) -> str:
    if ms is None:
        return ""
    m, rem = divmod(int(ms), 60_000)
    s, r = divmod(rem, 1000)
    return f"{m:02d}:{s:02d}" + (f".{r // 100}" if r // 100 else "")


def numbers_in(text: str) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?", text)


def allowed_numbers(pack: PromptPack, extra: Iterable[str] = ()) -> set[str]:
    """Every number the model was shown (facts JSON + question) in canonical decimal form."""
    raw = compact(pack.facts) + " " + " ".join(extra)
    raw = re.sub(r"\b(?:case|campaign|scope|delivery|ad|ad-limit|outcome-report|secondary-report|ab-test|arm|"
                 r"video-segment)_\d+\b", " ", raw)
    return {canon(n) for n in numbers_in(raw)} | SMALL_COUNTS


def canon(n: str) -> str:
    n = n.replace(",", "")
    if "." in n:
        n = n.rstrip("0").rstrip(".")
    return n.lstrip("0") or "0"

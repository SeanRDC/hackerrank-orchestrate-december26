"""Per-case state-machine driver (spec §3.2–§3.4, §4.2, §4.4; Step 8).

Run flow
  1. dataset manifest digest (verified again at the end: any change aborts), checkpoint resume plan;
  2. **one packed screening pass** over every distinct untrusted text of the pending cases (cached in
     ``runs/<run_id>/screen_cache.jsonl``);
  3. cases ordered by (role, family) for prompt-cache locality, processed concurrently under the global
     semaphore (per-model concurrency is the limiter's);
  4. per case: NEW → SCREEN → [QUARANTINE] → TRIAGE → EVIDENCE → ENRICH → SYNTHESIZE → VERIFY → (REPAIR ≤ 2 |
     FALLBACK_SKELETON → VERIFY) → CHECKPOINT → DONE, every tool call / transition / screening verdict / LLM
     call / verifier round in the case trace;
  5. ``output.csv`` rebuilt from the checkpoint only (fails closed unless every case is present and valid).

``dry_run=True`` (``--dry-run-deterministic``) never calls an LLM: SYNTHESIZE is replaced by the skeleton,
screening uses the heuristic (flagged ``screen_degraded``), and everything else — verifier, checkpoint,
traces, CSV writer — runs exactly as in a live run.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from config.settings import Settings
from data.loaders import build_manifest, manifest_digest, split_media_path
from engine.bundle import ENGINE_VERSION, build_evidence_bundle
from schemas.evidence import ComplianceVerdict, EvidenceBundle, MediaFact
from schemas.inputs import MarketingRequest
from schemas.llm import TierAOut, TierBOut, TierCOut
from verifier.repair import repair_loop
from verifier.rules import case_allowed_ids, hard_checks, synthesis_checks

from .checkpoint import CheckpointStore, compute_input_hash, routing_signature
from .groq_client import AllModelsFailed, AuthError, GroqClient, GroqError
from .jsonl import read_jsonl
from .prompts import PromptPack, allowed_numbers, build_pack, prompt_versions, wants_test
from .render import Synthesis, render_row, skeleton
from .routing import Routing
from .screen import Screener, collect_untrusted_texts
from .states import StateMachine
from .tools import TOOLKIT_VERSION, ToolContext
from .trace import CaseState as S
from .trace import TraceRecorder

ORCHESTRATOR_VERSION = "orchestrator-v1"


class CaseFailed(RuntimeError):
    pass


@dataclass
class CaseResult:
    case_id: str
    tier: str
    family: str
    fallback: bool
    repairs: int
    flags: tuple[str, ...]
    usage: dict[str, int]


@dataclass
class RunReport:
    run_id: str
    total: int = 0
    skipped: int = 0
    processed: int = 0
    fallbacks: int = 0
    repaired: int = 0
    failed: list[str] = field(default_factory=list)
    output: str | None = None
    elapsed_s: float = 0.0
    by_tier: dict[str, int] = field(default_factory=dict)
    tokens: dict[str, int] = field(default_factory=dict)


def _media_by_ad(index, ads) -> dict[str, list[MediaFact]]:
    out: dict[str, list[MediaFact]] = {}
    if index is None:
        return out
    for ad in ads:
        facts: list[MediaFact] = []
        for part in split_media_path(ad.media_path):
            facts.extend(index.facts_for(part))
        if facts:
            out[ad.ad_id] = facts
    return out


class Orchestrator:
    def __init__(self, settings: Settings, routing: Routing, *, run_id: str, requests_path: Path,
                 client: GroqClient | None = None, dry_run: bool = False, media_index=None,
                 dataset_dir: Path | None = None, deterministic_tier_a: bool = False,
                 llm_time_budget_s: float | None = None, live_screen: bool = True) -> None:
        if not dry_run and client is None:
            raise ValueError("a live run needs a GroqClient (or use dry_run=True)")
        self.s, self.routing, self.run_id = settings, routing, run_id
        self.client = None if dry_run else client
        self.dry_run = dry_run
        self.dataset_dir = Path(dataset_dir or settings.dataset_dir)
        self.requests_path = Path(requests_path)
        self.media_index = media_index
        self.runs_dir = settings.runs_dir
        self.store = CheckpointStore.for_run(settings.runs_dir, run_id)
        self.screener = Screener.for_run(settings, run_id, self.client if live_screen else None)
        self.deterministic_tier_a = deterministic_tier_a
        self.llm_time_budget_s = llm_time_budget_s
        self._t0 = time.monotonic()
        self._alt = 0
        self.ctx: ToolContext | None = None
        self.manifest = ""

    # -- hashing -----------------------------------------------------------------------------------------
    def input_hash(self, req: MarketingRequest) -> str:
        pv = {**self.s.prompt_versions, **{f"sys_{k}": v for k, v in prompt_versions().items()}}
        return compute_input_hash(req, manifest_digest=self.manifest, prompt_versions=pv,
                                  routing_sig=routing_signature(self.routing),
                                  extra={"engine": ENGINE_VERSION, "toolkit": TOOLKIT_VERSION,
                                         "orchestrator": ORCHESTRATOR_VERSION,
                                         "mode": "dry_run_deterministic" if self.dry_run else "live",
                                         "media_index": len(self.media_index) if self.media_index is not None else 0})

    # -- run -----------------------------------------------------------------------------------------------
    async def run(self, requests: Sequence[MarketingRequest], *, output: Path | None = None,
                  progress=None) -> RunReport:
        t0 = time.monotonic()
        rep = RunReport(run_id=self.run_id, total=len(requests))
        self._t0 = t0
        self.manifest = manifest_digest(build_manifest(self.dataset_dir))
        self.ctx = ToolContext.open(self.dataset_dir, request_files=(str(self.requests_path.resolve()),))
        try:
            hashes = {r.case_id: self.input_hash(r) for r in requests}
            plan = self.store.plan(hashes)
            rep.skipped = len(plan.skip)
            todo = [r for r in requests if r.case_id in set(plan.todo)]
            screened = await self._screen_all(todo)
            order = {"C": 0, "B": 1, "A": 2}            # hardest first: today's quota buys C, then B
            todo.sort(key=lambda r: (order[self.ctx.bundle(r.case_id).triage.tier], self.ctx.bundle(r.case_id).triage.family))
            sem = asyncio.Semaphore(self.s.global_concurrency)

            async def one(req: MarketingRequest) -> None:
                async with sem:
                    try:
                        res = await self.process_case(req, hashes[req.case_id], screened.get(req.case_id, {}))
                    except AuthError:
                        raise
                    except CaseFailed as exc:
                        rep.failed.append(f"{req.case_id}: {exc}")
                        return
                    rep.processed += 1
                    rep.fallbacks += res.fallback
                    rep.repaired += bool(res.repairs)
                    rep.by_tier[res.tier] = rep.by_tier.get(res.tier, 0) + 1
                    for k, v in res.usage.items():
                        rep.tokens[k] = rep.tokens.get(k, 0) + v
                    if progress:
                        progress(f"{req.case_id} tier {res.tier} {'skeleton' if res.fallback else 'ok'}")

            await asyncio.gather(*(one(r) for r in todo))
            if manifest_digest(build_manifest(self.dataset_dir)) != self.manifest:
                raise RuntimeError("dataset changed during the run (manifest digest mismatch)")
            if output is not None and not rep.failed:
                from verifier.writer import write_output_csv
                write_output_csv(self.store, [r.case_id for r in requests], output, expected_hashes=hashes)
                rep.output = str(output)
        finally:
            self.ctx.close()
        rep.elapsed_s = round(time.monotonic() - t0, 2)
        return rep

    async def _screen_all(self, todo: Sequence[MarketingRequest]) -> dict[str, dict[str, Any]]:
        labelled: dict[str, str] = {}
        per_case: dict[str, dict[str, str]] = {}
        for r in todo:
            texts = collect_untrusted_texts(self.ctx.snapshot(r.case_id))
            per_case[r.case_id] = texts
            for label, t in texts.items():
                labelled[f"{r.case_id}|{label}"] = t
        results = await self.screener.screen_many(labelled) if labelled else {}
        out: dict[str, dict[str, Any]] = {}
        for key, res in results.items():
            cid, label = key.split("|", 1)
            out.setdefault(cid, {})[label] = res
        return out

    # -- one case ------------------------------------------------------------------------------------------
    async def process_case(self, req: MarketingRequest, input_hash: str, screen: Mapping[str, Any]) -> CaseResult:
        assert self.ctx is not None
        cid = req.case_id
        rec = TraceRecorder(cid, self.run_id)
        rec.set_input_hash(input_hash)
        sm = StateMachine(rec)
        tk = self.ctx.toolkit(cid, rec)
        flags: list[str] = []
        try:
            # SCREEN -----------------------------------------------------------------------------------------
            sm.go(S.SCREEN, f"{len(screen)} untrusted text(s)")
            rec.record_screening(r.entry() for _, r in sorted(screen.items()))
            quarantined = {label for label, r in screen.items() if r.quarantined}
            if any(r.degraded for r in screen.values()):
                flags.append("screen_degraded")
            if quarantined:
                flags.append("quarantine")
                sm.go(S.QUARANTINE, f"withheld from prompts: {sorted(quarantined)[:6]}")
            # TRIAGE / EVIDENCE ------------------------------------------------------------------------------
            sm.go(S.TRIAGE)
            ev = tk.get_case_evidence(cid, req.as_of)
            if ev.status != "ok" or ev.data is None:
                raise CaseFailed(f"evidence tool returned {ev.status}: {ev.message}")
            bundle: EvidenceBundle = ev.data.bundle
            rec.set_triage(bundle.triage.family, bundle.triage.tier, bundle.triage.modifiers)
            sm.go(S.EVIDENCE, f"family {bundle.triage.family}, tier {bundle.triage.tier}")
            tk.get_campaign_brief(req.campaign_id)
            # ENRICH -----------------------------------------------------------------------------------------
            sm.go(S.ENRICH)
            snap = self.ctx.snapshot(cid)
            if bundle.comparisons or bundle.test_options:
                tk.get_comparison_analysis(cid)
            if snap.peers.ads:
                tk.get_peer_benchmarks(cid)
            tier = bundle.triage.tier
            ads = {a.ad_id: a for a in snap.campaign_ads}
            media: dict[str, list[MediaFact]] = {}
            durations: dict[str, int] = {}
            segments: dict[str, str] = {}
            if tier == "C":
                focus = [*(v.ad_id for v in bundle.compliance if v.complies is None), *(x.ad_id for x in bundle.rollout),
                         *(c.ad_id for c in bundle.candidates)]
                focus = list(dict.fromkeys(focus))[:3]
                for ad_id in focus:
                    d = tk.get_creative_dossier(ad_id, media_index=self.media_index)
                    if d.ok and d.data is not None:
                        if d.data.media_status in ("not_inspected", "partially_indexed"):
                            flags.append(f"media_not_inspected:{ad_id}")
                        media[ad_id] = list(d.data.media_facts)
                        meta = [f for f in d.data.media_facts if f.kind == "video_meta" and f.end_ms]
                        if meta:
                            durations[ad_id] = meta[0].end_ms
                        for sg in d.data.segments:
                            segments[sg.segment_report_id] = (f"{ad_id} {sg.delivery_id} {sg.segment_start_ms}-"
                                                              f"{sg.segment_end_ms}ms plays {sg.playbacks_at_start}->"
                                                              f"{sg.playbacks_at_end} cta {sg.cta_clicks}")
                if bundle.compliance:
                    tk.check_placement_compliance(cid, media_facts=[f for v in media.values() for f in v])
            allowed_text = {k: not r.quarantined for k, r in screen.items()}
            allowed_text.update({f"ab:{c.comparison_id}": all(allowed_text.get(k, True) for k in allowed_text
                                                               if k.startswith(f"ab_") and c.comparison_id in k)
                                 for c in bundle.comparisons})
            pack = build_pack(bundle, question_allowed="question" not in quarantined, allowed_text=allowed_text,
                              media=media, ads=ads, segments=segments,
                              scopes={x.scope_id: x for x in (*snap.eligible_scopes, *snap.ineligible_scopes)})
            ids = case_allowed_ids(bundle)
            nums = allowed_numbers(pack)

            def check(synth: Synthesis, compliance=()) -> list:
                return synthesis_checks(synth, bundle, allowed_nums=nums, allowed_ids=ids, media_keys=pack.media_keys,
                                        media_ad=pack.media_ad, durations_ms=durations, compliance=compliance)

            # SYNTHESIZE / VERIFY / REPAIR ---------------------------------------------------------------------
            synth: Synthesis | None = None
            compliance: list = []
            repairs = 0
            out_of_time = self._budget_left() <= 0
            det_a = self.deterministic_tier_a and bundle.triage.tier == "A"
            if self.dry_run or "question" in quarantined or det_a or out_of_time:
                why = ("dry-run deterministic" if self.dry_run else "question quarantined" if "question" in quarantined
                       else "deterministic tier A narration" if det_a else "LLM wall-clock budget exhausted")
                if out_of_time and not det_a:
                    flags.append("llm_time_budget")
                sm.go(S.FALLBACK_SKELETON, why)
                rec.record_verifier_round([], ["deterministic skeleton"], fallback_skeleton_used=True)
            else:
                sm.go(S.SYNTHESIZE, f"role {pack.role}")
                try:
                    raw = await self._llm(pack, pack.messages(), rec, stage="synthesize", repair_round=0)
                except (AllModelsFailed, GroqError) as exc:
                    sm.go(S.FALLBACK_SKELETON, f"LLM unavailable: {type(exc).__name__}")
                    rec.record_verifier_round([], ["llm unavailable"], fallback_skeleton_used=True)
                    raw = None
                if raw is not None:
                    sm.go(S.VERIFY, "initial verification")

                    def check_raw(out):
                        s2, comp = self._to_synthesis(out, bundle)
                        return check(s2, comp)

                    async def do_repair(prev, issues, rnd):
                        return await self._llm(pack, pack.repair_messages(prev.model_dump(mode="json"),
                                                                          [str(i) for i in issues]),
                                               rec, stage=f"repair{rnd}", repair_round=rnd)

                    outcome = await repair_loop(raw, check_raw, do_repair, sm=sm, recorder=rec)
                    repairs = outcome.rounds
                    if outcome.output is not None:
                        synth, compliance = self._to_synthesis(outcome.output, bundle)
            if synth is None:
                synth = skeleton(bundle)
                flags.append("fallback_skeleton")
                if sm.state is S.FALLBACK_SKELETON:
                    sm.go(S.VERIFY, "verify skeleton")
            # Tier C: apply validated compliance judgements, re-run allocation if eligibility changed (OPEN-7)
            if compliance:
                bundle = self._apply_compliance(snap, bundle, compliance, media, rec)
            row = render_row(bundle, snap, synth)
            hard = hard_checks(row, bundle, snap)
            if hard and synth.source == "llm":
                sm.go(S.FALLBACK_SKELETON, "hard invariant broken after merging LLM output")
                rec.record_verifier_round([str(i) for i in hard], ["hard issue in LLM-merged row → skeleton"],
                                          fallback_skeleton_used=True)
                sm.go(S.VERIFY, "verify skeleton")
                synth = skeleton(bundle)
                flags.append("fallback_skeleton")
                row = render_row(bundle, snap, synth)
                hard = hard_checks(row, bundle, snap)
            if hard:
                sm.go(S.FAILED, "; ".join(str(i) for i in hard)[:200])
                rec.write(self.runs_dir)
                raise CaseFailed("; ".join(str(i) for i in hard)[:300])
            soft = check(synth) if synth.source == "skeleton" else []
            if soft:
                flags.append("skeleton_soft_issues")
                rec.record_verifier_round([str(i) for i in soft], ["skeleton soft issues accepted"],
                                          fallback_skeleton_used=True)
            # CHECKPOINT / DONE ------------------------------------------------------------------------------
            sm.go(S.CHECKPOINT)
            usage = {"prompt_tokens": sum(c.prompt_tokens for c in rec.build().llm_calls),
                     "cached_tokens": sum(c.cached_tokens for c in rec.build().llm_calls),
                     "completion_tokens": sum(c.completion_tokens for c in rec.build().llm_calls),
                     "llm_calls": len(rec.build().llm_calls)}
            verdict = [f"tier:{bundle.triage.tier}", f"family:{bundle.triage.family}", *dict.fromkeys(flags)]
            if repairs:
                verdict.append(f"repair_rounds:{repairs}")
            trace_ref = f"traces/{cid}.json"
            self.store.append(cid, input_hash, {
                "row": row.to_csv_record(), "budget_usd": req.budget_int, "hard_ok": True,
                "family": bundle.triage.family, "tier": bundle.triage.tier, "verdict_flags": verdict,
                "trace_ref": trace_ref, "usage": usage, "mode": "dry_run" if self.dry_run else "live"})
            rec.finalize(allocation_count=len(bundle.rollout), total_allocated_usd=sum(x.amount_usd for x in bundle.rollout),
                         unallocated_usd=bundle.unallocated_usd, verdict_flags=verdict)
            sm.go(S.DONE)
            rec.write(self.runs_dir)
            return CaseResult(cid, bundle.triage.tier, bundle.triage.family, "fallback_skeleton" in flags, repairs,
                              tuple(verdict), usage)
        except CaseFailed:
            raise
        except AuthError:
            raise
        except Exception as exc:  # noqa: BLE001 - one broken case must not take the run down silently
            rec.note(f"unexpected {type(exc).__name__}: {exc}")
            if rec.state not in (S.DONE, S.FAILED):
                rec.transition(S.FAILED, type(exc).__name__)
            rec.write(self.runs_dir)
            raise CaseFailed(f"{type(exc).__name__}: {exc}") from exc

    # -- LLM plumbing ------------------------------------------------------------------------------------------
    def _budget_left(self) -> float:
        if self.llm_time_budget_s is None:
            return float("inf")
        return self.llm_time_budget_s - (time.monotonic() - self._t0)

    def _role(self, pack: PromptPack) -> str:
        """B/C alternate between 120b-first and 20b-first chains so both TPM buckets work in parallel."""
        alt = f"{pack.role}_alt"
        if pack.tier in ("B", "C") and alt in self.routing.roles:
            self._alt += 1
            return alt if self._alt % 2 == 0 else pack.role
        return pack.role

    async def _llm(self, pack: PromptPack, messages, rec: TraceRecorder, *, stage: str, repair_round: int):
        assert self.client is not None
        t0 = time.monotonic()
        left = self._budget_left()
        try:
            if left <= 0:
                raise GroqError("LLM wall-clock budget exhausted")
            res = await asyncio.wait_for(self.client.chat(self._role(pack), messages, response_model=pack.schema,
                                                          case_id=rec.case_id, stage=stage),
                                         timeout=None if left == float("inf") else max(1.0, left))
        except asyncio.TimeoutError:
            rec.record_llm_call(stage=stage, role=pack.role, model=None, status="failed", repair_round=repair_round)
            raise GroqError("LLM wall-clock budget exhausted") from None
        except (AllModelsFailed, GroqError):
            rec.record_llm_call(stage=stage, role=pack.role, model=None, status="failed", repair_round=repair_round,
                                prompt_version=prompt_versions()["repair" if repair_round else pack.tier])
            raise
        rec.record_chat_result(res, stage=stage, repair_round=repair_round,
                               prompt_version=prompt_versions()["repair" if repair_round else pack.tier],
                               latency_ms=(time.monotonic() - t0) * 1000)
        return res.parsed

    @staticmethod
    def _to_synthesis(out, bundle: EvidenceBundle) -> tuple[Synthesis, list]:
        base = skeleton(bundle)
        if getattr(out, "rationale", None):
            out = out.model_copy(update={"rationale": fit_sentences(out.rationale)})
        if isinstance(out, TierAOut):
            return Synthesis(rationale=out.rationale, analyzed=base.analyzed, proposed=base.proposed, source="llm"), []
        if isinstance(out, TierBOut):
            # varied / held_fixed are pinned to the deterministic narrative parse; the LLM writes the finding
            analyzed = {a.comparison_id: (a.model_copy(update={"varied": base.analyzed[a.comparison_id].varied,
                                                               "held_fixed": base.analyzed[a.comparison_id].held_fixed})
                                          if a.comparison_id in base.analyzed else a) for a in out.analyzed}
            proposed = out.proposed if out.proposed is not None else (base.proposed if wants_test(bundle.request.question, bundle) else None)
            return Synthesis(rationale=out.rationale, analyzed=analyzed or base.analyzed, proposed=proposed,
                             source="llm"), []
        if isinstance(out, TierCOut):
            proposed = out.proposed if out.proposed is not None else base.proposed
            return Synthesis(rationale=out.rationale, analyzed=base.analyzed, proposed=proposed,
                             creative=list(out.creative), source="llm"), list(out.compliance)
        raise TypeError(f"unexpected synthesis output {type(out).__name__}")

    def _apply_compliance(self, snap, bundle: EvidenceBundle, judgements, media, rec: TraceRecorder) -> EvidenceBundle:
        current = {(v.scope_id, v.ad_id): v for v in bundle.compliance}
        overrides: dict[tuple[str, str], ComplianceVerdict] = {}
        for j in judgements:
            key = (j.scope_id, j.ad_variant_id)
            base = current.get(key)
            if base is None or base.complies is not None or j.complies is None:
                continue                                   # OPEN-7: unverified stays unverified (not fundable)
            overrides[key] = ComplianceVerdict(scope_id=j.scope_id, ad_id=j.ad_variant_id, complies=j.complies,
                                               checks=(*base.checks, f"llm judged {'compliant' if j.complies else 'non-compliant'} "
                                                                     f"from media facts {', '.join(j.supporting_fact_keys)}"),
                                               unverified=() if j.complies else base.unverified, source="llm")
        if not overrides:
            return bundle
        merged = {**current, **overrides}
        new = build_evidence_bundle(snap, [f for v in media.values() for f in v], merged)
        rec.note(f"compliance overrides {sorted(f'{k[0]}/{k[1]}' for k in overrides)} → re-allocated "
                 f"{bundle.unallocated_usd} → {new.unallocated_usd} unallocated")
        return new


def fit_sentences(text: str, *, max_chars: int = 300, max_sentences: int = 3) -> str:
    """Deterministic trim of LLM prose to the caps by dropping whole trailing sentences (never rewriting or
    adding words). If even the first sentence is too long the text is returned unchanged for the verifier."""
    t = " ".join(text.split())
    sents = [x for x in re.split(r"(?<=[.!?])\s+(?=[A-Z$0-9])", t) if x]
    keep: list[str] = []
    for x in sents[:max_sentences]:
        if len(" ".join([*keep, x])) > max_chars:
            break
        keep.append(x)
    return " ".join(keep) if keep else t


# ------------------------------------------------------------------------------------------- run setup
# Groq admits vision requests at ~2,048 tokens per image regardless of size; its TPD count ran 2.4x the billed
# tokens in the Step 7 indexing run (198,065 counted vs 83,392 billed). Vision rows are primed with this factor.
VISION_TPD_FACTOR = 2.4
PRE_OPEN_TPD_FRACTION = 0.05


def prime_tpd_from_ledgers(client: GroqClient, runs_dir: Path, *, now: datetime | None = None) -> dict[str, int]:
    """Seed the limiter's TPD windows with today's spend from every usage ledger under runs/, then pre-open the
    breaker of any chat model with < 5% of its day left so no request is wasted on a 429."""
    now = now or datetime.now(timezone.utc)
    spent: dict[str, int] = {}
    paths = [*Path(runs_dir).glob("*/usage.jsonl"), Path(runs_dir) / "media_index_usage.jsonl"]
    for p in paths:
        if not p.exists():
            continue
        for r in read_jsonl(p):
            try:
                age = (now - datetime.fromisoformat(r["ts"])).total_seconds()
            except (KeyError, ValueError):
                continue
            tok = int(r.get("total_tokens") or 0) - int(r.get("cached_tokens") or 0)
            if str(r.get("stage") or "").startswith("media_vision"):
                tok = int(round(tok * VISION_TPD_FACTOR))
            model = r.get("model")
            if model in client.routing.models and tok > 0 and 0 <= age < 86_400:
                client.limiter.prime_tpd(model, tok, age)
                spent[model] = spent.get(model, 0) + tok
    for model, spec in client.routing.models.items():
        frac = client.limiter.tpd_remaining_fraction(model)
        if spec.endpoint == "chat" and frac is not None and frac < PRE_OPEN_TPD_FRACTION:
            client.breaker(model).record_failure("quota", open_for_s=client.s.breaker_max_cooldown_s)
    return spent


def write_run_config(runs_dir: Path, run_id: str, cfg: Mapping[str, Any]) -> Path:
    from .trace import atomic_write_text
    path = Path(runs_dir) / run_id / "run_config.json"
    atomic_write_text(path, json.dumps(dict(cfg), indent=2, sort_keys=True) + "\n")
    return path

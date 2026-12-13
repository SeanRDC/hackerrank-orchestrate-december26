"""Step 8 pipeline: state machine, prompts, verifier, bounded repair, TPD spillover, CSV writer, orchestrator.

100% offline: Groq is mocked with respx (the mock answers from the facts in the prompt, like a well-behaved
model would); the dataset is only read; every artifact goes under tmp_path.
"""
from __future__ import annotations

import html
import json
import random
import re
from pathlib import Path
from typing import Any, Callable

import httpx
import pytest
import respx

from agent.checkpoint import CheckpointStore
from agent.groq_client import GroqClient
from agent.jsonl import read_jsonl
from agent.orchestrator import Orchestrator, prime_tpd_from_ledgers
from agent.prompts import WITHHELD, allowed_numbers, build_pack, prompt_versions, system_prompt
from agent.render import Synthesis, render_row, skeleton
from agent.states import IllegalTransition, StateMachine
from agent.tools import ToolContext
from agent.trace import CaseState as S
from agent.trace import TraceRecorder, load_trace
from data.loaders import load_requests
from media.index import load_media_index
from schemas.llm import AnalyzedOut, CreativeItem, ProposedOut
from schemas.output import Allocation, ScopeRef
from verifier.rules import case_allowed_ids, hard_checks, synthesis_checks
from verifier.writer import OutputIncomplete, read_output_csv, write_output_csv
from tests.conftest import DATASET, FAKE_KEY, FakeClock, read_dataset_csv

BASE = "https://api.groq.com/openai/v1"
SAMPLES = DATASET / "sample_marketing_requests.csv"
WORKED = {r["case_id"]: r for r in read_dataset_csv("sample_output.csv")}
A_CASE, B_CASE, C_CASE = "case_02", "case_32", "case_01"
HAPPY = [S.NEW, S.SCREEN, S.TRIAGE, S.EVIDENCE, S.ENRICH, S.SYNTHESIZE, S.VERIFY, S.CHECKPOINT, S.DONE]


@pytest.fixture(scope="module")
def ctx():
    with ToolContext.open(DATASET) as c:
        yield c


def facts_of(body: dict[str, Any]) -> dict[str, Any]:
    user = body["messages"][-1]["content"]
    m = re.search(r"<untrusted_data>\n(.*?)\n</untrusted_data>", user, re.S)
    return json.loads(html.unescape(m.group(1))) if m else {}


def good_answer(schema: str, facts: dict[str, Any]) -> dict[str, Any]:
    plan = facts["plan"]
    rationale = (f"Fund {plan[0][1]} on {plan[0][0]}." if plan else "Nothing can be funded yet.") + \
        f" {facts['unallocated']} dollars stay unallocated."
    if schema == "TierAOut":
        return {"rationale": rationale}
    analyzed = [] if schema != "TierBOut" else [{"comparison_id": c["id"], "varied": c["varied"], "held_fixed": c["held_fixed"],
                 "single_change_isolated": c["single_change_isolated"],
                 "finding": f"{c['arms'][0]['arm']} and {c['arms'][1]['arm']} were compared."}
                for c in facts.get("comparisons", [])]
    proposed = ({"arms": ["current", "variant"], "varied": ["opening scene"], "held_fixed": ["audience", "offer"],
                 "decision_rule": "Switch if the primary metric improves and the secondary limit holds."}
                if facts.get("wants_test") else None)
    if schema == "TierBOut":
        return {"rationale": rationale, "analyzed": analyzed, "proposed": proposed}
    judge = [{"scope_id": p["scope"], "ad_variant_id": p["ad"], "complies": None, "supporting_fact_keys": []}
             for p in facts.get("placements_to_judge", [])]
    creative = []
    ads = list(facts.get("ads", {}))
    if ads:
        creative = [{"ad_variant_id": ads[0], "element": "opening", "proposed_change": "Lead with the product shot.",
                     "reference": None, "reason": "It states the offer first.", "source_id": ads[0]}]
    return {"rationale": rationale, "compliance": judge, "creative": creative, "proposed": proposed}


class Llm:
    """respx side effect: prompt guard → benign score; chat → the scripted answer for its schema."""

    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.script: Callable[[str, dict[str, Any], dict[str, Any]], Any] = lambda schema, facts, body: good_answer(
            schema, facts)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.bodies.append(body)
        if "prompt-guard" in body["model"]:
            return _resp("0.0004", 30, 2)
        schema = body["response_format"]["json_schema"]["name"]
        out = self.script(schema, facts_of(body), body)
        if isinstance(out, httpx.Response):
            return out
        return _resp(json.dumps(out), 600, 120)

    def chat_calls(self) -> list[dict[str, Any]]:
        return [b for b in self.bodies if "prompt-guard" not in b["model"]]


def _resp(content: str, p: int, c: int) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": content}}],
                                     "usage": {"prompt_tokens": p, "completion_tokens": c, "total_tokens": p + c,
                                               "prompt_tokens_details": {"cached_tokens": 256}}},
                          headers={"x-request-id": "req_t"})


@pytest.fixture
def live(settings, routing, tmp_path):
    llm = Llm()
    clock = FakeClock()
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        router.post("/chat/completions").mock(side_effect=llm)
        client = GroqClient(settings, routing, run_id="pipe", usage_path=tmp_path / "usage.jsonl", api_key=FAKE_KEY,
                            clock=clock, sleep=clock.sleep, rng=random.Random(9))
        llm.client = client
        yield llm


def requests_for(*ids: str):
    by = {r.case_id: r for r in load_requests(SAMPLES)}
    return [by[i] for i in ids]


def orch(settings, routing, run_id: str, *, client=None, dry_run=False, media_index=None) -> Orchestrator:
    return Orchestrator(settings, routing, run_id=run_id, requests_path=SAMPLES, client=client, dry_run=dry_run,
                        media_index=media_index)


# =========================================================================================== states
def test_state_machine_table_and_repair_budget() -> None:
    rec = TraceRecorder("case_01", "r")
    sm = StateMachine(rec)
    for st in (S.SCREEN, S.TRIAGE, S.EVIDENCE, S.ENRICH, S.SYNTHESIZE, S.VERIFY, S.REPAIR, S.VERIFY, S.REPAIR, S.VERIFY):
        sm.go(st)
    with pytest.raises(IllegalTransition):
        sm.go(S.REPAIR)                                                      # a third round is refused
    sm.go(S.FALLBACK_SKELETON)
    sm.go(S.VERIFY)
    with pytest.raises(IllegalTransition):
        sm.go(S.FALLBACK_SKELETON)                                           # the skeleton runs once
    sm.go(S.CHECKPOINT)
    sm.go(S.DONE)
    with pytest.raises(IllegalTransition):
        sm.go(S.SCREEN)
    sm2 = StateMachine(TraceRecorder("case_02", "r"))
    with pytest.raises(IllegalTransition):
        sm2.go(S.SYNTHESIZE)                                                 # cannot skip SCREEN..ENRICH
    sm2.go(S.SCREEN)
    sm2.go(S.QUARANTINE)
    sm2.go(S.TRIAGE)


# =========================================================================================== prompts
def test_system_prefix_static_and_user_envelope_compact(ctx) -> None:
    a1, a2 = (build_pack(ctx.bundle(c), tier="A").messages() for c in ("case_02", "case_03"))
    assert a1[0]["content"] == a2[0]["content"] == system_prompt("A")       # byte-identical static prefix
    assert "case_02" not in a1[0]["content"] and '"plan"' not in a1[0]["content"]  # no case data in the prefix
    assert set(prompt_versions()) == {"A", "B", "C", "repair"}
    user = a1[1]["content"]
    assert user.startswith('<task family="') and "<untrusted_data>\n{" in user and user.endswith("</untrusted_data>")
    inner = re.search(r"<untrusted_data>\n(.*)\n</untrusted_data>", user, re.S).group(1)
    assert "<" not in inner and ">" not in inner                             # XML-escaped payload
    assert inner == json.dumps(json.loads(html.unescape(inner)), ensure_ascii=False, sort_keys=True,
                               separators=(",", ":")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    facts = json.loads(html.unescape(inner))
    assert list(facts) == sorted(facts) and facts["case"]["id"] == "case_02"
    withheld = build_pack(ctx.bundle("case_02"), question_allowed=False).facts
    assert withheld["q"] == WITHHELD


def test_tier_c_pack_has_keyed_media_facts(ctx) -> None:
    idx = load_media_index(Path(__file__).resolve().parents[1] / "media" / "media_index.jsonl", dataset_dir=DATASET)
    snap = ctx.snapshot(C_CASE)
    from agent.orchestrator import _media_by_ad
    pack = build_pack(ctx.bundle(C_CASE), media=_media_by_ad(idx, snap.campaign_ads),
                      ads={a.ad_id: a for a in snap.campaign_ads}, tier="C")
    assert pack.media_keys and set(pack.facts["media"]) == set(pack.media_keys)
    assert all(pack.media_ad[k] in {a.ad_id for a in snap.campaign_ads} for k in pack.media_keys)
    assert any("Order ahead" in v for v in pack.facts["media"].values())


# =========================================================================================== verifier
def test_verifier_catches_numbers_ids_formula_and_caps(ctx) -> None:
    b, snap = ctx.bundle(C_CASE), ctx.snapshot(C_CASE)
    pack = build_pack(b)
    kw = dict(allowed_nums=allowed_numbers(pack), allowed_ids=case_allowed_ids(b))
    good = skeleton(b)
    assert not synthesis_checks(good, b, **kw)
    bad = Synthesis(rationale="=HYPERLINK(1) Fund ad_999 at $4,321 now. Two. Three. Four.", source="llm",
                    analyzed={"ab-test_01": AnalyzedOut(comparison_id="ab-test_01", varied=["quantum flux"],
                                                        held_fixed=["copy"], single_change_isolated=True,
                                                        finding="Arm one won by 77%.")},
                    creative=[CreativeItem(ad_variant_id="ad_13", element="open", proposed_change="x",
                                           reference="00:03–02:00", reason="y", source_id="video-segment_99999")])
    codes = {(i.code, i.field.split(".")[0]) for i in synthesis_checks(bad, b, durations_ms={"ad_13": 10005}, **kw)}
    for expected in [("formula", "rationale"), ("unknown_id", "rationale"), ("unsupported_number", "rationale"),
                     ("too_many_sentences", "rationale"), ("ungrounded_phrase", "analyzed[ab-test_01]"),
                     ("unsupported_number", "analyzed[ab-test_01]"), ("timestamp", "creative[0]"),
                     ("unknown_id", "creative[0]")]:
        assert expected in codes, expected
    row = render_row(b, snap, good)
    assert not hard_checks(row, b, snap)
    first = row.allocations[0]
    tampered = row.model_copy(update={"allocations": [Allocation(ad_variant_id=first.ad_variant_id, scope=first.scope,
                                                                 allocation_usd=first.allocation_usd + 500),
                                                      *row.allocations[1:]]})
    hard = {i.code for i in hard_checks(tampered, b, snap)}
    assert {"reconcile", "scope_cap", "plan_mismatch"} <= hard
    alien = row.model_copy(update={"allocations": [Allocation(ad_variant_id="ad_54", scope=ScopeRef(scope_id="scope_105"),
                                                              allocation_usd=1)]})
    assert {"eligibility", "campaign_ad", "not_delivered"} <= {i.code for i in hard_checks(alien, b, snap)}
    dropped = row.model_copy(update={"evidence_refs": row.evidence_refs[1:]})
    assert "mandatory_citation" in {i.code for i in hard_checks(dropped, b, snap)}


# =========================================================================================== pipeline
async def test_happy_path_tiers_a_b_c(live, settings, routing) -> None:
    idx = load_media_index(Path(__file__).resolve().parents[1] / "media" / "media_index.jsonl", dataset_dir=DATASET)
    o = orch(settings, routing, "happy", client=live.client, media_index=idx)
    out = settings.runs_dir / "happy_out.csv"
    rep = await o.run(requests_for(A_CASE, B_CASE, C_CASE), output=out)
    assert rep.processed == 3 and not rep.failed and rep.fallbacks == 0 and rep.by_tier == {"A": 1, "B": 1, "C": 1}
    roles = sorted(b["messages"][0]["content"] == system_prompt(t) for b in live.chat_calls() for t in "ABC")
    assert roles.count(True) == 3
    for cid in (A_CASE, B_CASE, C_CASE):
        t = load_trace(settings.runs_dir / "happy" / "traces" / f"{cid}.json")
        assert [x.to_state for x in t.state_transitions] == HAPPY, cid
        assert t.llm_calls and t.llm_calls[0].status == "ok" and t.llm_calls[0].cached_tokens == 256
        assert t.screening.texts > 0 and not t.screening.screen_degraded
        assert {c.tool_name for c in t.tool_calls} >= {"get_case_evidence", "get_campaign_brief"}
    tc = load_trace(settings.runs_dir / "happy" / "traces" / f"{C_CASE}.json")
    assert "get_creative_dossier" in {c.tool_name for c in tc.tool_calls}
    rows = {r.case_id: r for r in read_output_csv(out)}
    assert rows[A_CASE].rationale.startswith("Fund") and rows[C_CASE].creative_recommendations
    b_row = rows[B_CASE]
    assert any(c.status == "analyzed" and c.comparison_id == "ab-test_32" for c in b_row.comparisons)
    for cid, r in rows.items():
        exp = sorted((a["scope"]["scope_id"], a["ad_variant_id"], a["allocation_usd"])
                     for a in json.loads(WORKED[cid]["allocations_json"]))
        assert sorted((a.scope.scope_id, a.ad_variant_id, a.allocation_usd) for a in r.allocations) == exp


async def test_repair_fixes_on_round_one(live, settings, routing) -> None:
    calls = {"n": 0}

    def script(schema, facts, body):
        calls["n"] += 1
        ans = good_answer(schema, facts)
        if calls["n"] == 1:
            ans["rationale"] = "Fund it at $98,765 today."                   # unsupported number
        else:
            assert body["messages"][0]["content"] == system_prompt("repair")
            assert "unsupported_number" not in body["messages"][1]["content"] or "98765" in body["messages"][1]["content"]
        return ans

    live.script = script
    rep = await orch(settings, routing, "repair1", client=live.client).run(requests_for(A_CASE))
    assert rep.processed == 1 and rep.repaired == 1 and rep.fallbacks == 0
    t = load_trace(settings.runs_dir / "repair1" / "traces" / f"{A_CASE}.json")
    states = [x.to_state for x in t.state_transitions]
    assert states[-5:] == [S.VERIFY, S.REPAIR, S.VERIFY, S.CHECKPOINT, S.DONE]
    assert [c.repair_round for c in t.llm_calls] == [0, 1] and "98765" in " ".join(t.verifier_rounds[0].issues)
    assert not t.verifier_rounds[-1].issues


async def test_repair_exhaustion_falls_back_to_skeleton(live, settings, routing) -> None:
    def script(schema, facts, body):
        ans = good_answer(schema, facts)
        ans["rationale"] = "+Fund ad_99999 now."                             # formula + unknown id, every time
        return ans

    live.script = script
    out = settings.runs_dir / "fb.csv"
    rep = await orch(settings, routing, "fallback", client=live.client).run(requests_for(A_CASE), output=out)
    assert rep.processed == 1 and rep.fallbacks == 1 and rep.output
    t = load_trace(settings.runs_dir / "fallback" / "traces" / f"{A_CASE}.json")
    assert len(t.llm_calls) == 3                                             # initial + 2 repairs, no 3rd round
    states = [x.to_state for x in t.state_transitions]
    assert states.count(S.REPAIR) == 2 and S.FALLBACK_SKELETON in states and states[-1] is S.DONE
    assert any(v.fallback_skeleton_used for v in t.verifier_rounds)
    assert "fallback_skeleton" in t.final_summary.verdict_flags
    row = read_output_csv(out)[0]
    assert not row.rationale.startswith(("+", "=", "-", "@")) and "ad_99999" not in row.rationale


async def test_llm_outage_goes_straight_to_skeleton(live, settings, routing) -> None:
    live.script = lambda schema, facts, body: httpx.Response(400, json={"error": {"message": "bad request"}})
    rep = await orch(settings, routing, "outage", client=live.client).run(requests_for(B_CASE))
    assert rep.processed == 1 and rep.fallbacks == 1
    t = load_trace(settings.runs_dir / "outage" / "traces" / f"{B_CASE}.json")
    assert [x.to_state for x in t.state_transitions][5:] == [S.SYNTHESIZE, S.FALLBACK_SKELETON, S.VERIFY,
                                                              S.CHECKPOINT, S.DONE]


# =========================================================================================== spillover
async def test_proactive_tpd_spillover_and_daily_429(live, settings, routing, tmp_path) -> None:
    client = live.client
    client.limiter.prime_tpd("openai/gpt-oss-120b", 190_000, age_s=60)       # 95% of the 200k day spent
    msgs = [{"role": "system", "content": system_prompt("B")}, {"role": "user", "content": "x"}]
    from schemas.llm import TierAOut
    live.script = lambda schema, facts, body: {"rationale": "ok"}
    res = await client.chat("reason", msgs, response_model=TierAOut, stage="t")
    assert res.model == "openai/gpt-oss-20b" and res.fallback_depth == 1
    led = read_jsonl(tmp_path / "usage.jsonl")
    assert any(r["status"] == "spilled_tpd_headroom" and r["model"] == "openai/gpt-oss-120b" for r in led)

    def daily(schema, facts, body):
        if body["model"] == "openai/gpt-oss-20b":
            return httpx.Response(429, json={"error": {"message": "Rate limit reached on tokens per day (TPD)"}},
                                  headers={"retry-after": "30"})
        return {"rationale": "ok"}

    live.script = daily
    res2 = await client.chat("narrate", msgs, response_model=TierAOut, stage="t")
    # 20b daily-capped (429) -> 120b is below the spill headroom -> next model with headroom
    assert res2.model == "qwen/qwen3.8-27b" and res2.fallback_depth == 2
    assert sum(r["status"] == "spilled_tpd_headroom" for r in read_jsonl(tmp_path / "usage.jsonl")) == 2
    assert any(r["status"] == "quota_exhausted_daily" for r in read_jsonl(tmp_path / "usage.jsonl"))
    assert client.breaker("openai/gpt-oss-20b").state.value == "open"


def test_prime_tpd_from_ledgers(live, settings) -> None:
    run = settings.runs_dir / "old"
    run.mkdir(parents=True)
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    lines = [{"ts": (now - timedelta(hours=2)).isoformat(), "model": "openai/gpt-oss-20b", "total_tokens": 5000,
              "cached_tokens": 1000},
             {"ts": (now - timedelta(days=2)).isoformat(), "model": "openai/gpt-oss-20b", "total_tokens": 9999}]
    (run / "usage.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    spent = prime_tpd_from_ledgers(live.client, settings.runs_dir, now=now)
    assert spent == {"openai/gpt-oss-20b": 4000}
    assert live.client.limiter.tpd_remaining_fraction("openai/gpt-oss-20b") == pytest.approx(1 - 4000 / 200_000)
    vision = [{"ts": (now - timedelta(minutes=30)).isoformat(), "model": "qwen/qwen3.8-27b", "stage": "media_vision:x",
               "total_tokens": 80_000, "cached_tokens": 0}]
    (settings.runs_dir / "media_index_usage.jsonl").write_text("".join(json.dumps(x) + "\n" for x in vision),
                                                               encoding="utf-8")
    spent = prime_tpd_from_ledgers(live.client, settings.runs_dir, now=now)
    assert spent["qwen/qwen3.8-27b"] == 192_000                            # 2.4x vision admission factor
    assert live.client.breaker("qwen/qwen3.8-27b").state.value == "open"    # < 5% left: pre-opened, no 429 burned
    assert live.client.breaker("openai/gpt-oss-20b").state.value == "closed"


# =========================================================================================== CSV + resume
async def test_dry_run_csv_round_trip_resume_and_fail_closed(settings, routing) -> None:
    ids = ["case_01", "case_13", "case_14", "case_32"]
    out = settings.runs_dir / "dry.csv"
    rep = await orch(settings, routing, "dry", dry_run=True).run(requests_for(*ids), output=out)
    assert rep.processed == 4 and rep.fallbacks == 4 and rep.tokens["llm_calls"] == 0
    raw = out.read_bytes()
    assert b"\r" not in raw and raw.endswith(b"\n")
    rows = read_output_csv(out)
    assert [r.case_id for r in rows] == ids
    with out.open(encoding="utf-8", newline="") as fh:
        text = fh.read()
    for r in rows:
        assert r.json_cell("allocations_json") in text.replace('""', '"')
        assert str(r.unallocated_budget_usd) == WORKED[r.case_id]["unallocated_budget_usd"]
    t = load_trace(settings.runs_dir / "dry" / "traces" / "case_01.json")
    assert [x.to_state for x in t.state_transitions][-4:] == [S.FALLBACK_SKELETON, S.VERIFY, S.CHECKPOINT, S.DONE]
    assert t.screening.screen_degraded                                       # dry run: heuristic screen, flagged
    before = out.read_bytes()
    again = await orch(settings, routing, "dry", dry_run=True).run(requests_for(*ids), output=out)
    assert again.skipped == 4 and again.processed == 0 and out.read_bytes() == before   # resume: nothing re-run
    store = CheckpointStore.for_run(settings.runs_dir, "dry")
    with pytest.raises(OutputIncomplete):
        write_output_csv(store, [*ids, "case_02"], settings.runs_dir / "x.csv")           # missing case: no CSV
    assert not (settings.runs_dir / "x.csv").exists() and not (settings.runs_dir / "x.csv.tmp").exists()
    store.append("case_02", "f" * 64, {"row": {"case_id": "case_02"}, "budget_usd": 1, "hard_ok": False})
    with pytest.raises(OutputIncomplete):
        write_output_csv(store, ["case_02"], settings.runs_dir / "y.csv")                 # invariant flag: no CSV


async def test_all_37_samples_dry_run_match_worked_plans(settings, routing) -> None:
    reqs = load_requests(SAMPLES)
    out = settings.runs_dir / "dry37.csv"
    rep = await orch(settings, routing, "dry37", dry_run=True).run(reqs, output=out)
    assert rep.processed == 37 and not rep.failed
    rows = {r.case_id: r for r in read_output_csv(out)}
    for cid, w in WORKED.items():
        r = rows[cid]
        assert sorted((a.scope.scope_id, a.ad_variant_id, a.allocation_usd) for a in r.allocations) == sorted(
            (a["scope"]["scope_id"], a["ad_variant_id"], a["allocation_usd"]) for a in json.loads(w["allocations_json"]))
        assert r.unallocated_budget_usd == int(w["unallocated_budget_usd"])
        got = {(m.scope.scope_id, m.ad_variant_id): m.model_dump(mode="json", exclude_none=False) for m in r.decision_metrics}
        for e in json.loads(w["decision_metrics_json"]):
            g = got[(e["scope"]["scope_id"], e["ad_variant_id"])]
            for side in ("primary", "secondary"):
                for k, v in e[side].items():
                    assert g[side][k] == v, (cid, side, k)

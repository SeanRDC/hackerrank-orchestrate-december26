"""evaluation.md (one verdict per scored case) and usage_report.md (from the run's usage.jsonl + media ledger)."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from agent.jsonl import read_jsonl
from agent.routing import Routing

from .deterministic import CaseVerdict, summarize


def evaluation_md(verdicts: Sequence[CaseVerdict], *, run_id: str, judged: dict[str, dict], judge_note: str) -> str:
    s = summarize(verdicts)
    tiers = defaultdict(lambda: defaultdict(int))
    for v in verdicts:
        tiers[v.tier][v.verdict] += 1
    lines = [f"# Evaluation — run `{run_id}`", "",
             f"Generated {datetime.now(timezone.utc).isoformat(timespec='seconds')} by `python code/main.py evaluate`.", "",
             "## Summary", "",
             f"- Scored cases: **{len(verdicts)}** — PASS {s['PASS']} · WARN {s['WARN']} · FAIL {s['FAIL']}",
             "- Layer 1 (deterministic, all cases): §1.7 hard invariants (budget reconciliation, eligibility, campaign "
             "ads, delivered placements, fundable metrics, scope/ad caps), plan and metric equality with an independent "
             "engine recomputation, citation allowlist and §1.9 mandatory citations, brief matched by header.",
             f"- Layer 2 (LLM rubric): {judge_note}",
             "- WARN = Layer 1 passes but the row used the deterministic skeleton, heuristic screening, the LLM time "
             "budget, a quarantine, or creative evidence that was not inspected.", "",
             "| Tier | PASS | WARN | FAIL |", "|---|---|---|---|"]
    for t in ("A", "B", "C"):
        lines.append(f"| {t} | {tiers[t]['PASS']} | {tiers[t]['WARN']} | {tiers[t]['FAIL']} |")
    if judged:
        lines += ["", "## Layer 2 sample", "", "| case_id | evidence | reasoning | decision | judge model | same_family_judge |",
                  "|---|---|---|---|---|---|"]
        for cid, j in judged.items():
            if "evidence" in j:
                lines.append(f"| {cid} | {j['evidence']} | {j['reasoning']} | {j['decision']} | {j['model']} | {j['same_family_judge']} |")
            else:
                lines.append(f"| {cid} | – | – | – | {j.get('status')} | – |")
    lines += ["", "## Per-case verdicts", "", "| case_id | tier | family | verdict | reason | pipeline steps |",
              "|---|---|---|---|---|---|"]
    for v in verdicts:
        reason = "; ".join(v.reasons).replace("|", "/")[:220]
        lines.append(f"| {v.case_id} | {v.tier} | {v.family} | {v.verdict} | {reason} | {' → '.join(v.steps)} |")
    return "\n".join(lines) + "\n"


def _agg(rows):
    agg = defaultdict(lambda: defaultdict(float))
    for r in rows:
        a = agg[r["model"]]
        a["attempts"] += 1
        a["ok"] += r["status"] == "ok"
        for k in ("prompt_tokens", "cached_tokens", "completion_tokens", "total_tokens", "audio_seconds",
                  "billed_audio_seconds"):
            a[k] += float(r.get(k) or 0)
    return agg


def _cost(model: str, a, routing: Routing) -> float:
    p = routing.pricing.models.get(model)
    if p is None:
        return 0.0
    if p.per_audio_hour is not None:
        return a["billed_audio_seconds"] / 3600 * p.per_audio_hour
    cached = a["cached_tokens"]
    inp = a["prompt_tokens"] - cached
    return (inp * (p.input_per_m or 0) + cached * (p.cached_input_per_m or p.input_per_m or 0)
            + a["completion_tokens"] * (p.output_per_m or 0)) / 1e6


def usage_md(run_usage: Path, media_usage: Path, routing: Routing, *, run_id: str, n_cases: int) -> str:
    lines = [f"# Usage report — run `{run_id}`", "",
             f"Source: `runs/{run_id}/usage.jsonl` (the run that produced `output.csv`). Prices: `config/models.yaml` "
             f"(as of {routing.pricing.as_of}; {routing.pricing.source}). Groq Free Tier bills $0; costs below are "
             "estimated list prices.", ""]
    for title, path in (("Agent run (output.csv)", run_usage), ("One-time media indexing (separate)", media_usage)):
        rows = read_jsonl(path) if path.exists() else []
        agg = _agg(rows)
        lines += [f"## {title}", "", "| provider | model | calls (ok/attempts) | input | cached input | output | total | audio s | est. USD |",
                  "|---|---|---|---|---|---|---|---|---|"]
        tot = defaultdict(float)
        for m, a in sorted(agg.items()):
            c = _cost(m, a, routing)
            tot["cost"] += c
            for k in ("prompt_tokens", "cached_tokens", "completion_tokens", "total_tokens", "ok", "attempts"):
                tot[k] += a[k]
            lines.append(f"| groq | {m} | {int(a['ok'])}/{int(a['attempts'])} | {int(a['prompt_tokens'])} | "
                         f"{int(a['cached_tokens'])} | {int(a['completion_tokens'])} | {int(a['total_tokens'])} | "
                         f"{a['audio_seconds']:.1f} | {c:.4f} |")
        lines.append(f"| **total** | | {int(tot['ok'])}/{int(tot['attempts'])} | {int(tot['prompt_tokens'])} | "
                     f"{int(tot['cached_tokens'])} | {int(tot['completion_tokens'])} | {int(tot['total_tokens'])} | | "
                     f"{tot['cost']:.4f} |")
        if title.startswith("Agent"):
            lines += ["", f"- Per request (÷ {n_cases}): {tot['total_tokens'] / n_cases:.1f} tokens, "
                          f"${tot['cost'] / n_cases:.6f} estimated."]
        lines.append("")
    return "\n".join(lines)

"""Campaign-plan agent CLI (docs/architecture_spec.md §3.1).

    python code/main.py                      # = run on dataset/marketing_requests.csv -> output.csv (live)
    python code/main.py run [--requests CSV] [--output CSV] [--run-id RUN] [--limit N] [--cases a,b]
                            [--samples] [--dry-run-deterministic]
    python code/main.py resume --run-id RUN
    python code/main.py index-media [--rebuild] [--retry-degraded] [--audio-only] [--only PATH ...]
    python code/main.py usage --run-id RUN
    python code/main.py evaluate --run-id RUN            # Step 10 (not implemented yet: exits 2)

`run` checkpoints every case under runs/<run_id>/ and rebuilds the output CSV from the checkpoint only;
it fails closed (no CSV) unless every selected case is present and passes the hard invariants.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

COMMANDS = ("run", "resume", "evaluate", "index-media", "usage")
NOT_IMPLEMENTED_EXIT = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="main.py", description="Campaign-plan agent (HackerRank Orchestrate, Dec 2026)")
    sub = parser.add_subparsers(dest="command", metavar="{" + ",".join(COMMANDS) + "}")

    run = sub.add_parser("run", help="generate the output CSV for every request (default)")
    run.add_argument("--requests", type=str, default=None, help="requests CSV (default dataset/marketing_requests.csv)")
    run.add_argument("--output", type=str, default=None, help="output CSV (default ./output.csv at the repo root)")
    run.add_argument("--limit", type=int, default=None, help="process only the first N requests (dev)")
    run.add_argument("--cases", type=str, default=None, help="comma-separated case_ids (dev)")
    run.add_argument("--run-id", type=str, default=None, help="explicit run id (default: timestamp)")
    run.add_argument("--samples", action="store_true", help="run on sample_marketing_requests.csv")
    run.add_argument("--deterministic-tier-a", action="store_true", help="Tier A narration from the template (0 tokens)")
    run.add_argument("--llm-time-budget-sec", type=float, default=None,
                     help="wall-clock budget for live LLM calls; later cases go through FALLBACK_SKELETON")
    run.add_argument("--skip-live-screen", action="store_true", help="heuristic screening only (flagged screen_degraded)")
    run.add_argument("--dry-run-deterministic", action="store_true",
                     help="no LLM calls: deterministic skeleton through verifier, checkpoint, traces and CSV writer")

    resume = sub.add_parser("resume", help="continue an interrupted run from its checkpoint")
    resume.add_argument("--run-id", type=str, required=True)

    ev = sub.add_parser("evaluate", help="run the dual-layer evaluator on a finished run")
    ev.add_argument("--run-id", type=str, required=True)
    ev.add_argument("--skip-judge", "--deterministic-only", dest="skip_judge", action="store_true",
                    help="deterministic layer only")
    ev.add_argument("--judge-sample", type=int, default=10, help="Layer-2 judge on N diverse cases (C/B/A)")
    ev.add_argument("--output", type=str, default=None, help="output CSV to audit (default: the run's output)")

    idx = sub.add_parser("index-media", help="build code/media/media_index.jsonl")
    idx.add_argument("--rebuild", action="store_true", help="ignore cached entries and re-index every asset")
    idx.add_argument("--retry-degraded", action="store_true", help="re-index entries marked degraded")
    idx.add_argument("--limit", type=int, default=None, help="index at most N new assets (dev)")
    idx.add_argument("--only", nargs="*", default=None, help="restrict to these media paths (media/<brand>/<file>)")
    idx.add_argument("--audio-only", action="store_true",
                     help="Whisper transcripts only (no vision calls); merged into vision entries later")
    idx.add_argument("--tpd-from-server", action="store_true",
                     help="ignore the unverified local TPD seeds; let Groq's 429 decide (resume-safe)")

    usage = sub.add_parser("usage", help="summarize a run's usage ledger")
    usage.add_argument("--run-id", type=str, required=True)
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """No subcommand (bare `python code/main.py`, or only run-options such as `--limit 5`) means `run`."""
    tokens = list(argv or [])
    if not tokens or (tokens[0].startswith("-") and tokens[0] not in ("-h", "--help")):
        tokens = ["run", *tokens]
    return build_parser().parse_args(tokens)


def _select(requests, limit, cases):
    if cases:
        wanted = [c.strip() for c in cases.split(",") if c.strip()]
        by = {r.case_id: r for r in requests}
        missing = [c for c in wanted if c not in by]
        if missing:
            raise SystemExit(f"unknown case_ids: {missing}")
        requests = [r for r in requests if r.case_id in set(wanted)]
    if limit is not None:
        requests = requests[:limit]
    return requests


async def _run(cfg: dict) -> int:
    from agent.groq_client import GroqClient
    from agent.orchestrator import Orchestrator, prime_tpd_from_ledgers, write_run_config
    from agent.redaction import install_logging
    from agent.routing import load_routing
    from config.settings import get_settings
    from data.loaders import load_requests
    from media.index import load_media_index

    s = get_settings()
    install_logging("WARNING")
    routing = load_routing(s.models_config)
    requests = _select(load_requests(Path(cfg["requests"])), cfg.get("limit"), cfg.get("cases"))
    write_run_config(s.runs_dir, cfg["run_id"], cfg)
    index = load_media_index(s.media_index_path, dataset_dir=s.dataset_dir) if s.media_index_path.exists() else None
    usage_path = s.runs_dir / cfg["run_id"] / "usage.jsonl"
    client = None
    if not cfg["dry_run"]:
        client = GroqClient(s, routing, run_id=cfg["run_id"], usage_path=usage_path)
        spent = prime_tpd_from_ledgers(client, s.runs_dir)
        if spent:
            print(f"primed TPD from today's ledgers: {spent}", file=sys.stderr)
    try:
        orch = Orchestrator(s, routing, run_id=cfg["run_id"], requests_path=Path(cfg["requests"]), client=client,
                            dry_run=cfg["dry_run"], media_index=index,
                            deterministic_tier_a=cfg.get("deterministic_tier_a", False),
                            llm_time_budget_s=cfg.get("llm_time_budget_sec"), live_screen=not cfg.get("skip_live_screen", False))
        rep = await orch.run(requests, output=Path(cfg["output"]))
    finally:
        if client is not None:
            await client.aclose()
    print(json.dumps(rep.__dict__, indent=2, default=str))
    return 0 if rep.output and not rep.failed else 1


async def _evaluate(args) -> int:
    from agent.checkpoint import CheckpointStore
    from agent.redaction import install_logging
    from agent.routing import load_routing
    from agent.tools import ToolContext
    from agent.trace import atomic_write_text
    from config.settings import get_settings
    from evaluation.deterministic import audit, summarize
    from evaluation.report import evaluation_md, usage_md
    from verifier.writer import read_output_csv

    s = get_settings()
    install_logging("WARNING")
    routing = load_routing(s.models_config)
    cfg = json.loads((s.runs_dir / args.run_id / "run_config.json").read_text(encoding="utf-8"))
    output = Path(args.output).resolve() if args.output else Path(cfg["output"])
    store = CheckpointStore.for_run(s.runs_dir, args.run_id)
    verdicts = audit(s.dataset_dir, Path(cfg["requests"]), output, store)
    judged: dict = {}
    note = "skipped (`--deterministic-only`)."
    if not args.skip_judge and args.judge_sample > 0:
        from agent.groq_client import GroqClient
        from agent.orchestrator import prime_tpd_from_ledgers
        from evaluation.judge import judge_sample, pick_sample
        client = GroqClient(s, routing, run_id=args.run_id + "-judge", usage_path=s.runs_dir / args.run_id / "judge_usage.jsonl")
        prime_tpd_from_ledgers(client, s.runs_dir)
        try:
            rows = {r.case_id: r for r in read_output_csv(output)}
            with ToolContext.open(s.dataset_dir, request_files=(cfg["requests"],)) as ctx:
                sample = pick_sample(verdicts, args.judge_sample)
                judged = await judge_sample(client, ctx, rows, sample, CheckpointStore.for_run(s.runs_dir, args.run_id, "judge"))
        finally:
            await client.aclose()
        ok = sum(1 for j in judged.values() if "evidence" in j)
        note = (f"sample of {len(judged)} diverse cases (C/B/A round-robin), {ok} judged; qwen is today's preferred "
                "cross-family judge, gpt-oss-120b fallback is flagged `same_family_judge`.")
        for v in verdicts:
            j = judged.get(v.case_id)
            if j and "evidence" in j and v.verdict == "PASS" and min(j["evidence"], j["reasoning"], j["decision"]) <= 1:
                v.verdict = "WARN"
                v.reasons.append("judge pillar <= 1")
    out_dir = CODE_DIR / "evaluation"
    atomic_write_text(out_dir / "evaluation.md", evaluation_md(verdicts, run_id=args.run_id, judged=judged, judge_note=note))
    atomic_write_text(out_dir / "usage_report.md", usage_md(s.runs_dir / args.run_id / "usage.jsonl",
                                                            s.runs_dir / "media_index_usage.jsonl", routing,
                                                            run_id=args.run_id, n_cases=len(verdicts)))
    print(json.dumps({"verdicts": summarize(verdicts), "judged": len(judged)}, indent=2))
    return 0 if all(v.verdict != "FAIL" for v in verdicts) else 1


def _usage(run_id: str) -> int:
    from agent.jsonl import read_jsonl
    from config.settings import get_settings
    s = get_settings()
    path = s.runs_dir / run_id / "usage.jsonl"
    if not path.exists():
        print(f"no usage ledger at runs/{run_id}/usage.jsonl", file=sys.stderr)
        return 1
    agg: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in read_jsonl(path):
        a = agg[r["model"]]
        a["attempts"] += 1
        a["ok"] += r["status"] == "ok"
        for k in ("prompt_tokens", "cached_tokens", "completion_tokens", "total_tokens"):
            a[k] += int(r.get(k) or 0)
    print(json.dumps({m: dict(v) for m, v in sorted(agg.items())}, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.command == "index-media":
        from media.index import cli
        return cli(args)
    if args.command == "evaluate":
        return asyncio.run(_evaluate(args))
    if args.command == "usage":
        return _usage(args.run_id)
    from config.settings import REPO_ROOT, get_settings
    s = get_settings()
    if args.command == "resume":
        cfg_path = s.runs_dir / args.run_id / "run_config.json"
        if not cfg_path.exists():
            print(f"no run_config.json for run {args.run_id}", file=sys.stderr)
            return 1
        return asyncio.run(_run(json.loads(cfg_path.read_text(encoding="utf-8"))))
    requests = args.requests or str(s.dataset_dir / ("sample_marketing_requests.csv" if args.samples
                                                     else "marketing_requests.csv"))
    run_id = args.run_id or ("dry-" if args.dry_run_deterministic else "run-") + datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ")
    cfg = {"run_id": run_id, "requests": str(Path(requests).resolve()),
           "output": str(Path(args.output).resolve() if args.output else (REPO_ROOT / "output.csv")),
           "limit": args.limit, "cases": args.cases, "dry_run": bool(args.dry_run_deterministic),
           "deterministic_tier_a": bool(args.deterministic_tier_a), "llm_time_budget_sec": args.llm_time_budget_sec,
           "skip_live_screen": bool(args.skip_live_screen)}
    return asyncio.run(_run(cfg))


if __name__ == "__main__":
    sys.exit(main())

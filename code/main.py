"""Campaign-plan agent CLI (docs/architecture_spec.md §3.1).

    python code/main.py                      # = run (README quick-start command)
    python code/main.py run [--limit N] [--cases case_36,case_37]
    python code/main.py resume --run-id RUN
    python code/main.py evaluate --run-id RUN
    python code/main.py index-media [--rebuild]
    python code/main.py usage --run-id RUN

`index-media` is implemented (Step 7, media/index.py). Every other command still reports that its stage is
not implemented yet and exits with status 2, so nothing can silently produce an incomplete output.csv.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

COMMANDS = ("run", "resume", "evaluate", "index-media", "usage")
NOT_IMPLEMENTED_EXIT = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="main.py", description="Campaign-plan agent (HackerRank Orchestrate, Dec 2026)")
    sub = parser.add_subparsers(dest="command", metavar="{" + ",".join(COMMANDS) + "}")

    run = sub.add_parser("run", help="generate output.csv for every scored request (default)")
    run.add_argument("--limit", type=int, default=None, help="process only the first N requests (dev)")
    run.add_argument("--cases", type=str, default=None, help="comma-separated case_ids (dev)")
    run.add_argument("--run-id", type=str, default=None, help="explicit run id (default: timestamp)")
    run.add_argument("--samples", action="store_true", help="run on sample_marketing_requests.csv")

    resume = sub.add_parser("resume", help="continue an interrupted run from its checkpoint")
    resume.add_argument("--run-id", type=str, required=True)

    ev = sub.add_parser("evaluate", help="run the dual-layer evaluator on a finished run")
    ev.add_argument("--run-id", type=str, required=True)
    ev.add_argument("--skip-judge", action="store_true", help="deterministic layer only")

    idx = sub.add_parser("index-media", help="build code/media/media_index.jsonl")
    idx.add_argument("--rebuild", action="store_true", help="ignore cached entries and re-index every asset")
    idx.add_argument("--retry-degraded", action="store_true", help="re-index entries marked degraded")
    idx.add_argument("--limit", type=int, default=None, help="index at most N new assets (dev)")
    idx.add_argument("--only", nargs="*", default=None, help="restrict to these media paths (media/<brand>/<file>)")
    idx.add_argument("--tpd-from-server", action="store_true",
                     help="ignore the unverified local TPD seeds; let Groq's 429 decide (resume-safe)")

    usage = sub.add_parser("usage", help="write evaluation/usage_report.md for a run")
    usage.add_argument("--run-id", type=str, required=True)
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """No subcommand (bare `python code/main.py`, or only run-options such as `--limit 5`) means `run`."""
    tokens = list(argv or [])
    if not tokens or (tokens[0].startswith("-") and tokens[0] not in ("-h", "--help")):
        tokens = ["run", *tokens]
    return build_parser().parse_args(tokens)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.command == "index-media":
        from media.index import cli
        return cli(args)
    stage = {"run": "Steps 4-7 (repository, engine, agent, verifier)", "resume": "Step 6 (checkpointing)",
             "evaluate": "Step 8 (evaluator)", "index-media": "the media step", "usage": "Step 8 (reports)"}
    print(f"`{args.command}` is not implemented yet; it lands in {stage[args.command]}.", file=sys.stderr)
    return NOT_IMPLEMENTED_EXIT


if __name__ == "__main__":
    sys.exit(main())

# Campaign-plan agent — HackerRank Orchestrate (December 2026)

A hybrid neuro-symbolic agent that answers each media-planning request with a verified allocation plan. Python
computes every number (eligibility, caps, metrics, allocations, test cost and timing); Groq-hosted LLMs only write
the narrative, A/B findings, proposed-test wording, creative recommendations and placement-compliance judgements
over pre-indexed media facts. Every LLM field is verified against the case's facts before it reaches `output.csv`.

## Setup

```bash
python -m venv .venv
.venv/Scripts/activate            # Windows   (POSIX: source .venv/bin/activate)
pip install -r code/requirements.txt
cp code/.env.example .env         # repo root; set GROQ_API_KEY (never commit .env)
```

Python 3.14, exact `==` pins. `ffmpeg`/`ffprobe` are only needed to rebuild the media index (it ships prebuilt in
`media/media_index.jsonl`).

## Reproduce

```bash
python code/main.py                               # = run: dataset/marketing_requests.csv -> ./output.csv
python code/main.py run --run-id final_500 --deterministic-tier-a --llm-time-budget-sec 210   # submitted run
python code/main.py evaluate --run-id final_500 --judge-sample 10                            # evaluation/*.md
python code/main.py run --samples --dry-run-deterministic --output runs/dry.csv               # 0-token check
python code/main.py resume --run-id RUN           # continue an interrupted run from its checkpoint
python code/main.py index-media [--audio-only]    # rebuild media/media_index.jsonl
python -m pytest code -W error                    # offline test suite (respx mocks, no tokens)
```

## Architecture

| Layer | Modules | Role |
|---|---|---|
| Data | `data/` | read-only, cutoff-enforced SQLite repository (`mode=ro&immutable=1`, allowlisted columns, `as_of` applied twice), header-matched briefs, validated media paths, dataset SHA-256 manifest |
| Engine | `engine/` | deterministic taxonomy (18 families → tiers A/B/C), parameter extraction with verbatim spans, caps, metric facts (Decimal, half-even), allocation solvers (greedy, block, reservation, booking options), A/B aggregation & isolation, test feasibility, citations → `EvidenceBundle` |
| Media | `media/` | one-time index: ffprobe, ≤ 9 (v1) / 4 (v2, 2×2 contact sheet) keyframes per video from segment windows, Whisper transcripts, qwen vision OCR/visual facts, keyed by `(media_path, sha256, prompt_version)` |
| Agent | `agent/` | state machine `NEW → SCREEN → TRIAGE → EVIDENCE → ENRICH → SYNTHESIZE → VERIFY → REPAIR(≤2) / FALLBACK_SKELETON → CHECKPOINT → DONE` (+ `QUARANTINE`), typed read-only tool layer, prompt-guard screening, cache-friendly static prompts with `<untrusted_data>` envelopes, Groq client (header-driven rate limiter, circuit breakers, TPD spillover, usage ledger), redacted per-case traces, fsync'd checkpoints |
| Verifier | `verifier/` | hard §1.7 invariants (fail closed) + repairable checks: numbers anchored to facts, ID allowlist, formula-injection guard, length caps, A/B isolation & grounding, timestamp bounds, compliance fact keys; atomic CSV writer rebuilt from the checkpoint only |
| Evaluation | `evaluation/` | Layer 1 deterministic audit of every case + Layer 2 LLM rubric on a sample → `evaluation.md` (one verdict per case), `usage_report.md`, scored traces in `evaluation/traces/` |

Model routing (`config/models.yaml`): Tier A narrates with `openai/gpt-oss-20b`, Tier B/C alternate between
`gpt-oss-120b`- and `gpt-oss-20b`-first chains so both Free-Tier buckets work in parallel; `qwen/qwen3.8-27b` does
vision indexing and cross-family judging. A model below 15 % of its daily tokens is skipped (spillover); one under
5 % is pre-opened. If every model is unavailable, or the wall-clock LLM budget is spent, the case takes the
deterministic skeleton (flagged in the trace and as WARN in `evaluation.md`), so a run always yields a complete,
verified CSV or none at all.

A/B logic: arms are pooled only when every delivery is settled; a comparison credits one element only when its
narratives state a single change; `varied`/`held_fixed` are parsed from the templated narratives.

## Cost & nondeterminism

Groq Free Tier bills $0; `evaluation/usage_report.md` lists tokens and estimated list-price cost per model for the
submitted run, with media indexing itemized separately. Sampling is temperature 0 with a fixed seed, but hosted
LLM output can still vary between runs; allocations, metrics, unallocated amounts and citations are deterministic
and identical on every run (37/37 worked samples reproduced exactly on every contract field). Rows rendered by the
skeleton (Tier A under `--deterministic-tier-a`, or cases past the LLM time budget) are fully deterministic.

#!/usr/bin/env python3
"""Read-only audit of code/media/media_index.jsonl and runs/media_index_usage.jsonl (Step 7).

    python code/tools/audit_media_index.py [--json] [--spot media/x/y.mp4:3000-4000 ...]

Reports: coverage of the 88 referenced files (clean / degraded / missing / stale hash), API calls, tokens,
audio seconds, 429s and elapsed wall time per model from the indexing ledger, and the requests used today
against each model's RPD. Never writes, never calls the network.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))

from agent.jsonl import read_jsonl  # noqa: E402
from agent.routing import load_routing  # noqa: E402
from config.settings import get_settings  # noqa: E402
from data.loaders import resolve_media_part  # noqa: E402
from data.repository import Repository  # noqa: E402
from media.index import ACCEPTED_PROMPT_VERSIONS, PROMPT_VERSION, MediaIndex, discover_assets, file_sha256, read_entries  # noqa: E402


def audit() -> dict:
    s = get_settings()
    routing = load_routing(s.models_config)
    with Repository(s.dataset_dir) as repo:
        assets = discover_assets(repo)
    entries, bad = read_entries(s.media_index_path)
    latest = MediaIndex(entries).by_path
    cov = Counter()
    degraded, missing, stale = [], [], []
    for a in assets:
        e = latest.get(a.media_path)
        if e is None:
            missing.append(a.media_path)
            continue
        if e.sha256 != file_sha256(resolve_media_part(a.media_path, s.dataset_dir)):
            stale.append(a.media_path)
            continue
        cov[f"{a.kind}_{'degraded' if e.degraded else 'clean'}_{e.vision_status}"] += 1
        if a.kind == "video":
            cov["videos_with_transcript"] += e.transcript is not None
        if e.degraded:
            degraded.append({"media_path": a.media_path, "reasons": list(e.degraded_reasons)})
    ledger = read_jsonl(s.runs_dir / "media_index_usage.jsonl")
    per = defaultdict(Counter)
    times = []
    for r in ledger:
        m = per[r["model"]]
        m["attempts"] += 1
        m[f"status:{r['status']}"] += 1
        if r["status"] == "ok":
            m["ok_calls"] += 1
        for k in ("prompt_tokens", "cached_tokens", "completion_tokens", "total_tokens"):
            m[k] += r.get(k) or 0
        m["audio_seconds"] += r.get("audio_seconds") or 0
        m["billed_audio_seconds"] += r.get("billed_audio_seconds") or 0
        times.append(datetime.fromisoformat(r["ts"]))
    today = max(times).date() if times else None
    headroom = {}
    for model, m in per.items():
        rpd = routing.models[model].limits.rpd
        used_today = sum(1 for r in ledger if r["model"] == model and datetime.fromisoformat(r["ts"]).date() == today
                         and r["status"] not in ("skipped_breaker_open", "skipped_breaker_half_open"))
        headroom[model] = {"rpd": rpd, "requests_logged_today_utc": used_today,
                           "rpd_remaining_est": None if rpd is None else rpd - used_today}
    runs = sorted({r["run_id"] for r in ledger})
    by_run = {}
    for rid in runs:
        ts = [datetime.fromisoformat(r["ts"]) for r in ledger if r["run_id"] == rid]
        by_run[rid] = {"first": min(ts).isoformat(timespec="seconds"), "last": max(ts).isoformat(timespec="seconds"),
                       "span_s": round((max(ts) - min(ts)).total_seconds(), 1), "attempts": len(ts)}
    return {"prompt_version": PROMPT_VERSION, "accepted_versions": list(ACCEPTED_PROMPT_VERSIONS), "referenced_files": len(assets),
            "videos": sum(a.kind == "video" for a in assets), "images": sum(a.kind == "image" for a in assets),
            "coverage": dict(cov), "degraded": degraded, "missing": missing, "stale": stale,
            "invalid_lines": bad, "index_lines": len(entries),
            "per_model": {k: dict(v) for k, v in sorted(per.items())}, "headroom": headroom, "runs": by_run}


def spot(spec: str) -> dict:
    s = get_settings()
    path, _, window = spec.partition(":")
    entries, _ = read_entries(s.media_index_path)
    e = MediaIndex(entries).entry(path)
    if e is None:
        return {"media_path": path, "error": "not indexed"}
    out = {"media_path": path, "kind": e.kind, "degraded": e.degraded, "summary": e.summary.model_dump(mode="json")}
    if e.kind == "video":
        lo, hi = (int(x) for x in window.split("-")) if window else (0, 10 ** 9)
        out["frames"] = [f.model_dump(mode="json", include={"timestamp_ms", "timestamp_mmss", "on_screen_text",
                                                             "visual_summary", "cta_shown"})
                         for f in e.frames if lo <= f.timestamp_ms <= hi]
        out["transcript"] = [x.model_dump(mode="json", include={"start_mmss", "end_mmss", "text", "likely_no_speech"})
                             for x in (e.transcript.segments if e.transcript else ()) if x.end_ms >= lo and x.start_ms <= hi]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spot", nargs="*", default=())
    args = ap.parse_args(argv)
    report = {"audit": audit(), "spot_checks": [spot(x) for x in args.spot]}
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())

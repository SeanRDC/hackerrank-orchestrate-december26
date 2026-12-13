#!/usr/bin/env python3
"""Read-only Groq account probe: GET /openai/v1/models vs config/models.yaml (spec §7 OPEN-4).

    .venv/Scripts/python code/tools/probe_models.py      (Windows)
    .venv/bin/python code/tools/probe_models.py          (POSIX)

Prints only model slugs and public metadata; the API key is never printed or logged. Exit codes:
0 all configured slugs active · 1 mismatch (missing/inactive slug) · 3 no GROQ_API_KEY · 4 auth/transport error.
"""
from __future__ import annotations

import asyncio
import difflib
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))

from agent.groq_client import AuthError, GroqClient, GroqError  # noqa: E402
from agent.redaction import install_logging  # noqa: E402
from agent.routing import load_routing  # noqa: E402
from config.settings import get_settings  # noqa: E402


async def probe() -> int:
    settings = get_settings()
    install_logging("WARNING")
    if settings.groq_api_key is None or not settings.groq_api_key.get_secret_value().strip():
        print("GROQ_API_KEY not set: create a git-ignored .env at the repo root (see code/.env.example).")
        return 3
    routing = load_routing(settings.models_config)
    scratch = settings.runs_dir / "_probe"
    async with GroqClient(settings, routing, run_id="probe", usage_path=scratch / "usage.jsonl") as client:
        try:
            listed = await client.list_models()
        except AuthError as exc:
            print(f"auth failed: {exc}")
            return 4
        except GroqError as exc:
            print(f"probe failed: {exc}")
            return 4
    by_id = {m.get("id"): m for m in listed}
    print(f"account lists {len(by_id)} models")
    bad = 0
    for slug in routing.models:
        m = by_id.get(slug)
        if m is None:
            bad += 1
            near = difflib.get_close_matches(slug, [k for k in by_id if k], n=3, cutoff=0.5)
            print(f"  MISSING  {slug:40s} closest: {near}")
            continue
        active = m.get("active", True)
        bad += not active
        print(f"  {'OK      ' if active else 'INACTIVE'} {slug:40s} ctx={m.get('context_window')} "
              f"max_completion={m.get('max_completion_tokens')} owned_by={m.get('owned_by')}")
    print("all configured slugs active" if not bad else f"{bad} configured slug(s) missing or inactive")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(probe()))

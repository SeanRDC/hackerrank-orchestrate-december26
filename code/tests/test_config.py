"""settings.py, models.yaml routing matrix, JSONL helper, strict LLM schemas and the CLI stub."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

import main
from agent.jsonl import append_jsonl, read_jsonl
from config.settings import Settings
from schemas.llm import CreativeOut, JudgeVerdictOut, NarrationOut, ProposedTestDesignOut, strict_json_schema
from tests.conftest import FAKE_KEY


# ------------------------------------------------------------------------------------------- settings
def test_free_tier_defaults(settings: Settings) -> None:
    assert settings.per_model_concurrency == 1 and settings.global_concurrency == 3
    assert settings.groq_base_url == "https://api.groq.com/openai/v1"
    assert settings.guard_chunk_tokens == 350 and settings.guard_chunk_overlap_tokens == 50


def test_api_key_is_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", FAKE_KEY)
    s = Settings(_env_file=None)
    assert FAKE_KEY not in repr(s) and FAKE_KEY not in str(s.model_dump()) and FAKE_KEY not in s.model_dump_json()
    assert s.require_api_key() == FAKE_KEY


def test_missing_key_raises(settings: Settings) -> None:
    with pytest.raises(RuntimeError, match="GROQ_API_KEY"):
        settings.require_api_key()


def test_env_overrides_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORCH_GLOBAL_CONCURRENCY", "5")
    assert Settings(_env_file=None).global_concurrency == 5
    with pytest.raises(ValidationError):
        Settings(_env_file=None, per_model_concurrency=4, global_concurrency=3)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, groq_base_url="http://insecure.example")


# --------------------------------------------------------------------------------------------- routing
def test_routing_matrix(routing) -> None:
    assert routing.account_tier == "free"
    expected = {"openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b",
                "meta-llama/llama-prompt-guard-2-86m", "meta-llama/llama-prompt-guard-2-22m",
                "whisper-large-v3-turbo", "whisper-large-v3"}
    assert set(routing.models) == expected
    assert routing.chain("narrate")[0] == "openai/gpt-oss-20b"
    assert routing.chain("reason")[0] == routing.chain("creative")[0] == "openai/gpt-oss-120b"
    judge = routing.roles["judge"]
    assert routing.models[judge.chain[0]].family != "gpt-oss"              # cross-family judge
    assert judge.same_family_flag_models == ["openai/gpt-oss-120b"]
    assert routing.pricing.as_of and routing.pricing.source and set(routing.pricing.models) == expected
    assert routing.models["qwen/qwen3.8-27b"].supports("vision")
    assert routing.chain("screen") == ["meta-llama/llama-prompt-guard-2-86m", "meta-llama/llama-prompt-guard-2-22m"]
    assert routing.chain("media_asr") == ["whisper-large-v3-turbo", "whisper-large-v3"]


# ----------------------------------------------------------------------------------------------- jsonl
def test_jsonl_append_is_redacted_and_tolerates_truncated_tail(tmp_path: Path) -> None:
    p = tmp_path / "x.jsonl"
    append_jsonl(p, {"a": 1, "note": f"Bearer {FAKE_KEY}"})
    append_jsonl(p, {"a": 2})
    with p.open("a", encoding="utf-8") as fh:
        fh.write('{"a": 3, "trunc')                     # simulated crash mid-write
    rows = read_jsonl(p)
    assert [r["a"] for r in rows] == [1, 2] and FAKE_KEY not in p.read_text(encoding="utf-8")
    assert b"\r\n" not in p.read_bytes()
    p.write_text('{"a":1}\nnot-json\n{"a":2}\n', encoding="utf-8")
    with pytest.raises(ValueError):
        read_jsonl(p)


# ---------------------------------------------------------------------------------------- llm schemas
@pytest.mark.parametrize("model", [NarrationOut, ProposedTestDesignOut, CreativeOut, JudgeVerdictOut])
def test_strict_schema_is_closed_and_ref_free(model) -> None:
    schema = strict_json_schema(model)
    text = json.dumps(schema)
    assert "$ref" not in text and "$defs" not in text

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(schema)


# ------------------------------------------------------------------------------------------------- cli
@pytest.mark.parametrize("argv,command", [([], "run"), (["--limit", "5"], "run"), (["run"], "run"),
                                          (["resume", "--run-id", "r1"], "resume"), (["evaluate", "--run-id", "r"], "evaluate"),
                                          (["index-media", "--rebuild"], "index-media"), (["usage", "--run-id", "r"], "usage")])
def test_cli_dispatch(argv: list[str], command: str) -> None:
    args = main.parse_args(argv)
    assert args.command == command
    if argv[:1] == ["--limit"]:
        assert args.limit == 5
    if command == "index-media":
        assert args.rebuild is True


def test_cli_stub_refuses_to_pretend(capsys: pytest.CaptureFixture[str]) -> None:
    assert main.main(["evaluate", "--run-id", "r"]) == main.NOT_IMPLEMENTED_EXIT      # Step 10 not built yet
    assert "not implemented" in capsys.readouterr().err

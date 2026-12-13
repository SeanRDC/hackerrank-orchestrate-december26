"""Typed runtime settings (docs/architecture_spec.md §3.1, §4, §5.4).

* ``GROQ_API_KEY`` is read from the environment or a git-ignored ``.env`` (repo root, then ``code/.env``)
  into a ``SecretStr``; it never appears in ``repr``/``model_dump``/logs.
* Every other knob uses the ``ORCH_`` prefix (see ``code/.env.example``).
* Defaults are Groq Free Tier safe (OPEN-2): one in-flight call per model, three overall.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

CODE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = CODE_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ORCH_",
        env_file=(REPO_ROOT / ".env", CODE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",          # unrelated variables in .env must not crash startup
        frozen=True,
        validate_default=True,
    )

    # --- secrets -------------------------------------------------------------------------------------
    groq_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("GROQ_API_KEY", "ORCH_GROQ_API_KEY"))

    # --- endpoints -----------------------------------------------------------------------------------
    groq_base_url: str = "https://api.groq.com/openai/v1"
    request_timeout_s: float = Field(default=60.0, gt=0, le=600)
    llm_seed: int = 20261213          # fixed sampling seed (temperature 0 + seed, spec §4.1 determinism)

    # --- paths ---------------------------------------------------------------------------------------
    repo_root: Path = REPO_ROOT
    code_dir: Path = CODE_DIR
    dataset_dir: Path = REPO_ROOT / "dataset"
    runs_dir: Path = REPO_ROOT / "runs"
    models_config: Path = CODE_DIR / "config" / "models.yaml"
    prompts_dir: Path = CODE_DIR / "config" / "prompts"
    media_index_path: Path = CODE_DIR / "media" / "media_index.jsonl"
    output_csv: Path = REPO_ROOT / "output.csv"

    # --- concurrency (Free Tier safe) ----------------------------------------------------------------
    per_model_concurrency: int = Field(default=1, ge=1, le=16)
    global_concurrency: int = Field(default=3, ge=1, le=32)

    # --- retries (§4.3) ------------------------------------------------------------------------------
    retry_max_attempts: int = Field(default=5, ge=1, le=10)
    retry_base_s: float = Field(default=1.0, gt=0)
    retry_cap_s: float = Field(default=60.0, gt=0)
    rate_limit_jitter_max_s: float = Field(default=0.5, ge=0)
    schema_retry_same_model: int = Field(default=1, ge=0, le=3)

    # --- circuit breaker (§2.4) ----------------------------------------------------------------------
    breaker_consecutive_failures: int = Field(default=5, ge=1)
    breaker_schema_window: int = Field(default=10, ge=1)
    breaker_schema_threshold: int = Field(default=3, ge=1)
    breaker_max_retry_after_s: float = Field(default=90.0, gt=0)
    breaker_cooldown_s: float = Field(default=60.0, gt=0)
    breaker_max_cooldown_s: float = Field(default=900.0, gt=0)

    # --- token estimation (§4.1) ---------------------------------------------------------------------
    chars_per_token: float = Field(default=3.5, gt=0)
    # Groq admits a vision request against ITPM with ~2,048 tokens per image regardless of resolution (live 429
    # bodies 2026-12-13: 3 frames + prompt = 6,490 requested); billing is lower (~880 per 360x640 frame).
    image_token_allowance: int = Field(default=2048, ge=0)

    # --- prompt guard (§5.3) -------------------------------------------------------------------------
    guard_chunk_tokens: int = Field(default=350, ge=32, le=480)
    guard_chunk_overlap_tokens: int = Field(default=50, ge=0, le=200)
    guard_threshold: float = Field(default=0.5, gt=0, lt=1)
    # A packed window (several short texts) at/above this score is drilled down text by text. Kept below the
    # quarantine threshold because packing can dilute one malicious member's score.
    guard_pack_drill_threshold: float = Field(default=0.25, gt=0, lt=1)

    # --- versions (part of every checkpoint input_hash) ----------------------------------------------
    prompt_versions: dict[str, str] = Field(default_factory=lambda: {
        "screen": "v1", "narrate": "v1", "reason": "v1", "creative": "v1",
        "extract": "v1", "judge": "v1", "media_vision": "v1", "media_asr": "v1",
    })

    # --- TPD spillover (Step 8) ---------------------------------------------------------------------
    tpd_spill_fraction: float = Field(default=0.15, ge=0, lt=1)   # skip a model below this share of its TPD

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @field_validator("groq_base_url")
    @classmethod
    def _https_only(cls, v: str) -> str:
        if not v.startswith("https://"):
            raise ValueError("groq_base_url must use https")
        return v.rstrip("/")

    @model_validator(mode="after")
    def _consistency(self) -> "Settings":
        if self.per_model_concurrency > self.global_concurrency:
            raise ValueError("per_model_concurrency cannot exceed global_concurrency")
        if self.guard_chunk_overlap_tokens >= self.guard_chunk_tokens:
            raise ValueError("guard overlap must be smaller than the chunk size")
        if self.retry_base_s > self.retry_cap_s or self.breaker_cooldown_s > self.breaker_max_cooldown_s:
            raise ValueError("base delays must not exceed their caps")
        return self

    def require_api_key(self) -> str:
        """Return the key for the Authorization header only; raises if absent. Never log the result."""
        if self.groq_api_key is None or not self.groq_api_key.get_secret_value().strip():
            raise RuntimeError("GROQ_API_KEY is not set (create a git-ignored .env from code/.env.example)")
        return self.groq_api_key.get_secret_value().strip()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

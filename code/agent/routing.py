"""Validated view of config/models.yaml (spec §2.2). Unknown keys or dangling slugs fail at load time."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LimitSeed(_Strict):
    rpm: int | None = Field(default=None, gt=0)
    rpd: int | None = Field(default=None, gt=0)
    tpm: int | None = Field(default=None, gt=0)
    tpd: int | None = Field(default=None, gt=0)
    audio_seconds_per_hour: int | None = Field(default=None, gt=0)
    audio_seconds_per_day: int | None = Field(default=None, gt=0)
    verified: bool = False


class ReasoningSpec(_Strict):
    param: Literal["reasoning_effort"]
    allowed: list[str] = Field(min_length=1)


class ModelSpec(_Strict):
    family: str
    endpoint: Literal["chat", "audio_transcriptions"]
    context_tokens: int | None = Field(default=None, gt=0)
    max_completion_tokens: int | None = Field(default=None, gt=0)
    capabilities: list[str] = Field(default_factory=list)
    reasoning: ReasoningSpec | None = None
    preview: bool = False
    max_image_mb: int | None = None
    limits: LimitSeed

    def supports(self, capability: str) -> bool:
        return capability in self.capabilities


class RoleSpec(_Strict):
    chain: list[str] = Field(min_length=1)
    on_exhausted: str
    temperature: float | None = Field(default=None, ge=0, le=2)
    response: Literal["text", "json_schema", "json_object", "verbose_json"]
    max_completion_tokens: int | None = Field(default=None, gt=0)
    reasoning_effort: dict[str, str] = Field(default_factory=dict)
    same_family_flag_models: list[str] = Field(default_factory=list)


class PriceRow(_Strict):
    input_per_m: float | None = None
    cached_input_per_m: float | None = None
    output_per_m: float | None = None
    per_audio_hour: float | None = None
    verified: bool = False
    note: str | None = None


class Pricing(_Strict):
    as_of: str
    source: str
    currency: Literal["USD"]
    models: dict[str, PriceRow]


class Routing(_Strict):
    schema_version: Literal[1]
    provider: Literal["groq"]
    account_tier: Literal["free", "developer"]
    models: dict[str, ModelSpec]
    roles: dict[str, RoleSpec]
    pricing: Pricing

    @model_validator(mode="after")
    def _references(self) -> "Routing":
        for role, spec in self.roles.items():
            for slug in [*spec.chain, *spec.reasoning_effort, *spec.same_family_flag_models]:
                if slug not in self.models:
                    raise ValueError(f"role {role!r} references unknown model {slug!r}")
            for slug, effort in spec.reasoning_effort.items():
                rs = self.models[slug].reasoning
                if rs is None or effort not in rs.allowed:
                    raise ValueError(f"role {role!r}: effort {effort!r} not allowed for {slug!r}")
        missing = set(self.models) - set(self.pricing.models)
        if missing:
            raise ValueError(f"pricing missing for {sorted(missing)}")
        return self

    def chain(self, role: str) -> list[str]:
        return list(self.roles[role].chain)


def load_routing(path: Path) -> Routing:
    with path.open(encoding="utf-8") as fh:
        return Routing.model_validate(yaml.safe_load(fh))

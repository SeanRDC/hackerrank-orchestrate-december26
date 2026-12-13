"""LLM input/output contracts (spec §3.3). The LLM never emits allocations, metrics or budgets.

`strict_json_schema(Model)` produces a self-contained JSON Schema suitable for Groq `response_format`
`json_schema` with `strict: true` (all properties required, `additionalProperties: false`, refs inlined).
"""
from __future__ import annotations

import copy
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from .base import AdId, NonEmptyStr, SourceId, StrictModel

# ------------------------------------------------------------------------------------------- outputs


class EvidenceDetail(StrictModel):
    source_id: SourceId
    detail: str = Field(min_length=1, max_length=240)


class NarrationOut(StrictModel):
    """Tier A: rationale + evidence detail sentences for the deterministic plan."""
    rationale: str = Field(min_length=1, max_length=300)
    evidence_details: list[EvidenceDetail]


class ABParseOut(StrictModel):
    """Tier B: structure the free-text arm narratives of one completed comparison."""
    comparison_id: str = Field(pattern=r"^ab-test_\d+$")
    varied: list[NonEmptyStr] = Field(min_length=1)
    held_fixed: list[NonEmptyStr] = Field(min_length=1)
    single_change_isolated: bool
    finding: str = Field(min_length=1, max_length=400)


class ProposedTestDesignOut(StrictModel):
    """Tier B/C: a proposed A/B design. Numbers in decision_rule are injected from facts by Python."""
    arms: list[NonEmptyStr] = Field(min_length=2, max_length=2)
    varied: list[NonEmptyStr] = Field(min_length=1)
    held_fixed: list[NonEmptyStr] = Field(min_length=1)
    decision_rule: str = Field(min_length=1, max_length=400)


class CreativeClaim(StrictModel):
    ad_variant_id: AdId | None
    element: NonEmptyStr
    proposed_change: NonEmptyStr
    reference: str | None               # must match a media fact timestamp / OCR line / copy line
    reason: NonEmptyStr
    source_id: SourceId | None


class CreativeOut(StrictModel):
    claims: list[CreativeClaim] = Field(max_length=3)
    rationale: str = Field(min_length=1, max_length=300)


class ComplianceItem(StrictModel):
    ad_variant_id: AdId
    complies: bool | None               # None = cannot be established from media facts (OPEN-7)
    required_cues: list[NonEmptyStr]
    supporting_fact_keys: list[NonEmptyStr]


class PlacementComplianceOut(StrictModel):
    items: list[ComplianceItem] = Field(min_length=1)


class ParamCandidate(StrictModel):
    name: NonEmptyStr
    value: NonEmptyStr
    unit: Literal["USD", "count", "date", "days", "percent", "seconds", "text"]
    span: NonEmptyStr                   # verbatim; re-anchored by the verifier


class ParamExtractionOut(StrictModel):
    params: list[ParamCandidate]


class JudgeVerdictOut(StrictModel):
    """Layer-2 rubric (spec §6.2): 0–2 per pillar."""
    evidence: int = Field(ge=0, le=2)
    reasoning: int = Field(ge=0, le=2)
    decision: int = Field(ge=0, le=2)
    evidence_note: str = Field(max_length=300)
    reasoning_note: str = Field(max_length=300)
    decision_note: str = Field(max_length=300)


class MediaFrameOut(StrictModel):
    """Vision indexing of one still or key frame."""
    on_screen_text: list[str]
    objects: list[str]
    people: list[str]
    cta_visible: str | None
    description: str = Field(max_length=500)


# ------------------------------------------------------------------------- Step 8 per-tier synthesis
Short = Field(min_length=1, max_length=240)      # generous: rules.py enforces the real caps (repairable)


class TierAOut(StrictModel):
    """Tier A: Python computed everything; the model narrates."""
    rationale: str = Field(min_length=1, max_length=900)


class AnalyzedOut(StrictModel):
    comparison_id: str = Field(max_length=40)          # unknown / malformed ids are verifier issues (repairable)
    varied: list[Annotated[str, Short]] = Field(max_length=8)
    held_fixed: list[Annotated[str, Short]] = Field(max_length=12)
    single_change_isolated: bool
    finding: str = Field(min_length=1, max_length=900)


class ProposedOut(StrictModel):
    arms: list[Annotated[str, Short]] = Field(max_length=4)         # exact counts are verifier issues (repairable)
    varied: list[Annotated[str, Short]] = Field(max_length=8)
    held_fixed: list[Annotated[str, Short]] = Field(max_length=12)
    decision_rule: str = Field(min_length=1, max_length=900)


class TierBOut(StrictModel):
    rationale: str = Field(min_length=1, max_length=900)
    analyzed: list[AnalyzedOut] = Field(max_length=4)
    proposed: ProposedOut | None


class CreativeItem(StrictModel):
    ad_variant_id: AdId | None
    element: str = Field(min_length=1, max_length=200)
    proposed_change: str = Field(min_length=1, max_length=500)
    reference: str | None = Field(max_length=400)
    reason: str = Field(min_length=1, max_length=500)
    source_id: SourceId | None


class ComplianceJudgement(StrictModel):
    scope_id: str = Field(pattern=r"^scope_\d+$")
    ad_variant_id: AdId
    complies: bool | None
    supporting_fact_keys: list[str] = Field(max_length=8)


class TierCOut(StrictModel):
    rationale: str = Field(min_length=1, max_length=900)
    compliance: list[ComplianceJudgement] = Field(max_length=16)
    creative: list[CreativeItem] = Field(max_length=6)
    proposed: ProposedOut | None


# -------------------------------------------------------------------------------------- schema export
def _inline_refs(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        if "$ref" in node:
            name = node["$ref"].rsplit("/", 1)[-1]
            return _inline_refs(copy.deepcopy(defs[name]), defs)
        return {k: _inline_refs(v, defs) for k, v in node.items() if k not in ("title", "default")}
    if isinstance(node, list):
        return [_inline_refs(v, defs) for v in node]
    return node


def _strictify(node: Any) -> Any:
    if isinstance(node, dict):
        out = {k: _strictify(v) for k, v in node.items()}
        if out.get("type") == "object" and "properties" in out:
            out["additionalProperties"] = False
            out["required"] = list(out["properties"])
        return out
    if isinstance(node, list):
        return [_strictify(v) for v in node]
    return node


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})
    return _strictify(_inline_refs(raw, defs))


# Constraint keywords enforced locally by Pydantic after parsing; sending them only costs prompt tokens (Step 9).
WIRE_DROP = frozenset({"maxLength", "minLength", "maxItems", "minItems", "pattern", "minimum", "maximum",
                       "exclusiveMinimum", "exclusiveMaximum"})


def _lean(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _lean(v) for k, v in node.items() if k not in WIRE_DROP}
    if isinstance(node, list):
        return [_lean(v) for v in node]
    return node


def wire_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The schema sent to the model: strict structure (types, required, additionalProperties=false, nullability)
    without length/count/pattern constraints, which Pydantic re-validates on the reply."""
    return _lean(strict_json_schema(model))


def response_format(model: type[BaseModel], *, strict: bool) -> dict[str, Any]:
    return {"type": "json_schema",
            "json_schema": {"name": model.__name__, "schema": wire_schema(model), "strict": strict}}

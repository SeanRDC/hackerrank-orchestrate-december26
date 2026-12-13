"""Atomic, resumable JSONL checkpoints (spec §4.4, §6.2 resume-safe judging).

One store type serves both the agent run (``runs/<run_id>/checkpoint.jsonl``) and the Layer-2 evaluator
(``runs/<run_id>/judge_checkpoint.jsonl``):

* ``append`` writes one compact JSON line, then ``flush`` + ``os.fsync`` (via ``agent.jsonl``).
* ``load`` tolerates a crash mid-write: a truncated final line is discarded **and physically truncated
  away**, so the next append never fuses onto the partial bytes. Corruption anywhere else fails closed.
* Records are keyed by ``case_id``; the latest valid line wins. A JSON-valid line that fails the record
  schema is skipped (counted) and its case simply re-runs.
* ``plan(expected)`` splits cases into ``skip`` (identical ``input_hash``), ``rerun`` (hash changed) and
  ``pending`` (never completed).
* ``ordered(case_order)`` rebuilds records in exact input-CSV order and fails closed on missing cases.

Rows are stored verbatim (no redaction rewriting: the CSV is rebuilt from them), but a record carrying a
credential (``gsk_…`` key, bearer token, registered secret) is refused before it reaches disk.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Literal, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .jsonl import append_jsonl, iter_jsonl
from .redaction import contains_registered_secret

HASH_SCHEMA = "ckpt-v1"
Kind = Literal["agent", "judge"]
FILENAMES: Mapping[str, str] = {"agent": "checkpoint.jsonl", "judge": "judge_checkpoint.jsonl"}
_CREDENTIAL = re.compile(r"gsk_[A-Za-z0-9]{10,}|(?i:\bbearer\s+[A-Za-z0-9._~+/=\-]{12,})")


class CheckpointError(RuntimeError):
    pass


class MissingCheckpoint(CheckpointError):
    def __init__(self, missing: Sequence[str]) -> None:
        self.missing = tuple(missing)
        super().__init__(f"{len(missing)} case(s) not checkpointed, e.g. {list(missing[:5])}")


# ------------------------------------------------------------------------------------------- hashing
def _canonical(obj: Any) -> bytes:
    def default(o: Any) -> Any:
        if isinstance(o, BaseModel):
            return o.model_dump(mode="json")
        if isinstance(o, (set, frozenset)):
            return sorted(o, key=str)
        return str(o)    # Decimal, date, Path: their exact string form
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=default,
                      allow_nan=False).encode("utf-8")


def sha256_json(obj: Any) -> str:
    return hashlib.sha256(_canonical(obj)).hexdigest()


def routing_signature(routing: Any) -> str:
    """SHA-256 of everything in the routing that can change an output: models (minus rate-limit seeds) and
    roles. Prices and limits are excluded: they change cost reporting and pacing, not answers."""
    data = routing.model_dump(mode="json") if isinstance(routing, BaseModel) else dict(routing)
    models = {slug: {k: v for k, v in spec.items() if k != "limits"} for slug, spec in data.get("models", {}).items()}
    return sha256_json({"provider": data.get("provider"), "schema_version": data.get("schema_version"),
                        "models": models, "roles": data.get("roles")})


def compute_input_hash(request_row: Mapping[str, Any] | BaseModel, *, manifest_digest: str,
                       prompt_versions: Mapping[str, str], routing_sig: str,
                       extra: Mapping[str, Any] | None = None) -> str:
    """Agent-run hash (spec §4.4): request row + dataset manifest + prompt versions + model routing.

    Pass the raw CSV row (all strings) or the validated ``MarketingRequest``; use the same form for a run
    and its resume. ``extra`` carries further code versions (engine, params, toolkit) when they matter.
    """
    row = request_row.model_dump(mode="json") if isinstance(request_row, BaseModel) else dict(request_row)
    return sha256_json({"schema": HASH_SCHEMA, "kind": "agent", "row": row, "manifest": manifest_digest,
                        "prompts": dict(prompt_versions), "routing": routing_sig, "extra": dict(extra or {})})


def compute_judge_hash(output_row: Mapping[str, Any], *, bundle_hash: str, judge_prompt_version: str,
                       judge_model: str) -> str:
    """Evaluator hash (spec §6.2): output row + bundle hash + judge prompt version + judge model."""
    return sha256_json({"schema": HASH_SCHEMA, "kind": "judge", "row": dict(output_row), "bundle": bundle_hash,
                        "prompt": judge_prompt_version, "model": judge_model})


# ------------------------------------------------------------------------------------------- records
class CheckpointRecord(BaseModel):
    """Envelope common to both kinds; the payload fields (row, verdict_flags, usage, trace_ref, …) are free."""
    model_config = ConfigDict(extra="allow", frozen=True)
    kind: Kind
    case_id: str = Field(pattern=r"^case_\d{1,6}$")
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    completed_at: str

    @property
    def payload(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


@dataclass
class LoadReport:
    lines: int = 0
    valid: int = 0
    invalid: int = 0
    duplicates: int = 0
    truncated_tail_bytes: int = 0
    wrong_kind: int = 0


@dataclass(frozen=True)
class ResumePlan:
    skip: tuple[str, ...]
    rerun: tuple[str, ...]
    pending: tuple[str, ...]
    stale: tuple[str, ...] = ()      # checkpointed case_ids not in the expected set (ignored)

    @property
    def todo(self) -> tuple[str, ...]:
        return self.rerun + self.pending


@dataclass
class CheckpointStore:
    path: Path
    kind: Kind = "agent"
    _records: dict[str, CheckpointRecord] = field(default_factory=dict)
    report: LoadReport = field(default_factory=LoadReport)
    _loaded: bool = False

    @classmethod
    def for_run(cls, runs_dir: Path, run_id: str, kind: Kind = "agent") -> "CheckpointStore":
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", run_id):
            raise ValueError(f"invalid run_id {run_id!r}")
        return cls(Path(runs_dir) / run_id / FILENAMES[kind], kind)

    # -- crash recovery ------------------------------------------------------------------------------------
    def _repair_tail(self) -> int:
        """Truncate a partial final line (no trailing LF). Returns the number of bytes removed."""
        if not self.path.exists():
            return 0
        size = self.path.stat().st_size
        if size == 0:
            return 0
        with self.path.open("rb+") as fh:
            fh.seek(-1, os.SEEK_END)
            if fh.read(1) == b"\n":
                return 0
            # scan backwards for the last newline
            pos, block = size, 1 << 16
            keep = 0
            while pos > 0:
                start = max(0, pos - block)
                fh.seek(start)
                chunk = fh.read(pos - start)
                i = chunk.rfind(b"\n")
                if i >= 0:
                    keep = start + i + 1
                    break
                pos = start
            fh.truncate(keep)
            fh.flush()
            os.fsync(fh.fileno())
            return size - keep

    def load(self) -> LoadReport:
        """(Re)load from disk. Safe to call on a missing file."""
        rep = LoadReport()
        rep.truncated_tail_bytes = self._repair_tail()
        records: dict[str, CheckpointRecord] = {}
        for raw in iter_jsonl(self.path):
            rep.lines += 1
            try:
                rec = CheckpointRecord.model_validate(raw)
            except ValidationError:
                rep.invalid += 1
                continue
            if rec.kind != self.kind:
                rep.wrong_kind += 1
                continue
            if rec.case_id in records:
                rep.duplicates += 1
            records[rec.case_id] = rec           # latest valid entry wins
            rep.valid += 1
        self._records, self.report, self._loaded = records, rep, True
        return rep

    def _ensure(self) -> None:
        if not self._loaded:
            self.load()

    # -- writes ----------------------------------------------------------------------------------------------
    def append(self, case_id: str, input_hash: str, payload: Mapping[str, Any] | None = None, *,
               completed_at: str | None = None) -> CheckpointRecord:
        self._ensure()
        body = {"kind": self.kind, "case_id": case_id, "input_hash": input_hash,
                "completed_at": completed_at or datetime.now(timezone.utc).isoformat(timespec="milliseconds")}
        clash = set(body) & set(payload or {})
        if clash:
            raise CheckpointError(f"payload may not override envelope fields {sorted(clash)}")
        body.update(payload or {})
        rec = CheckpointRecord.model_validate(body)
        text = _canonical(body).decode("utf-8")
        if _CREDENTIAL.search(text) or contains_registered_secret(text):
            raise CheckpointError(f"{case_id}: refusing to checkpoint a record containing a credential")
        append_jsonl(self.path, json.loads(text), scrub=False)
        self._records[case_id] = rec
        return rec

    # -- reads -----------------------------------------------------------------------------------------------
    def get(self, case_id: str) -> CheckpointRecord | None:
        self._ensure()
        return self._records.get(case_id)

    def __contains__(self, case_id: object) -> bool:
        self._ensure()
        return case_id in self._records

    def __len__(self) -> int:
        self._ensure()
        return len(self._records)

    def is_done(self, case_id: str, input_hash: str) -> bool:
        rec = self.get(case_id)
        return rec is not None and rec.input_hash == input_hash

    def plan(self, expected: Mapping[str, str] | Iterable[tuple[str, str]]) -> ResumePlan:
        """Classify every expected (case_id → input_hash), preserving the given order."""
        self._ensure()
        items = list(expected.items()) if isinstance(expected, Mapping) else list(expected)
        skip, rerun, pending = [], [], []
        for cid, h in items:
            rec = self._records.get(cid)
            (pending if rec is None else skip if rec.input_hash == h else rerun).append(cid)
        wanted = {c for c, _ in items}
        stale = tuple(c for c in self._records if c not in wanted)
        return ResumePlan(tuple(skip), tuple(rerun), tuple(pending), stale)

    def ordered(self, case_order: Sequence[str], *, expected_hashes: Mapping[str, str] | None = None,
                require_complete: bool = True) -> list[CheckpointRecord]:
        """Records in exact ``case_order`` (the scored CSV order). With ``expected_hashes``, a record whose
        hash differs counts as missing. Raises ``MissingCheckpoint`` when ``require_complete``."""
        self._ensure()
        if len(set(case_order)) != len(case_order):
            raise CheckpointError("case_order contains duplicate case_ids")
        out, missing = [], []
        for cid in case_order:
            rec = self._records.get(cid)
            if rec is None or (expected_hashes is not None and rec.input_hash != expected_hashes.get(cid)):
                missing.append(cid)
                continue
            out.append(rec)
        if missing and require_complete:
            raise MissingCheckpoint(missing)
        return out


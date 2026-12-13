"""Atomic CSV writer (spec §1.7 invariants 1–3, §4.4): ``output.csv`` is rebuilt only from the checkpoint.

* exact 8-column header, rows in the exact input-CSV order, one per expected ``case_id``;
* JSON cells compact (``separators=(",", ":")``, ``ensure_ascii=False``) — produced by ``OutputRow``;
* UTF-8, LF line endings, RFC-4180 quoting; written to ``<name>.tmp`` then ``os.replace``d;
* fails closed: every expected case must be checkpointed with the current ``input_hash``, re-validate as an
  ``OutputRow``, reconcile with its budget, and carry ``hard_ok = true`` from the verifier.
"""
from __future__ import annotations

import csv
import io
import os
from decimal import Decimal
from pathlib import Path
from typing import Mapping, Sequence

from agent.checkpoint import CheckpointRecord, CheckpointStore
from schemas.output import OUTPUT_COLUMNS, OutputRow


class OutputIncomplete(RuntimeError):
    pass


def validate_record(rec: CheckpointRecord) -> OutputRow:
    p = rec.payload
    row = p.get("row")
    if not isinstance(row, dict):
        raise OutputIncomplete(f"{rec.case_id}: checkpoint has no row")
    if p.get("hard_ok") is not True:
        raise OutputIncomplete(f"{rec.case_id}: row did not pass the hard invariants")
    out = OutputRow.from_csv_record({c: row[c] for c in OUTPUT_COLUMNS} if set(row) == set(OUTPUT_COLUMNS) else row)
    if out.case_id != rec.case_id:
        raise OutputIncomplete(f"{rec.case_id}: row case_id {out.case_id} differs")
    budget = p.get("budget_usd")
    if budget is None or not out.reconciles(Decimal(str(budget))):
        raise OutputIncomplete(f"{rec.case_id}: allocations + unallocated != budget {budget}")
    return out


def render_csv(rows: Sequence[OutputRow]) -> str:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    w.writerow(OUTPUT_COLUMNS)
    for r in rows:
        rec = r.to_csv_record()
        w.writerow([rec[c] for c in OUTPUT_COLUMNS])
    return buf.getvalue()


def write_output_csv(store: CheckpointStore, case_order: Sequence[str], path: Path, *,
                     expected_hashes: Mapping[str, str] | None = None) -> Path:
    if len(set(case_order)) != len(case_order) or not case_order:
        raise OutputIncomplete("case order must be a non-empty list of distinct case_ids")
    try:
        records = store.ordered(case_order, expected_hashes=expected_hashes, require_complete=True)
    except Exception as exc:  # MissingCheckpoint and friends: fail closed, no partial CSV
        raise OutputIncomplete(str(exc)) from None
    rows = [validate_record(r) for r in records]
    text = render_csv(rows)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return path


def read_output_csv(path: Path) -> list[OutputRow]:
    raw = Path(path).read_bytes()
    if b"\r" in raw:
        raise ValueError("output.csv must use LF line endings")
    with Path(path).open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if tuple(reader.fieldnames or ()) != OUTPUT_COLUMNS:
            raise ValueError(f"header {reader.fieldnames} != {OUTPUT_COLUMNS}")
        return [OutputRow.from_csv_record(dict(r)) for r in reader]

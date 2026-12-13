"""Atomic, crash-tolerant JSONL append/read (spec §4.4). Shared by usage.jsonl and the checkpoints."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Iterator

from .redaction import redact

_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
    key = str(path.resolve())
    with _guard:
        return _locks.setdefault(key, threading.Lock())


def append_jsonl(path: Path, record: dict[str, Any], *, scrub: bool = True) -> None:
    """Append one JSON line, then flush + fsync, so a crash loses at most the line being written."""
    line = json.dumps(redact(record) if scrub else record, ensure_ascii=False, separators=(",", ":"),
                      sort_keys=True, allow_nan=False, default=str)
    if "\n" in line:  # pragma: no cover - json.dumps never emits raw newlines
        raise ValueError("record serialized across lines")
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock_for(path):
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")
            fh.flush()
            os.fsync(fh.fileno())


def iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    """Yield records; a truncated *final* line (crash mid-write) is skipped, corruption elsewhere raises."""
    if not path.exists():
        return
    lines = path.read_text(encoding="utf-8").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for i, line in enumerate(lines):
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            if i == len(lines) - 1:
                return
            raise ValueError(f"{path.name}: corrupt JSONL at line {i + 1}") from None


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return list(iter_jsonl(path))

"""Pure, deterministic cutoff visibility and snapshot selection (docs/architecture_spec.md §1.1–§1.2).

Every function takes already-typed rows and an ``as_of`` date and returns new collections; nothing here
touches I/O. The repository applies the same predicates in SQL (defense in depth) and then runs these
functions, so a SQL mistake cannot leak a post-cutoff row.

Tie-breaks on IDs compare the numeric suffix (``ad-limit_9`` < ``ad-limit_10``), never the string.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from typing import Iterable, TypeVar

from schemas.inputs import ABTestRow, AdLimit, Delivery, OutcomeReport, SecondaryReport, VideoSegment

OPERATIONAL_EXPORT_PREFIX = "Operational dashboard export"
_ID_NUM = re.compile(r"_(\d+)$")
T = TypeVar("T")


class CutoffViolation(AssertionError):
    """A record dated after ``as_of`` reached a place where only visible records are allowed."""


def id_key(identifier: str) -> tuple[str, int]:
    m = _ID_NUM.search(identifier)
    return (identifier[: m.start()], int(m.group(1))) if m else (identifier, -1)


# ------------------------------------------------------------------------------------- outcome_reports
def is_operational_export(definition: str | None) -> bool:
    """SQL: NOT (measurement_definition IS NULL OR measurement_definition NOT LIKE 'Operational dashboard export%').

    SQLite LIKE is case-insensitive for ASCII, so the Python mirror is too. NULL is never an export.
    """
    return definition is not None and definition[: len(OPERATIONAL_EXPORT_PREFIX)].lower() == OPERATIONAL_EXPORT_PREFIX.lower()


def visible_outcomes(rows: Iterable[OutcomeReport], as_of: date) -> list[OutcomeReport]:
    return [r for r in rows if r.reported_on <= as_of and not is_operational_export(r.measurement_definition)]


def excluded_operational_exports(rows: Iterable[OutcomeReport], as_of: date) -> list[OutcomeReport]:
    """Visible-by-date rows dropped only for being operational exports (kept for audit traces)."""
    return [r for r in rows if r.reported_on <= as_of and is_operational_export(r.measurement_definition)]


def latest_outcomes(rows: Iterable[OutcomeReport], as_of: date) -> dict[tuple[str, str], OutcomeReport]:
    """Latest visible snapshot per (delivery_id, event): max reported_on, tie-break report_id."""
    best: dict[tuple[str, str], OutcomeReport] = {}
    for r in visible_outcomes(rows, as_of):
        k = (r.delivery_id, r.event)
        cur = best.get(k)
        if cur is None or (r.reported_on, id_key(r.report_id)) > (cur.reported_on, id_key(cur.report_id)):
            best[k] = r
    return best


# ----------------------------------------------------------------------------------- secondary_reports
def visible_secondaries(rows: Iterable[SecondaryReport], as_of: date) -> list[SecondaryReport]:
    return [r for r in rows if r.reported_on <= as_of]


def latest_secondaries(rows: Iterable[SecondaryReport], as_of: date) -> dict[tuple[str, str], SecondaryReport]:
    best: dict[tuple[str, str], SecondaryReport] = {}
    for r in visible_secondaries(rows, as_of):
        k = (r.delivery_id, r.metric)
        cur = best.get(k)
        if cur is None or (r.reported_on, id_key(r.report_id)) > (cur.reported_on, id_key(cur.report_id)):
            best[k] = r
    return best


# ----------------------------------------------------------------------------------------- ad_limits
def limit_visible(row: AdLimit, as_of: date) -> bool:
    """Rule A: reported on or before as_of AND already in force on as_of."""
    return row.reported_on <= as_of and row.effective_on <= as_of


def visible_limits(rows: Iterable[AdLimit], as_of: date) -> list[AdLimit]:
    return sorted((r for r in rows if limit_visible(r, as_of)), key=lambda r: id_key(r.limit_id))


def limit_order_key(row: AdLimit) -> tuple:
    return (row.effective_on, row.reported_on, id_key(row.limit_id))


def effective_limits(rows: Iterable[AdLimit], as_of: date) -> dict[tuple[str, str], AdLimit]:
    """The limit in force per (scope_id, ad_id): latest effective_on, then reported_on, then limit_id.

    Not the strictest row: a later signed clearance legitimately supersedes an earlier, tighter
    provisional limit (8 such pairs in the scored data).
    """
    best: dict[tuple[str, str], AdLimit] = {}
    for r in visible_limits(rows, as_of):
        k = (r.scope_id, r.ad_id)
        if k not in best or limit_order_key(r) > limit_order_key(best[k]):
            best[k] = r
    return best


def limit_history(rows: Iterable[AdLimit], as_of: date) -> dict[tuple[str, str], tuple[AdLimit, ...]]:
    """All visible rows per pair in chronological order (for reason parsing and audit)."""
    hist: dict[tuple[str, str], list[AdLimit]] = defaultdict(list)
    for r in visible_limits(rows, as_of):
        hist[(r.scope_id, r.ad_id)].append(r)
    return {k: tuple(sorted(v, key=limit_order_key)) for k, v in hist.items()}


# ------------------------------------------------------------------------------ ab_tests / video segments
def visible_ab_rows(rows: Iterable[ABTestRow], as_of: date) -> list[ABTestRow]:
    return sorted((r for r in rows if r.reported_on <= as_of),
                  key=lambda r: (id_key(r.comparison_id), id_key(r.arm_id), id_key(r.delivery_id)))


def latest_segments(rows: Iterable[VideoSegment], as_of: date) -> dict[str, tuple[VideoSegment, ...]]:
    """Per delivery, the segments of its latest visible reported_on, ordered by start time."""
    by_del: dict[str, list[VideoSegment]] = defaultdict(list)
    for r in rows:
        if r.reported_on <= as_of:
            by_del[r.delivery_id].append(r)
    out: dict[str, tuple[VideoSegment, ...]] = {}
    for d, segs in by_del.items():
        latest = max(s.reported_on for s in segs)
        out[d] = tuple(sorted((s for s in segs if s.reported_on == latest), key=lambda s: s.segment_start_ms))
    return out


# ------------------------------------------------------------------------------------- delivery_report
def assert_deliveries_visible(rows: Iterable[Delivery], as_of: date) -> None:
    late = [r.delivery_id for r in rows if r.delivery_date > as_of]
    if late:
        raise CutoffViolation(f"deliveries dated after as_of {as_of}: {late[:5]}")


def assert_all_visible(dates: Iterable[tuple[str, date]], as_of: date) -> None:
    """Generic guard used by the repository on every collection it returns."""
    late = [ident for ident, d in dates if d > as_of]
    if late:
        raise CutoffViolation(f"records dated after as_of {as_of}: {late[:5]}")

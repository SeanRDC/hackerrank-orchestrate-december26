"""Read-only, cutoff-enforced SQLite repository (docs/architecture_spec.md §1.1, §5.1).

* Every database opens as ``file:<abs>?mode=ro&immutable=1`` with ``PRAGMA query_only = ON``.
* Table and column identifiers come only from the frozen ``SCHEMA`` allowlist, which is checked against each
  database's live ``PRAGMA table_info`` at open (schema drift fails closed). Values are always ``?`` params.
* There is no write method. Every query is a single ``SELECT`` built here.
* The cutoff is applied twice: in SQL (``reported_on <= ?`` etc.) and again by ``data.visibility``; the
  assembled ``CaseSnapshot`` is finally checked by ``assert_snapshot_visible``.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import MappingProxyType, TracebackType
from typing import Any, Iterable, Mapping, Sequence

from pydantic import ConfigDict, Field

from schemas.base import StrictModel
from schemas.inputs import (ABTestRow, Ad, AdLimit, CampaignBrief, CaseScope, Delivery, MarketingRequest,
                            OutcomeReport, SecondaryReport, VideoSegment)

from . import visibility as vis


@dataclass(frozen=True)
class _Table:
    db: str
    columns: tuple[str, ...]
    model: type


SCHEMA: Mapping[str, _Table] = MappingProxyType({
    "ads": _Table("ads", ("ad_id", "campaign_id", "ad_copy", "cta", "media_path", "ad_source", "brand"), Ad),
    "case_scopes": _Table("case_scopes", ("scope_id", "case_id", "country", "region", "audience", "platform",
                                          "channel", "device", "os", "language", "age_band", "eligible",
                                          "max_spend_usd"), CaseScope),
    "delivery_report": _Table("delivery_report", ("delivery_id", "scope_id", "delivery_date", "impressions",
                                                  "clicks", "interactions", "video_starts", "spend_usd", "ad_id"),
                              Delivery),
    "outcome_reports": _Table("outcome_reports", ("report_id", "delivery_id", "event", "stage", "count",
                                                  "reported_on", "settles_on", "measurement_definition"),
                              OutcomeReport),
    "secondary_reports": _Table("secondary_reports", ("report_id", "delivery_id", "metric", "numerator",
                                                      "denominator", "window_days", "reported_on", "settles_on"),
                                SecondaryReport),
    "ad_limits": _Table("ad_limits", ("limit_id", "scope_id", "ad_id", "max_spend_usd", "remaining_capacity",
                                      "effective_on", "reported_on", "reason"), AdLimit),
    "ab_tests": _Table("ab_tests", ("comparison_id", "arm_id", "delivery_id", "assignment_method",
                                    "changed_element", "held_fixed", "reported_on"), ABTestRow),
    "video_segment_metrics": _Table("video_segment_metrics", ("segment_report_id", "delivery_id",
                                                              "segment_start_ms", "segment_end_ms",
                                                              "playbacks_at_start", "playbacks_at_end",
                                                              "cta_clicks", "reported_on"), VideoSegment),
})
_OPS = frozenset({"=", "<=", "IN", "IS NULL", "IS NOT NULL", "LIKE", "NOT LIKE"})
_MAX_IN = 900   # below SQLite's default variable limit


class SchemaDrift(RuntimeError):
    pass


class PeerEvidence(StrictModel):
    """Peer (benchmark) records for the request's campaign, cutoff-filtered. Never fundable."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    ads: tuple[Ad, ...] = ()
    scopes: tuple[CaseScope, ...] = ()
    deliveries: tuple[Delivery, ...] = ()
    outcomes: tuple[OutcomeReport, ...] = ()          # latest visible per (delivery, event)
    secondaries: tuple[SecondaryReport, ...] = ()     # latest visible per (delivery, metric)


class CaseSnapshot(StrictModel):
    """Everything visible to one request at its ``as_of`` — the raw input to the deterministic engine."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    request: MarketingRequest
    brief: CampaignBrief | None = None
    eligible_scopes: tuple[CaseScope, ...]
    ineligible_scopes: tuple[CaseScope, ...]
    deliveries: tuple[Delivery, ...]
    campaign_ads: tuple[Ad, ...]
    qualifying_outcomes: Mapping[str, OutcomeReport]               # delivery_id -> latest success_event row
    funnel_outcomes: Mapping[str, tuple[OutcomeReport, ...]]       # delivery_id -> latest row per other event
    excluded_operational_exports: tuple[OutcomeReport, ...]        # audit: dropped by the §1.1 predicate
    secondary: Mapping[str, SecondaryReport]                       # delivery_id -> latest requested-metric row
    other_secondaries: Mapping[str, tuple[SecondaryReport, ...]]   # delivery_id -> other metrics (citation traps)
    effective_limits: Mapping[tuple[str, str], AdLimit]            # (scope_id, ad_id) -> Rule A row in force
    limit_history: Mapping[tuple[str, str], tuple[AdLimit, ...]]   # all visible rows, chronological
    ab_rows: tuple[ABTestRow, ...]                                 # every visible row of touched comparisons
    segments: Mapping[str, tuple[VideoSegment, ...]]               # delivery_id -> latest segment set
    peers: PeerEvidence = Field(default_factory=PeerEvidence)

    @property
    def as_of(self) -> date:
        return self.request.as_of

    @property
    def scope_ids(self) -> tuple[str, ...]:
        return tuple(s.scope_id for s in (*self.eligible_scopes, *self.ineligible_scopes))


def assert_snapshot_visible(snap: CaseSnapshot) -> None:
    """Final guard: nothing in the snapshot is dated after as_of (and every limit is in force)."""
    a = snap.as_of
    vis.assert_deliveries_visible((*snap.deliveries, *snap.peers.deliveries), a)
    vis.assert_all_visible(((o.report_id, o.reported_on) for o in snap.qualifying_outcomes.values()), a)
    vis.assert_all_visible(((o.report_id, o.reported_on) for rows in snap.funnel_outcomes.values() for o in rows), a)
    vis.assert_all_visible(((o.report_id, o.reported_on) for o in snap.excluded_operational_exports), a)
    vis.assert_all_visible(((s.report_id, s.reported_on) for s in snap.secondary.values()), a)
    vis.assert_all_visible(((s.report_id, s.reported_on) for rows in snap.other_secondaries.values() for s in rows), a)
    limits = [*snap.effective_limits.values(), *(x for rows in snap.limit_history.values() for x in rows)]
    vis.assert_all_visible(((x.limit_id, x.reported_on) for x in limits), a)
    vis.assert_all_visible(((x.limit_id, x.effective_on) for x in limits), a)
    vis.assert_all_visible(((r.comparison_id, r.reported_on) for r in snap.ab_rows), a)
    vis.assert_all_visible(((s.segment_report_id, s.reported_on) for rows in snap.segments.values() for s in rows), a)
    vis.assert_all_visible(((o.report_id, o.reported_on) for o in snap.peers.outcomes), a)
    vis.assert_all_visible(((s.report_id, s.reported_on) for s in snap.peers.secondaries), a)
    for o in snap.qualifying_outcomes.values():
        if vis.is_operational_export(o.measurement_definition):
            raise vis.CutoffViolation(f"operational export {o.report_id} used as a qualifying outcome")


class Repository:
    """Context-managed set of 8 read-only connections. Use: ``with Repository(dataset_dir) as repo: ...``."""

    def __init__(self, dataset_dir: Path) -> None:
        self.dataset_dir = dataset_dir.resolve(strict=True)
        self._conns: dict[str, sqlite3.Connection] = {}
        try:
            for table, spec in SCHEMA.items():
                path = (self.dataset_dir / f"{spec.db}.sqlite").resolve(strict=True)
                if not path.is_relative_to(self.dataset_dir):
                    raise SchemaDrift(f"{spec.db}.sqlite escapes the dataset directory")
                con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro&immutable=1", uri=True)
                con.row_factory = sqlite3.Row
                con.execute("PRAGMA query_only = ON")
                cols = tuple(r["name"] for r in con.execute(f"PRAGMA table_info({table})"))  # allowlisted name
                if cols != spec.columns:
                    con.close()
                    raise SchemaDrift(f"{table}: live columns {cols} != allowlist {spec.columns}")
                self._conns[table] = con
        except BaseException:
            self.close()
            raise

    # -- lifecycle --------------------------------------------------------------------------------------
    def __enter__(self) -> "Repository":
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 tb: TracebackType | None) -> None:
        self.close()

    def close(self) -> None:
        for con in self._conns.values():
            con.close()
        self._conns.clear()

    @property
    def closed(self) -> bool:
        return not self._conns

    # -- the only query primitive -----------------------------------------------------------------------
    def _select(self, table: str, where: Sequence[tuple[str, str, Any]] = ()) -> list[Any]:
        """SELECT allowlisted columns with AND-ed predicates; values are bound as ``?`` parameters."""
        if table not in SCHEMA:
            raise ValueError(f"table {table!r} not allowlisted")
        if self.closed:
            raise RuntimeError("repository is closed")
        spec = SCHEMA[table]
        for col, op, _ in where:
            if col not in spec.columns or op not in _OPS:
                raise ValueError(f"illegal predicate {col!r} {op!r} on {table}")
        in_preds = [v for _, op, v in where if op == "IN"]
        if len(in_preds) > 1:
            raise ValueError("one IN predicate per query")
        in_values = list(dict.fromkeys(in_preds[0])) if in_preds else None
        if in_values is not None and not in_values:
            return []
        chunks = ([in_values[i:i + _MAX_IN] for i in range(0, len(in_values), _MAX_IN)]
                  if in_values is not None else [None])
        out: list[Any] = []
        for chunk in chunks:
            frags: list[str] = []
            params: list[Any] = []
            for col, op, value in where:
                if op == "IN":
                    frags.append(f"{col} IN ({', '.join('?' * len(chunk))})")
                    params.extend(chunk)
                elif op in ("IS NULL", "IS NOT NULL"):
                    frags.append(f"{col} {op}")
                else:
                    frags.append(f"{col} {op} ?")
                    params.append(value)
            sql = f"SELECT {', '.join(spec.columns)} FROM {table}" + (f" WHERE {' AND '.join(frags)}" if frags else "")
            out.extend(spec.model.model_validate(dict(r)) for r in self._conns[table].execute(sql, params))
        return out

    # -- typed queries ------------------------------------------------------------------------------------
    def campaign_ads(self, campaign_id: str, source: str = "campaign") -> list[Ad]:
        return sorted(self._select("ads", [("campaign_id", "=", campaign_id), ("ad_source", "=", source)]),
                      key=lambda a: vis.id_key(a.ad_id))

    def all_ads(self) -> list[Ad]:
        """Every ad (campaign and peer); used by the one-time media indexer to map files to ads."""
        return sorted(self._select("ads"), key=lambda a: vis.id_key(a.ad_id))

    def client_scopes(self, case_id: str) -> list[CaseScope]:
        return sorted(self._select("case_scopes", [("case_id", "=", case_id)]), key=lambda s: vis.id_key(s.scope_id))

    def scopes_by_id(self, scope_ids: Iterable[str]) -> list[CaseScope]:
        return sorted(self._select("case_scopes", [("scope_id", "IN", list(scope_ids))]),
                      key=lambda s: vis.id_key(s.scope_id))

    def deliveries(self, *, scope_ids: Iterable[str] = (), ad_ids: Iterable[str] = (), as_of: date) -> list[Delivery]:
        col, ids = ("scope_id", list(scope_ids)) if scope_ids else ("ad_id", list(ad_ids))
        rows = self._select("delivery_report", [(col, "IN", ids), ("delivery_date", "<=", as_of.isoformat())])
        return sorted(rows, key=lambda d: vis.id_key(d.delivery_id))

    def outcome_rows(self, delivery_ids: Iterable[str], as_of: date) -> list[OutcomeReport]:
        """All rows visible under the §1.1 predicate (NULL-safe operational-export exclusion)."""
        ids = list(delivery_ids)
        null_def = self._select("outcome_reports", [("delivery_id", "IN", ids), ("reported_on", "<=", as_of.isoformat()),
                                                    ("measurement_definition", "IS NULL", None)])
        not_export = self._select("outcome_reports", [("delivery_id", "IN", ids), ("reported_on", "<=", as_of.isoformat()),
                                                      ("measurement_definition", "NOT LIKE",
                                                       vis.OPERATIONAL_EXPORT_PREFIX + "%")])
        return vis.visible_outcomes([*null_def, *not_export], as_of)

    def operational_exports(self, delivery_ids: Iterable[str], as_of: date) -> list[OutcomeReport]:
        rows = self._select("outcome_reports", [("delivery_id", "IN", list(delivery_ids)),
                                                ("reported_on", "<=", as_of.isoformat()),
                                                ("measurement_definition", "LIKE", vis.OPERATIONAL_EXPORT_PREFIX + "%")])
        return vis.excluded_operational_exports(rows, as_of)

    def secondary_rows(self, delivery_ids: Iterable[str], as_of: date) -> list[SecondaryReport]:
        rows = self._select("secondary_reports", [("delivery_id", "IN", list(delivery_ids)),
                                                  ("reported_on", "<=", as_of.isoformat())])
        return vis.visible_secondaries(rows, as_of)

    def limit_rows(self, scope_ids: Iterable[str], as_of: date) -> list[AdLimit]:
        rows = self._select("ad_limits", [("scope_id", "IN", list(scope_ids)), ("reported_on", "<=", as_of.isoformat()),
                                          ("effective_on", "<=", as_of.isoformat())])
        return vis.visible_limits(rows, as_of)

    def ab_rows(self, delivery_ids: Iterable[str], as_of: date) -> list[ABTestRow]:
        touched = self._select("ab_tests", [("delivery_id", "IN", list(delivery_ids)),
                                            ("reported_on", "<=", as_of.isoformat())])
        comparisons = {r.comparison_id for r in touched}
        if not comparisons:
            return []
        full = self._select("ab_tests", [("comparison_id", "IN", sorted(comparisons)),
                                         ("reported_on", "<=", as_of.isoformat())])
        return vis.visible_ab_rows(full, as_of)

    def segment_rows(self, delivery_ids: Iterable[str], as_of: date) -> list[VideoSegment]:
        return self._select("video_segment_metrics", [("delivery_id", "IN", list(delivery_ids)),
                                                      ("reported_on", "<=", as_of.isoformat())])

    # -- the case snapshot ----------------------------------------------------------------------------------
    def case_snapshot(self, request: MarketingRequest, brief: CampaignBrief | None = None) -> CaseSnapshot:
        a = request.as_of
        if brief is not None and brief.campaign_id != request.campaign_id:
            raise ValueError(f"brief {brief.campaign_id} does not match request campaign {request.campaign_id}")
        scopes = self.client_scopes(request.case_id)
        scope_ids = [s.scope_id for s in scopes]
        deliveries = self.deliveries(scope_ids=scope_ids, as_of=a) if scope_ids else []
        vis.assert_deliveries_visible(deliveries, a)
        dids = [d.delivery_id for d in deliveries]

        latest_o = vis.latest_outcomes(self.outcome_rows(dids, a), a)
        qualifying = {d: r for (d, ev), r in latest_o.items() if ev == request.success_event}
        funnel: dict[str, list[OutcomeReport]] = defaultdict(list)
        for (d, ev), r in sorted(latest_o.items(), key=lambda kv: (vis.id_key(kv[0][0]), kv[0][1])):
            if ev != request.success_event:
                funnel[d].append(r)
        latest_s = vis.latest_secondaries(self.secondary_rows(dids, a), a)
        secondary = {d: r for (d, m), r in latest_s.items() if m == request.secondary_metric}
        others: dict[str, list[SecondaryReport]] = defaultdict(list)
        for (d, m), r in sorted(latest_s.items(), key=lambda kv: (vis.id_key(kv[0][0]), kv[0][1])):
            if m != request.secondary_metric:
                others[d].append(r)
        limit_rows = self.limit_rows(scope_ids, a) if scope_ids else []
        ads = self.campaign_ads(request.campaign_id)

        snap = CaseSnapshot(
            request=request, brief=brief,
            eligible_scopes=tuple(s for s in scopes if s.eligible), ineligible_scopes=tuple(s for s in scopes if not s.eligible),
            deliveries=tuple(deliveries), campaign_ads=tuple(ads),
            qualifying_outcomes=MappingProxyType(qualifying),
            funnel_outcomes=MappingProxyType({k: tuple(v) for k, v in funnel.items()}),
            excluded_operational_exports=tuple(self.operational_exports(dids, a)) if dids else (),
            secondary=MappingProxyType(secondary),
            other_secondaries=MappingProxyType({k: tuple(v) for k, v in others.items()}),
            effective_limits=MappingProxyType(vis.effective_limits(limit_rows, a)),
            limit_history=MappingProxyType(vis.limit_history(limit_rows, a)),
            ab_rows=tuple(self.ab_rows(dids, a)) if dids else (),
            segments=MappingProxyType(vis.latest_segments(self.segment_rows(dids, a), a)) if dids else MappingProxyType({}),
            peers=self.peer_evidence(request.campaign_id, a, success_event=None))
        assert_snapshot_visible(snap)
        return snap

    def peer_evidence(self, campaign_id: str, as_of: date, success_event: str | None = None) -> PeerEvidence:
        ads = self.campaign_ads(campaign_id, source="peer")
        if not ads:
            return PeerEvidence()
        deliveries = self.deliveries(ad_ids=[x.ad_id for x in ads], as_of=as_of)
        dids = [d.delivery_id for d in deliveries]
        scopes = self.scopes_by_id({d.scope_id for d in deliveries}) if deliveries else []
        if any(not s.is_peer for s in scopes):
            raise SchemaDrift(f"peer ad delivered on a client scope in {campaign_id}")
        outcomes = sorted(vis.latest_outcomes(self.outcome_rows(dids, as_of), as_of).values(),
                          key=lambda r: vis.id_key(r.report_id)) if dids else []
        secs = sorted(vis.latest_secondaries(self.secondary_rows(dids, as_of), as_of).values(),
                      key=lambda r: vis.id_key(r.report_id)) if dids else []
        return PeerEvidence(ads=tuple(ads), scopes=tuple(scopes), deliveries=tuple(deliveries),
                            outcomes=tuple(outcomes), secondaries=tuple(secs))

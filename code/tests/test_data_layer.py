"""code/data: visibility rules, loaders, repository and security. Leakage checks use an independent
raw-SQLite oracle in this file (not the repository under test)."""
from __future__ import annotations

import os
import shutil
import sqlite3
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from data import visibility as vis
from data.loaders import (DataLoadError, DatasetIntegrityError, MediaPathError, build_manifest, load_briefs,
                          load_requests, resolve_media_paths, split_media_path, verify_dataset_integrity)
from data.repository import CaseSnapshot, Repository, SchemaDrift
from schemas.inputs import AdLimit, Delivery, OutcomeReport, VideoSegment
from tests.conftest import DATASET

D = date.fromisoformat


# ----------------------------------------------------------------------------------------- fixtures
def raw(table: str) -> list[dict]:
    con = sqlite3.connect(f"file:{(DATASET / (table + '.sqlite')).as_posix()}?mode=ro&immutable=1", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(f"SELECT * FROM {table}")]
    finally:
        con.close()


@pytest.fixture(scope="module")
def requests_all():
    return (load_requests(DATASET / "marketing_requests.csv")
            + load_requests(DATASET / "sample_marketing_requests.csv"))


@pytest.fixture(scope="module")
def briefs():
    return load_briefs(DATASET / "campaign_briefs")


@pytest.fixture(scope="module")
def snapshots(requests_all, briefs) -> dict[str, CaseSnapshot]:
    with Repository(DATASET) as repo:
        return {r.case_id: repo.case_snapshot(r, briefs[r.campaign_id]) for r in requests_all}


@pytest.fixture(scope="module")
def oracle(requests_all):
    """Independent joins straight from SQLite."""
    req = {r.case_id: r for r in requests_all}
    scope_case = {s["scope_id"]: s["case_id"] for s in raw("case_scopes")}
    deliv = {d["delivery_id"]: d for d in raw("delivery_report")}
    del_case = {k: scope_case[d["scope_id"]] for k, d in deliv.items()}
    return {"req": req, "scope_case": scope_case, "del_case": del_case, "outcomes": raw("outcome_reports"),
            "secondaries": raw("secondary_reports"), "limits": raw("ad_limits"), "ab": raw("ab_tests"),
            "segments": raw("video_segment_metrics"), "deliveries": deliv}


# ---------------------------------------------------------------------------- zero post-cutoff leakage
def test_95_of_537_requests_have_post_cutoff_records_and_none_leak(snapshots, oracle) -> None:
    exposed = set()
    for table in ("outcomes", "secondaries"):
        for row in oracle[table]:
            c = oracle["del_case"][row["delivery_id"]]
            if c and row["reported_on"] > oracle["req"][c].as_of.isoformat():
                exposed.add(c)
    assert len(oracle["req"]) == 537 and len(exposed) == 95
    for snap in snapshots.values():
        a = snap.as_of
        assert all(d.delivery_date <= a for d in snap.deliveries)
        dated = [*snap.qualifying_outcomes.values(), *(o for v in snap.funnel_outcomes.values() for o in v),
                 *snap.secondary.values(), *(s for v in snap.other_secondaries.values() for s in v),
                 *snap.ab_rows, *(s for v in snap.segments.values() for s in v), *snap.peers.outcomes,
                 *snap.peers.secondaries, *snap.excluded_operational_exports]
        assert all(x.reported_on <= a for x in dated)
        limits = [*snap.effective_limits.values(), *(x for v in snap.limit_history.values() for x in v)]
        assert all(x.reported_on <= a and x.effective_on <= a for x in limits)


def test_snapshot_membership_matches_oracle(snapshots, oracle) -> None:
    for cid, snap in snapshots.items():
        scopes = {s for s, c in oracle["scope_case"].items() if c == cid}
        assert set(snap.scope_ids) == scopes
        dels = {k for k, d in oracle["deliveries"].items() if d["scope_id"] in scopes}
        assert {d.delivery_id for d in snap.deliveries} == dels
        assert all(not s.eligible for s in snap.ineligible_scopes) and all(s.eligible for s in snap.eligible_scopes)
        assert all(a.ad_source == "campaign" and a.campaign_id == snap.request.campaign_id for a in snap.campaign_ads)
        assert all(a.ad_source == "peer" for a in snap.peers.ads) and all(s.is_peer for s in snap.peers.scopes)


def test_latest_snapshot_selection_matches_oracle(snapshots, oracle) -> None:
    for cid, snap in snapshots.items():
        a, ev = snap.as_of.isoformat(), snap.request.success_event
        for d in snap.deliveries:
            rows = [o for o in oracle["outcomes"] if o["delivery_id"] == d.delivery_id and o["event"] == ev
                    and o["reported_on"] <= a and not (o["measurement_definition"] or "").startswith("Operational dashboard export")]
            exp = max(rows, key=lambda o: (o["reported_on"], vis.id_key(o["report_id"])))["report_id"] if rows else None
            got = snap.qualifying_outcomes.get(d.delivery_id)
            assert (got.report_id if got else None) == exp, (cid, d.delivery_id)


# --------------------------------------------------------------------------------- operational exports
def test_operational_exports_excluded_null_definitions_kept(snapshots, oracle) -> None:
    s164 = snapshots["case_164"]
    assert [o.report_id for o in s164.excluded_operational_exports] == ["outcome-report_5212"]
    assert s164.qualifying_outcomes["delivery_923"].report_id == "outcome-report_1879"
    assert s164.qualifying_outcomes["delivery_923"].count == 23
    assert [o.report_id for o in snapshots["case_323"].excluded_operational_exports] == ["outcome-report_5211"]
    assert all(not vis.is_operational_export(o.measurement_definition)
               for s in snapshots.values() for o in s.qualifying_outcomes.values())
    null_rows = [o for o in oracle["outcomes"] if o["measurement_definition"] is None
                 and oracle["del_case"][o["delivery_id"]]
                 and o["event"] == oracle["req"][oracle["del_case"][o["delivery_id"]]].success_event]
    assert len(null_rows) == 1991
    with Repository(DATASET) as repo:
        by_case = defaultdict(list)
        for o in null_rows:
            by_case[oracle["del_case"][o["delivery_id"]]].append(o)
        visible = late = 0
        for cid, rows in by_case.items():
            a = oracle["req"][cid].as_of
            seen = {r.report_id for r in repo.outcome_rows({o["delivery_id"] for o in rows}, a)}
            for o in rows:
                if o["reported_on"] <= a.isoformat():
                    assert o["report_id"] in seen      # NULL definition never dropped by the LIKE predicate
                    visible += 1
                else:
                    assert o["report_id"] not in seen
                    late += 1
    assert visible + late == 1991 and visible > 0


# --------------------------------------------------------------------------------------- ad_limits
def test_ad_limits_rule_a(snapshots, oracle) -> None:
    post_cutoff, future_effective, current = set(), set(), set()
    for x in oracle["limits"]:
        a = oracle["req"][oracle["scope_case"][x["scope_id"]]].as_of.isoformat()
        if x["reported_on"] > a:
            post_cutoff.add(x["limit_id"])
        elif x["effective_on"] > a:
            future_effective.add(x["limit_id"])
        else:
            current.add(x["limit_id"])
    assert (len(post_cutoff), len(future_effective), len(current)) == (116, 68, 608)
    seen = {x.limit_id for s in snapshots.values() for v in s.limit_history.values() for x in v}
    assert seen == current and not seen & (post_cutoff | future_effective)
    superseded_by_looser = 0
    for snap in snapshots.values():
        for key, hist in snap.limit_history.items():
            chosen = snap.effective_limits[key]
            assert chosen == max(hist, key=vis.limit_order_key)            # latest effective, not strictest
            caps = [h.max_spend_usd for h in hist if h.max_spend_usd is not None]
            if len(hist) > 1 and chosen.max_spend_usd is not None and chosen.max_spend_usd > min(caps):
                superseded_by_looser += 1
                assert chosen.effective_on > min(hist, key=lambda h: h.max_spend_usd or Decimal("1e9")).effective_on
    assert superseded_by_looser == 8


def test_limit_tie_breaks_are_numeric() -> None:
    def lim(i: int, eff: str, rep: str, cap: float) -> AdLimit:
        return AdLimit(limit_id=f"ad-limit_{i}", scope_id="scope_1", ad_id="ad_1", max_spend_usd=cap,
                       effective_on=eff, reported_on=rep, reason="r")
    rows = [lim(9, "2026-01-02", "2026-01-02", 10), lim(10, "2026-01-02", "2026-01-02", 20),
            lim(11, "2026-01-05", "2026-01-01", 30), lim(12, "2026-01-01", "2026-01-04", 40)]
    eff = vis.effective_limits(rows, D("2026-01-03"))
    assert eff[("scope_1", "ad_1")].limit_id == "ad-limit_10"                       # 10 > 9 numerically
    assert [x.limit_id for x in vis.limit_history(rows, D("2026-01-03"))[("scope_1", "ad_1")]] == ["ad-limit_9", "ad-limit_10"]
    assert vis.effective_limits(rows, D("2026-01-05"))[("scope_1", "ad_1")].limit_id == "ad-limit_11"


def test_visibility_units() -> None:
    def out(i: int, rep: str, count: int | None = 1, md: str | None = None, settles: str | None = None) -> OutcomeReport:
        return OutcomeReport(report_id=f"outcome-report_{i}", delivery_id="delivery_1", event="e", stage="outcome",
                             count=count, reported_on=rep, settles_on=settles, measurement_definition=md)
    rows = [out(9, "2026-01-02"), out(10, "2026-01-02"), out(11, "2026-01-03", md="operational DASHBOARD export. x"),
            out(12, "2026-01-04")]
    assert vis.latest_outcomes(rows, D("2026-01-03"))[("delivery_1", "e")].report_id == "outcome-report_10"
    assert [r.report_id for r in vis.excluded_operational_exports(rows, D("2026-01-03"))] == ["outcome-report_11"]
    seg = lambda i, rep, s: VideoSegment(segment_report_id=f"video-segment_{i}", delivery_id="delivery_1",  # noqa: E731
                                         segment_start_ms=s, segment_end_ms=s + 1000, playbacks_at_start=10,
                                         playbacks_at_end=5, cta_clicks=0, reported_on=rep)
    segs = vis.latest_segments([seg(1, "2026-01-01", 0), seg(2, "2026-01-02", 1000), seg(3, "2026-01-02", 0),
                                seg(4, "2026-01-09", 0)], D("2026-01-05"))
    assert [s.segment_report_id for s in segs["delivery_1"]] == ["video-segment_3", "video-segment_2"]
    late = Delivery(delivery_id="delivery_1", scope_id="scope_1", delivery_date="2026-02-01", impressions=1,
                    clicks=0, spend_usd=1, ad_id="ad_1")
    with pytest.raises(vis.CutoffViolation):
        vis.assert_deliveries_visible([late], D("2026-01-31"))


# ------------------------------------------------------------------------------------------- loaders
def test_requests_exact_values_and_strict_header(tmp_path: Path, requests_all) -> None:
    sample = {r.case_id: r for r in requests_all}["case_01"]
    assert str(sample.budget_usd) == "180.0" and str(sample.secondary_limit_pct) == "10.0"   # nothing re-formatted
    src = (DATASET / "sample_marketing_requests.csv").read_text(encoding="utf-8")
    bad_header = tmp_path / "h.csv"
    bad_header.write_text(src.replace("case_id,campaign_id", "campaign_id,case_id", 1), encoding="utf-8")
    with pytest.raises(DataLoadError):
        load_requests(bad_header)
    lines = src.splitlines()
    dup = tmp_path / "d.csv"
    dup.write_text("\n".join([*lines, lines[1]]) + "\n", encoding="utf-8")
    with pytest.raises(DataLoadError, match="duplicate"):
        load_requests(dup)


def test_all_30_briefs_resolve_by_header(briefs, requests_all) -> None:
    assert sorted(briefs) == [f"campaign_{i:02d}" for i in range(1, 31)]
    assert briefs["campaign_13"].relative_path == "campaign_briefs/fanout.md"
    assert briefs["campaign_03"].relative_path == "campaign_briefs/starbucks.md"
    assert briefs["campaign_03"].total_budget_usd == Decimal("580") and briefs["campaign_03"].testing_allowance_usd == Decimal("280")
    assert {r.campaign_id for r in requests_all} <= set(briefs)


def test_brief_loader_rejects_mismatch_and_duplicates(tmp_path: Path) -> None:
    good = (DATASET / "campaign_briefs" / "fanout.md").read_text(encoding="utf-8")
    d = tmp_path / "b"
    d.mkdir()
    (d / "a.md").write_text(good, encoding="utf-8")
    (d / "b.md").write_text(good, encoding="utf-8")
    with pytest.raises(DataLoadError, match="duplicate"):
        load_briefs(d)
    (d / "b.md").write_text(good.replace("`campaign_13`", "campaign_13"), encoding="utf-8")
    with pytest.raises(DataLoadError, match="header"):
        load_briefs(d)


def test_media_paths_carousels_and_text_only(snapshots) -> None:
    ads = {a["ad_id"]: a for a in raw("ads")}
    multi = {k: v for k, v in ads.items() if len(split_media_path(v["media_path"])) > 1}
    assert len(multi) == 6
    media_root = (DATASET / "media").resolve()
    for ad in ads.values():
        paths = resolve_media_paths(ad["media_path"], DATASET)
        assert len(paths) == len(split_media_path(ad["media_path"]))
        assert all(p.is_relative_to(media_root) and p.is_file() for p in paths)
    assert {len(resolve_media_paths(v["media_path"], DATASET)) for v in multi.values()} == {3, 8}
    fanout = [a for a in ads.values() if a["campaign_id"] == "campaign_13" and a["ad_source"] == "campaign"]
    assert fanout and all(resolve_media_paths(a["media_path"], DATASET) == () for a in fanout)
    assert split_media_path("media/a.jpg\r\nmedia/b.jpg\n") == ("media/a.jpg", "media/b.jpg")


# ------------------------------------------------------------------------------------------- security
@pytest.mark.parametrize("bad", ["../README.md", "media/../ads.sqlite", "/etc/passwd.jpg", "C:/Windows/x.jpg",
                                 "//server/share/x.jpg", "media/att/x\x00.jpg", "media\\att\\x.jpg",
                                 "media/att/bring-your-phone-still-1448495016928983.jpg.exe", "ads.sqlite",
                                 "media/att/missing.jpg", "media//att/x.jpg", "media/./att/x.jpg"])
def test_media_path_attacks_rejected(bad: str) -> None:
    with pytest.raises(MediaPathError):
        resolve_media_paths(bad, DATASET)


def test_oversize_rejected(tmp_path: Path) -> None:
    (tmp_path / "media").mkdir()
    big = tmp_path / "media" / "big.jpg"
    with big.open("wb") as fh:
        fh.truncate(50 * 1024 * 1024 + 1)            # sparse; no real 50 MB write
    with pytest.raises(MediaPathError, match="50 MB"):
        resolve_media_paths("media/big.jpg", tmp_path)


def test_symlink_rejected_on_any_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Host-independent: fake a symlink mode for one path component (no OS symlink privilege needed)."""
    import stat as st_mod
    (tmp_path / "media").mkdir()
    target = tmp_path / "media" / "link.jpg"
    target.write_bytes(b"x")
    real_lstat = Path.lstat

    def fake_lstat(self: Path):
        res = real_lstat(self)
        if self == target:
            return os.stat_result((st_mod.S_IFLNK | 0o777, *tuple(res)[1:]))
        return res
    monkeypatch.setattr(Path, "lstat", fake_lstat)
    with pytest.raises(MediaPathError, match="symlink"):
        resolve_media_paths("media/link.jpg", tmp_path)


def test_real_symlink_rejected(tmp_path: Path) -> None:
    (tmp_path / "media").mkdir()
    (tmp_path / "outside.jpg").write_bytes(b"x")
    try:
        os.symlink(tmp_path / "outside.jpg", tmp_path / "media" / "link.jpg")
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation not permitted on this host")
    with pytest.raises(MediaPathError, match="symlink"):
        resolve_media_paths("media/link.jpg", tmp_path)


def test_sqlite_is_read_only_and_identifiers_allowlisted() -> None:
    with Repository(DATASET) as repo:
        con = repo._conns["ads"]
        assert con.execute("PRAGMA query_only").fetchone()[0] == 1
        for stmt in ("DELETE FROM ads", "UPDATE ads SET brand = 'x'", "INSERT INTO ads(ad_id) VALUES ('ad_999')",
                     "CREATE TABLE t(x)", "DROP TABLE ads"):
            with pytest.raises(sqlite3.OperationalError):
                con.execute(stmt)
        with pytest.raises(ValueError):
            repo._select("sqlite_master")
        with pytest.raises(ValueError):
            repo._select("ads", [("ad_id; DROP TABLE ads", "=", "x")])
        with pytest.raises(ValueError):
            repo._select("ads", [("ad_id", "OR 1=1 --", "x")])
        assert repo._select("ads", [("ad_id", "=", "ad_01' OR '1'='1")]) == []   # bound parameter, not SQL
        assert len(repo._select("ads", [("ad_id", "IN", [f"ad_{i:02d}" for i in range(1, 10)] * 300)])) == 9
    assert repo.closed
    with pytest.raises(RuntimeError):
        repo._select("ads")


def test_schema_drift_fails_closed(tmp_path: Path) -> None:
    ds = tmp_path / "dataset"
    ds.mkdir()
    for f in DATASET.glob("*.sqlite"):
        shutil.copy2(f, ds / f.name)                 # copies only; the real dataset is never opened for write
    con = sqlite3.connect(ds / "ads.sqlite")
    con.execute("ALTER TABLE ads ADD COLUMN injected TEXT")
    con.commit()
    con.close()
    with pytest.raises(SchemaDrift):
        Repository(ds)


def test_manifest_tamper_detection(tmp_path: Path) -> None:
    real = build_manifest(DATASET)
    assert len(real) == 131
    assert verify_dataset_integrity(DATASET, real)
    ds = tmp_path / "ds"
    (ds / "sub").mkdir(parents=True)
    (ds / "a.csv").write_text("a\n", encoding="utf-8")
    (ds / "sub" / "b.md").write_text("b\n", encoding="utf-8")
    m = build_manifest(ds)
    verify_dataset_integrity(ds, m)
    (ds / "a.csv").write_text("a\r\n", encoding="utf-8")       # a line-ending change counts as tampering
    with pytest.raises(DatasetIntegrityError, match="changed"):
        verify_dataset_integrity(ds, m)
    (ds / "a.csv").write_text("a\n", encoding="utf-8")
    (ds / "new.txt").write_text("x", encoding="utf-8")
    with pytest.raises(DatasetIntegrityError, match="added"):
        verify_dataset_integrity(ds, m)
    (ds / "new.txt").unlink()
    (ds / "sub" / "b.md").unlink()
    with pytest.raises(DatasetIntegrityError, match="removed"):
        verify_dataset_integrity(ds, m)

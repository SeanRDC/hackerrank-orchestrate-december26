"""inputs.py validates every real kickoff row (read-only, immutable SQLite) and rejects CHECK violations."""
from __future__ import annotations

import sqlite3
from decimal import Decimal

import pytest
from pydantic import ValidationError

from schemas.inputs import (ABTestRow, Ad, AdLimit, CaseScope, Delivery, MarketingRequest, OutcomeReport,
                            SecondaryReport, VideoSegment)
from tests.conftest import DATASET, read_dataset_csv

TABLES = {"ads": Ad, "case_scopes": CaseScope, "delivery_report": Delivery, "outcome_reports": OutcomeReport,
          "secondary_reports": SecondaryReport, "ad_limits": AdLimit, "ab_tests": ABTestRow,
          "video_segment_metrics": VideoSegment}


def _rows(table: str) -> list[dict]:
    con = sqlite3.connect(f"file:{(DATASET / (table + '.sqlite')).as_posix()}?mode=ro&immutable=1", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(f"SELECT * FROM {table}")]   # identifier from fixed allowlist
    finally:
        con.close()


@pytest.mark.parametrize("name,expected", [("marketing_requests.csv", 500), ("sample_marketing_requests.csv", 37)])
def test_every_request_validates(name: str, expected: int) -> None:
    reqs = [MarketingRequest.model_validate(r) for r in read_dataset_csv(name)]
    assert len(reqs) == expected
    assert all(r.budget_usd == r.budget_int for r in reqs)


@pytest.mark.parametrize("table", sorted(TABLES))
def test_every_sqlite_row_validates(table: str) -> None:
    model = TABLES[table]
    rows = _rows(table)
    assert rows
    for row in rows:
        model.model_validate(row)


def test_money_is_exact_decimal_and_null_semantics() -> None:
    d = Delivery.model_validate({"delivery_id": "delivery_1", "scope_id": "scope_1", "delivery_date": "2026-01-18",
                                 "impressions": 1, "clicks": 1, "spend_usd": 111.83, "ad_id": "ad_1"})
    assert d.spend_usd == Decimal("111.83")
    r = MarketingRequest.model_validate({**read_dataset_csv("marketing_requests.csv")[0]})
    assert r.outcome_value_usd is None and r.incentive_cost_usd is None   # '' -> None, never 0
    s = CaseScope.model_validate({"scope_id": "scope_9", "case_id": "case_9", "country": "US", "audience": "a",
                                  "platform": "Facebook", "channel": "facebook_feed", "eligible": 1,
                                  "max_spend_usd": 0.0})
    assert s.eligible is True and s.max_spend_usd == Decimal(0)          # 0 cap = $0 allowed (D2)


def test_carousel_media_paths_split_on_newlines() -> None:
    ads = {a["ad_id"]: Ad.model_validate(a) for a in _rows("ads")}
    assert len(ads["ad_36"].media_paths) == 8 and ads["ad_36"].creative_format == "carousel"
    assert ads["ad_12"].creative_format == "text"
    assert ads["ad_13"].creative_format == "video"


@pytest.mark.parametrize("model,row", [
    (MarketingRequest, {**read_dataset_csv("sample_marketing_requests.csv")[0], "budget_usd": "180.5"}),
    (MarketingRequest, {**read_dataset_csv("sample_marketing_requests.csv")[0], "decision_deadline": "2026-01-01"}),
    (MarketingRequest, {**read_dataset_csv("sample_marketing_requests.csv")[0], "outcome_value_usd": "-5"}),
    (OutcomeReport, {"report_id": "outcome-report_1", "delivery_id": "delivery_1", "event": "e", "stage": "outcome",
                     "count": 3, "reported_on": "2026-01-02", "settles_on": "2026-01-03"}),
    (SecondaryReport, {"report_id": "secondary-report_1", "delivery_id": "delivery_1", "metric": "m",
                       "numerator": 5, "denominator": 4, "window_days": 3, "reported_on": "2026-01-02"}),
    (AdLimit, {"limit_id": "ad-limit_1", "scope_id": "scope_1", "ad_id": "ad_1", "effective_on": "2026-01-02",
               "reported_on": "2026-01-02", "reason": "r"}),
    (CaseScope, {"scope_id": "scope_1", "case_id": None, "country": "US", "audience": "a", "platform": "p",
                 "channel": "c", "eligible": 1}),
])
def test_check_constraints_enforced(model, row) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(row)

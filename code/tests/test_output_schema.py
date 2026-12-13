"""output.py vs all 37 worked plans (zero schema drift) + negative contract cases."""
from __future__ import annotations

import copy
import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from schemas.output import JSON_COLUMNS, OUTPUT_COLUMNS, Comparison, OutputRow, SecondaryMetric
from tests.conftest import read_dataset_csv

WORKED = read_dataset_csv("sample_output.csv")
REQUESTS = {r["case_id"]: r for r in read_dataset_csv("sample_marketing_requests.csv")}


def test_worked_plan_inventory() -> None:
    assert len(WORKED) == 37
    assert tuple(WORKED[0]) == OUTPUT_COLUMNS
    assert {r["case_id"] for r in WORKED} == set(REQUESTS)


@pytest.mark.parametrize("record", WORKED, ids=[r["case_id"] for r in WORKED])
def test_worked_plan_parses_round_trips_and_reconciles(record: dict[str, str]) -> None:
    row = OutputRow.from_csv_record(record)
    out = row.to_csv_record()
    assert tuple(out) == OUTPUT_COLUMNS
    for col in JSON_COLUMNS:
        assert json.loads(out[col]) == json.loads(record[col]), col
        assert out[col] == json.dumps(json.loads(out[col]), ensure_ascii=False, separators=(",", ":"))  # compact
        assert "\n" not in out[col]
    assert out["unallocated_budget_usd"] == record["unallocated_budget_usd"]
    assert out["rationale"] == record["rationale"]
    assert row.reconciles(Decimal(REQUESTS[record["case_id"]]["budget_usd"]))


def _base() -> dict[str, str]:
    return dict(next(r for r in WORKED if r["case_id"] == "case_01"))


def _mutate(col: str, fn) -> dict[str, str]:
    rec = _base()
    data = json.loads(rec[col])
    fn(data)
    rec[col] = json.dumps(data)
    return rec


@pytest.mark.parametrize("record", [
    _mutate("allocations_json", lambda d: d[0].__setitem__("allocation_usd", True)),          # bool ≠ int
    _mutate("allocations_json", lambda d: d[0].__setitem__("allocation_usd", "55")),          # str ≠ int
    _mutate("allocations_json", lambda d: d[0].__setitem__("allocation_usd", 55.5)),          # cents
    _mutate("allocations_json", lambda d: d[0].__setitem__("allocation_usd", 0)),             # must be > 0
    _mutate("allocations_json", lambda d: d[0].__setitem__("extra", 1)),                      # extra=forbid
    _mutate("allocations_json", lambda d: d.append(copy.deepcopy(d[0]))),                     # duplicate line
    _mutate("decision_metrics_json", lambda d: d[3]["secondary"].__setitem__("value", 3.0)),  # pending + value
    _mutate("decision_metrics_json", lambda d: d[0]["secondary"].__setitem__("meets_limit", True)),  # 12% <= 10
    _mutate("decision_metrics_json", lambda d: d[0]["primary"].__setitem__("unit", "count")),
    _mutate("comparisons_json", lambda d: d[0].__setitem__("comparison_id", None)),           # analyzed w/o id
    _mutate("comparisons_json", lambda d: d[1].__setitem__("comparison_id", "ab-test_99")),   # proposed with id
    _mutate("evidence_refs_json", lambda d: d[0].__setitem__("source_id", "../etc/passwd")),
])
def test_contract_violations_rejected(record: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        OutputRow.from_csv_record(record)


@pytest.mark.parametrize("field,value", [("unallocated_budget_usd", "15.0"), ("unallocated_budget_usd", "-1"),
                                         ("rationale", "=HYPERLINK(1)"), ("rationale", "two\nlines")])
def test_scalar_column_violations(field: str, value: str) -> None:
    rec = _base()
    rec[field] = value
    with pytest.raises((ValidationError, ValueError)):
        OutputRow.from_csv_record(rec)


def test_non_array_cell_and_wrong_header() -> None:
    rec = _base()
    rec["comparisons_json"] = "{}"
    with pytest.raises(ValueError):
        OutputRow.from_csv_record(rec)
    swapped = {("rationale" if k == "case_id" else "case_id" if k == "rationale" else k): v for k, v in _base().items()}
    with pytest.raises(ValueError):
        OutputRow.from_csv_record(swapped)


def test_null_vs_zero_semantics() -> None:
    zero = SecondaryMetric(name="r", value=0.0, unit="percent", status="confirmed", operator="<=", limit=4.0,
                           meets_limit=True, numerator=0, denominator=17)
    assert zero.value == 0.0 and zero.meets_limit is True
    with pytest.raises(ValidationError):   # unavailable must not carry a measured value
        SecondaryMetric(name="r", value=0.0, unit="percent", status="unavailable", operator="<=", limit=4,
                        meets_limit=None)
    with pytest.raises(ValidationError):   # partial_window cannot establish the limit (OPEN-3)
        SecondaryMetric(name="r", value=3.0, unit="percent", status="partial_window", operator="<=", limit=4,
                        meets_limit=True)
    with pytest.raises(ValidationError):   # numerator/denominator must reproduce value (half-even cents)
        SecondaryMetric(name="r", value=4.0, unit="percent", status="confirmed", operator="<=", limit=10,
                        meets_limit=True, numerator=1, denominator=24)
    ok = SecondaryMetric(name="r", value=4.17, unit="percent", status="confirmed", operator=">=", limit=4.17,
                         meets_limit=True, numerator=1, denominator=24)   # equality passes a floor
    assert ok.meets_limit


def test_test_cost_fields_consistency() -> None:
    base = dict(status="proposed", comparison_id=None, arms=["A", "B"], varied=["x"], held_fixed=["y"],
                decision_rule="switch if …")
    assert Comparison(**base, estimated_cost_usd=50, available_for_test_usd=60, fits_budget=True).fits_budget
    with pytest.raises(ValidationError):
        Comparison(**base, estimated_cost_usd=50, available_for_test_usd=30, fits_budget=True)
    with pytest.raises(ValidationError):
        Comparison(**base, fits_budget=False)
    dumped = Comparison(**base).model_dump(mode="json", exclude_unset=True)
    assert dumped["comparison_id"] is None and "fits_deadline" not in dumped   # required-null kept, extension omitted

import pandas as pd
import pytest
from conftest import COLS, C, N, mk

from commission_engine import SchemaError, validate_and_clean
from commission_engine.data import COMMISSIONABLE, NON_COMMISSIONABLE


def test_schema_and_canonical_columns(raw):
    rows, q = validate_and_clean(raw)
    assert list(rows.columns) == ["flight_number", "travel_date", "booking_class", "sale_type", "revenue", "tickets"]
    assert q.ok
    assert q.rows_raw == len(raw) and q.rows_clean == len(rows)
    assert q.flight_days == 42


def test_missing_column_raises(raw):
    with pytest.raises(SchemaError, match="Missing required columns"):
        validate_and_clean(raw.drop(columns=["$ Revenue"]))


def test_header_aliases_and_sale_type_normalisation():
    df = pd.DataFrame([["7", "2026-01-01", "y", "commissionable tickets", 100, 1],
                       ["7", "2026-01-01", "y", "Non-Commissionable Tickets", 50, 1],
                       ["7", "2026-01-01", "B", "NON_COMMISSIONABLE", 50, 1]],
                      columns=["flight_no", "Departure Date", "RBD", "sale type", "Revenue", "tickets"])
    rows, q = validate_and_clean(df)
    assert set(rows["sale_type"]) == {COMMISSIONABLE, NON_COMMISSIONABLE}
    assert rows["sale_type"].tolist().count(NON_COMMISSIONABLE) == 2
    assert set(rows["booking_class"]) == {"Y", "B"}
    assert q.ok


def test_exact_duplicates_dropped_and_key_duplicates_summed():
    df = mk([("1", "2026-01-01", 100, 10, 200.0)])
    df = pd.concat([df, df.iloc[[0]]], ignore_index=True)                 # exact duplicate
    df = pd.concat([df, pd.DataFrame([["1", "2026-01-01", "Y", N, 500.0, 5]], columns=COLS)])  # key dup
    rows, q = validate_and_clean(df)
    codes = {i.code: i.count for i in q.issues}
    assert codes["exact_duplicates"] == 1
    assert "key_duplicates_summed" in codes
    assert len(rows) == 2
    non = rows[rows.sale_type == NON_COMMISSIONABLE].iloc[0]
    assert non.tickets == 95 and non.revenue == 9500.0


def test_missing_keys_bad_values_and_invalid_sale_type_dropped():
    df = pd.DataFrame([
        ["1", "2026-01-01", "Y", C, 100, 1],
        [None, "2026-01-01", "Y", C, 100, 1],
        ["1", "not a date", "Y", C, 100, 1],
        ["1", "2026-01-01", "Y", "GROUP", 100, 1],
        ["1", "2026-01-01", "B", C, "abc", 1],
        ["1", "2026-01-01", "M", N, -50, -1],
        [None, None, None, None, None, None],
    ], columns=COLS)
    rows, q = validate_and_clean(df)
    codes = {i.code for i in q.issues}
    assert {"missing_key", "invalid_sale_type", "invalid_revenue", "negative_values", "blank_rows"} <= codes
    assert not q.ok
    assert len(rows) == 2  # the good row + the negative (flagged, kept) row


def test_over_capacity_flagged():
    rows, q = validate_and_clean(mk([("1", "2026-01-01", 260, 10, 100.0)]), capacity=250)
    assert "over_capacity" in {i.code for i in q.issues}

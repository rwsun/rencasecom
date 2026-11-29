import pandas as pd
import pytest
from conftest import mk

from commission_engine import (
    RateTable, apply_hysteresis, build_flight_days, classify_flights, compare_models, rate_for,
    run_analysis, validate_and_clean, with_overrides, zone_for,
)
from commission_engine.classify import MissingInputError
from commission_engine.data import COMMISSIONABLE


def _compared(rows, config, **kw):
    fd = build_flight_days(rows, config.capacity)
    cls, notes = classify_flights(fd, config, **kw)
    return compare_models(cls, config), notes


# ---------------------------------------------------------------- reconciliation
def test_totals_reconcile_to_data(clean, result, config):
    fd = result.tables["flight_days"]
    comm_rev = clean.loc[clean.sale_type == COMMISSIONABLE, "revenue"].sum()
    assert fd["comm_revenue"].sum() == pytest.approx(comm_rev)
    assert fd["total_tickets"].sum() == pytest.approx(clean["tickets"].sum())
    assert fd["total_revenue"].sum() == pytest.approx(clean["revenue"].sum())
    assert fd["commission_flat3"].sum() == pytest.approx(0.03 * comm_rev)

    total = result.tables["by_zone"].set_index("zone").loc["TOTAL"]
    by_class = result.tables["by_booking_class"]
    by_flight = result.tables["by_flight"]
    by_dow = result.tables["by_day_of_week"]
    for col in ("commission_flat3", "commission_tiered", "comm_revenue", "comm_tickets"):
        assert total[col] == pytest.approx(fd[col].sum())
        assert by_class[col].sum() == pytest.approx(fd[col].sum())
        assert by_flight[col].sum() == pytest.approx(fd[col].sum())
        assert by_dow[col].sum() == pytest.approx(fd[col].sum())
    assert result.summary["existing_bookings"]["commission_tiered"] == pytest.approx(fd["commission_tiered"].sum())


def test_tiers_sum_to_total(result):
    z = result.tables["by_zone"]
    tiers, total = z[z.zone != "TOTAL"], z[z.zone == "TOTAL"].iloc[0]
    for col in ("flight_days", "comm_revenue", "commission_flat3", "commission_tiered", "commission_delta"):
        assert tiers[col].sum() == pytest.approx(total[col])
    assert tiers["flight_days"].sum() == 42
    # each zone's tiered commission = its rate x its commissionable revenue
    for _, r in tiers.iterrows():
        assert r.commission_tiered == pytest.approx(r.nominal_rate * r.comm_revenue)


def test_non_commissionable_never_earns(result, clean, config):
    from commission_engine import row_level_commission
    rc = row_level_commission(clean, result.tables["flight_days"], config)
    non = rc[rc.sale_type != COMMISSIONABLE]
    assert (non.commission_flat3 == 0).all() and (non.commission_tiered == 0).all()


# ---------------------------------------------------------------- boundaries
@pytest.mark.parametrize("tickets,zone,rate", [
    (174, "GREEN", 0.05), (175, "AMBER", 0.025), (199, "AMBER", 0.025), (200, "RED", 0.01), (250, "RED", 0.01),
    (0, "GREEN", 0.05),
])
def test_boundaries_exact(config, tickets, zone, rate):
    lf = tickets / config.capacity
    assert zone_for(lf, config.rate_table) == zone
    assert rate_for(lf, config.rate_table) == rate
    rows, _ = validate_and_clean(mk([("1", "2026-01-01", tickets, min(tickets, 10), 100.0)]))
    cmp_, _ = _compared(rows, config)
    assert cmp_.iloc[0].zone == zone


def test_float_boundary_precision(config):
    assert zone_for(0.7000000000000001, config.rate_table) == "AMBER"
    assert zone_for(0.6999999999999999, config.rate_table) == "AMBER"  # rounds to 0.70
    assert zone_for(0.699, config.rate_table) == "GREEN"


# ---------------------------------------------------------------- zero / empty commissionable
def test_zero_commissionable_tickets(config):
    rows, _ = validate_and_clean(mk([("1", "2026-01-01", 120, 0, 100.0), ("2", "2026-01-01", 120, 10, 100.0)]))
    res = run_analysis(rows, config)
    fd = res.tables["flight_days"].set_index("flight_number")
    assert fd.loc["1", "commission_flat3"] == 0 and fd.loc["1", "commission_tiered"] == 0
    assert fd.loc["2", "commission_tiered"] == pytest.approx(0.05 * 1000)


def test_flight_day_with_only_non_commissionable_rows(config):
    df = mk([("1", "2026-01-01", 120, 10, 100.0), ("2", "2026-01-01", 180, 0, 100.0)])
    df = df[~((df["Flight Number"] == "2") & (df["Sale Type"].str.startswith("COMM")))]
    rows, q = validate_and_clean(df)
    assert "no_commissionable_tickets" in {i.code for i in q.issues}
    res = run_analysis(rows, config)
    fd = res.tables["flight_days"].set_index("flight_number")
    assert fd.loc["2", "zone"] == "AMBER" and fd.loc["2", "commission_tiered"] == 0


def test_all_zero_commissionable_dataset_does_not_crash(config):
    rows, _ = validate_and_clean(mk([("1", "2026-01-01", 120, 0, 100.0), ("2", "2026-01-02", 210, 0, 100.0)]))
    res = run_analysis(rows, config)
    assert res.summary["existing_bookings"]["commission_flat3"] == 0
    assert res.summary["net_impact"]["inc_tickets"] == 0


# ---------------------------------------------------------------- zone modes
def test_forecast_mode(clean, config):
    cfg = with_overrides(config, {"zone_mode": {"mode": "forecast"}})
    fd = build_flight_days(clean, cfg.capacity)
    fc = fd[["flight_number", "travel_date"]].assign(forecast_lf=0.5)
    cls, notes = classify_flights(fd, cfg, forecast=fc)
    assert (cls.zone == "GREEN").all()
    assert cls.basis_source.str.startswith("forecast_lf_D-21").all()


def test_forecast_mode_missing_table(clean, config):
    cfg = with_overrides(config, {"zone_mode": {"mode": "forecast"}})
    fd = build_flight_days(clean, cfg.capacity)
    with pytest.raises(MissingInputError):
        classify_flights(fd, cfg)
    cfg2 = with_overrides(cfg, {"zone_mode": {"fallback_to_final_if_missing": True}})
    cls, notes = classify_flights(fd, cfg2)
    assert any("fell back to final LF" in n for n in notes)
    assert (cls.basis_source == "final_lf").all()


def test_historical_peak_override(clean, config):
    cfg = with_overrides(config, {"zone_mode": {"mode": "historical_peak"}})
    fd = build_flight_days(clean, cfg.capacity)
    peaks = pd.DataFrame({"flight_number": ["303", "606"], "peak_lf": [0.90, 0.85]})
    cls, _ = classify_flights(fd, cfg, peaks=peaks)
    assert (cls[cls.flight_number == "303"].zone == "RED").all()          # 90% > 85%
    assert cls[cls.flight_number == "303"].peak_override.all()
    assert not cls[cls.flight_number == "606"].peak_override.any()         # 85% is not > 85%
    assert cls.zone_rank.dtype.kind == "i"
    assert (cls[cls.flight_number == "303"].rate_tiered == 0.01).all()


# ---------------------------------------------------------------- hysteresis
def test_apply_hysteresis(config):
    t = config.rate_table
    assert apply_hysteresis([0.69, 0.71, 0.715, 0.72, 0.69, 0.679], t, 0.02) == \
        ["GREEN", "GREEN", "GREEN", "AMBER", "AMBER", "GREEN"]
    assert apply_hysteresis([0.71, 0.75], t, 0.0) == ["AMBER", "AMBER"]
    assert apply_hysteresis([], t, 0.02) == []
    assert apply_hysteresis([0.95, 0.79], t, 0.02) == ["RED", "RED"]


def test_hysteresis_in_classify(config):
    rows, _ = validate_and_clean(mk([("1", "2026-01-01", 179, 10, 100.0)]))   # final LF 71.6%
    cfg = with_overrides(config, {"settlement": {"hysteresis_points": 0.02}})
    fd = build_flight_days(rows, cfg.capacity)
    hist = pd.DataFrame({"flight_number": ["1"], "travel_date": [pd.Timestamp("2026-01-01")],
                         "as_of": [1], "lf": [0.60]})
    cls, _ = classify_flights(fd, cfg, lf_history=hist)
    assert cls.iloc[0].zone == "GREEN" and cls.iloc[0].rate_tiered == 0.05  # 71.6% < 70% + 2pt
    cls2, notes = classify_flights(fd, cfg)
    assert cls2.iloc[0].zone == "AMBER" and any("no effect" in n for n in notes)


# ---------------------------------------------------------------- swappable rate tables
def test_sliding_and_four_tier_tables(clean, config):
    sliding = RateTable(name="s", kind="sliding",
                        tiers=config.rate_table.tiers, points=[(0, 0.05), (0.6, 0.05), (0.9, 0.01), (1, 0.01)])
    assert rate_for(0.75, sliding) == pytest.approx(0.03)
    assert rate_for(0.5, sliding) == 0.05 and rate_for(0.95, sliding) == 0.01
    four = RateTable(name="4", tiers=[
        {"name": "A", "min_lf": 0, "rate": 0.06}, {"name": "B", "min_lf": 0.5, "rate": 0.04},
        {"name": "C", "min_lf": 0.7, "rate": 0.02}, {"name": "D", "min_lf": 0.9, "rate": 0.0}])
    for table in (sliding, four):
        cfg = with_overrides(config, {"rate_table": table.model_dump()})
        res = run_analysis(clean, cfg)
        fd = res.tables["flight_days"]
        assert res.tables["by_zone"].iloc[-1]["commission_tiered"] == pytest.approx(fd.commission_tiered.sum())
        assert set(fd.zone) <= set(table.zone_names)
    assert len(res.tables["by_zone"]) == 5   # 4 tiers + TOTAL


def test_rate_table_validation():
    with pytest.raises(ValueError):
        RateTable(tiers=[{"name": "A", "min_lf": 0.1, "rate": 0.05}])
    with pytest.raises(ValueError):
        RateTable(kind="sliding", tiers=[{"name": "A", "min_lf": 0, "rate": 0.05}])

import pytest
from conftest import mk

from commission_engine import (
    break_even, build_flight_days, classify_flights, compare_models, net_impact, run_analysis,
    validate_and_clean, with_overrides,
)


def _cmp(rows, cfg):
    cls, _ = classify_flights(build_flight_days(rows, cfg.capacity), cfg)
    return compare_models(cls, cfg)


def test_net_impact_hand_checked(config):
    # One GREEN flight-day: 100 sold, 10 commissionable at $200. One RED: 220 sold, 10 comm at $300.
    rows, _ = validate_and_clean(mk([("1", "2026-01-01", 100, 10, 200.0), ("2", "2026-01-01", 220, 10, 300.0)]))
    cfg = with_overrides(config, {"financials": {"uplift_by_zone": {"GREEN": 0.2, "AMBER": 0.05, "RED": 0.0},
                                                 "variable_cost_per_pax": 60, "cannibalisation_share": 0.25}})
    zone, t = net_impact(_cmp(rows, cfg), cfg)
    # existing: GREEN 2000 x (5% - 3%) = +40 ; RED 3000 x (1% - 3%) = -60 -> D = -20
    assert t["delta_existing"] == pytest.approx(-20)
    # incremental: 10 x 20% = 2 tickets on GREEN at $200; 25% displaced -> 1.5 truly new
    assert t["inc_tickets"] == pytest.approx(2)
    assert t["inc_revenue"] == pytest.approx(1.5 * 200)
    assert t["inc_commission"] == pytest.approx(2 * 200 * 0.05)
    assert t["inc_variable_cost"] == pytest.approx(1.5 * 60)
    assert t["net_impact"] == pytest.approx(300 - 20 - 90 + 20)
    g = zone.set_index("zone")
    assert g.loc["GREEN", "commission_per_inc_ticket"] == pytest.approx(10)
    assert g.loc["GREEN", "net_marginal_revenue_per_ticket"] == pytest.approx(0.75 * (200 - 60))
    assert bool(g.loc["GREEN", "cost_test_pass"]) and t["cost_test_pass"]
    assert g.loc["TOTAL", "net_impact"] == pytest.approx(t["net_impact"])


def test_uplift_capped_at_available_seats(config):
    rows, _ = validate_and_clean(mk([("1", "2026-01-01", 248, 100, 100.0)]))
    cfg = with_overrides(config, {"financials": {"uplift_by_zone": {"GREEN": 0.5, "AMBER": 0.5, "RED": 0.5}}})
    _, t = net_impact(_cmp(rows, cfg), cfg)
    assert t["inc_tickets"] == pytest.approx(2)


def test_cost_test_fails_when_commission_exceeds_margin(config):
    rows, _ = validate_and_clean(mk([("1", "2026-01-01", 100, 10, 62.0)]))  # fare $62, vc $60
    _, t = net_impact(_cmp(rows, config), config)
    assert t["cost_test_pass"] is False   # 5% x 62 = 3.10 > 62 - 60 = 2


def test_break_even_a_zeroes_net_impact(green_heavy, config):
    cmp_ = _cmp(green_heavy, config)
    res, curve = break_even(cmp_, config)
    n = res["a_net_impact_zero"]["tickets"]
    assert res["delta_existing_commission"] > 0 and n > 0
    # scaling the configured uplift so total incremental tickets = n gives net impact ~ 0
    scale = n / res["current_inc_tickets"]
    up = {z: v * scale for z, v in config.financials.uplift_by_zone.items()}
    _, t = net_impact(cmp_, config, uplift=up)
    assert t["net_impact"] == pytest.approx(0, abs=1e-6)
    assert curve["net_impact"].iloc[0] == pytest.approx(-res["delta_existing_commission"])


def test_break_even_b_i_not_achievable_when_incremental_rate_above_flat(green_heavy, config):
    res, _ = break_even(_cmp(green_heavy, config), config)
    b = res["b_i_commission_rate_back_to_flat"]
    assert b["achievable"] is False and b["tickets"] is None and "cannot dilute" in b["reason"]
    assert res["b_ii_extra_commission_covered"]["achievable"] is True


def test_break_even_b_i_achievable_with_red_uplift(config):
    rows, _ = validate_and_clean(mk([("1", "2026-01-01", 100, 40, 200.0), ("2", "2026-01-01", 210, 50, 200.0)]))
    cfg = with_overrides(config, {"rate_table": {"tiers": [
        {"name": "GREEN", "min_lf": 0, "rate": 0.10}, {"name": "AMBER", "min_lf": 0.7, "rate": 0.025},
        {"name": "RED", "min_lf": 0.8, "rate": 0.01}]},
        "financials": {"uplift_by_zone": {"GREEN": 0.0, "AMBER": 0.0, "RED": 0.2}}})
    res, _ = break_even(_cmp(rows, cfg), cfg)
    b = res["b_i_commission_rate_back_to_flat"]
    assert b["achievable"] and b["tickets"] > 0


def test_sensitivity_grid_shape(result):
    assert result.tables["sensitivity_net_impact"].shape == (5, 3)
    assert len(result.tables["sensitivity_grid"]) == 15
    g = result.tables["sensitivity_net_impact"]
    assert g.loc[0.0].nunique() == 1           # zero uplift: cannibalisation irrelevant
    assert (g[0.0].diff().dropna() > 0).all()  # more uplift -> better net impact here


def test_rate_variants_table(result):
    v = result.tables["rate_variants"]
    assert len(v) == 5 and "four_tier" in set(v.variant)
    assert v.loc[v.variant == "four_tier", "tiers"].iloc[0] == 4


def test_agency_and_pilot_outputs(result):
    a = result.tables["agency_archetypes"].set_index("archetype")
    assert a.loc["green_focused", "outcome"] == "winner" and a.loc["red_focused", "outcome"] == "loser"
    c = result.tables["cliff_effects"]
    assert list(c.boundary_tickets) == [175, 200]
    assert (c.earnings_lost_by_tipping_ticket_avg_flight > 0).all()
    p = result.tables["pilot_assignment"]
    assert set(p.group) == {"pilot", "control"} and len(p) == 6
    ss = result.tables["pilot_sample_size"]
    assert ss.primary.sum() == 1 and (ss.flight_days_per_group > 0).all()


def test_summary_is_json_safe(result):
    import json
    json.dumps(result.to_dict(include_tables=True))
    assert any("final LF" in a for a in result.assumptions)

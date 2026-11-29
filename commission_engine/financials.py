"""Financial impact of the tiered model for the airline.

Net impact = incremental revenue
           - commission on incremental tickets
           - variable cost of incremental passengers
           - change in commission on existing bookings (tiered - flat)

Incremental tickets = commissionable tickets x uplift(zone), capped at
available seats. A ``cannibalisation_share`` c of them merely moved from other
flights: they still earn tiered commission here but bring no new revenue and
no new variable cost (default treatment; the 3% they would have earned on the
original flight is not credited back).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .classify import classify_flights
from .commission import compare_models
from .config import EngineConfig, RateTable
from .rates import rate_for, zone_for, zone_index


def zone_fares(compared: pd.DataFrame, config: EngineConfig) -> dict[str, float]:
    """Fare per zone for incremental tickets.

    Uses ``financials.fare_by_zone`` where given, else the average
    commissionable fare in that zone, else the overall average commissionable fare.
    """
    overall = compared["comm_revenue"].sum() / compared["comm_tickets"].sum() \
        if compared["comm_tickets"].sum() else 0.0
    g = compared.groupby("zone")[["comm_revenue", "comm_tickets"]].sum()
    fares = {z: (r.comm_revenue / r.comm_tickets if r.comm_tickets else overall) for z, r in g.iterrows()}
    zones = compared["zone"].unique().tolist()
    for z in zones:
        fares.setdefault(z, overall)
    override = config.financials.fare_by_zone or {}
    fares.update({k: float(v) for k, v in override.items()})
    return fares


def _uplift_series(compared: pd.DataFrame, config: EngineConfig, uplift: dict[str, float]) -> pd.Series:
    """Uplift per flight-day by zone name; zones not in ``uplift`` (e.g. a
    variant's extra tier) inherit the uplift of the base table's zone at that LF."""
    base_zone = compared["lf_basis"].map(lambda x: zone_for(x, config.rate_table))
    u = compared["zone"].map(uplift)
    return u.fillna(base_zone.map(uplift)).fillna(0.0)


def incremental_by_flight_day(
    compared: pd.DataFrame,
    config: EngineConfig,
    uplift: dict[str, float] | None = None,
    cannibalisation: float | None = None,
    rate_table: RateTable | None = None,
) -> pd.DataFrame:
    """Per-flight-day incremental tickets, revenue, commission, cost and net impact.

    Args:
        compared: Output of :func:`commission_engine.commission.compare_models`.
        config: Engine configuration.
        uplift: Override uplift by zone name.
        cannibalisation: Override cannibalisation share.
        rate_table: Table used for re-rating when ``reclassify_after_uplift``.
    """
    fin = config.financials
    uplift = fin.uplift_by_zone if uplift is None else uplift
    c = fin.cannibalisation_share if cannibalisation is None else cannibalisation
    table = rate_table or config.rate_table
    fares = zone_fares(compared, config)

    out = compared.copy()
    out["uplift"] = _uplift_series(out, config, uplift)
    inc = out["comm_tickets"].clip(lower=0) * out["uplift"]
    if fin.cap_uplift_at_available_seats:
        inc = np.minimum(inc, out["available_seats"])
    out["inc_tickets"] = inc
    out["fare_inc"] = out["zone"].map(fares)
    out["rate_inc"] = out["rate_tiered"]
    out["delta_existing"] = out["commission_delta"]
    if fin.reclassify_after_uplift:
        new_lf = out["lf_basis"] + inc / config.capacity
        out["zone_after_uplift"] = new_lf.map(lambda x: zone_for(x, table))
        moved = out["zone_after_uplift"] != out["zone"]
        new_rate = new_lf.map(lambda x: rate_for(x, table))
        out.loc[moved, "rate_inc"] = new_rate[moved]
        out.loc[moved, "delta_existing"] = out["comm_revenue"] * (new_rate - config.flat_rate)
    out["true_inc_tickets"] = inc * (1 - c)
    out["displaced_tickets"] = inc * c
    out["inc_revenue"] = out["true_inc_tickets"] * out["fare_inc"]
    out["inc_commission"] = out["inc_tickets"] * out["fare_inc"] * out["rate_inc"]
    out["inc_variable_cost"] = out["true_inc_tickets"] * fin.variable_cost_per_pax
    out["net_impact"] = (out["inc_revenue"] - out["inc_commission"]
                         - out["inc_variable_cost"] - out["delta_existing"])
    return out


def net_impact(
    compared: pd.DataFrame,
    config: EngineConfig,
    uplift: dict[str, float] | None = None,
    cannibalisation: float | None = None,
    rate_table: RateTable | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Net financial impact by zone, plus the per-ticket cost test.

    Cost test (per zone): commission per incremental ticket (rate x fare) must
    be below that ticket's expected net marginal revenue
    ``(1 - c) x (fare - variable cost)``. A fully-loaded version also spreads
    the change in commission on existing bookings over the incremental tickets.

    Returns:
        (per-zone DataFrame with a TOTAL row, totals dict)
    """
    c = config.financials.cannibalisation_share if cannibalisation is None else cannibalisation
    vc = config.financials.variable_cost_per_pax
    table = rate_table or config.rate_table
    fd = incremental_by_flight_day(compared, config, uplift, c, table)
    fares = zone_fares(compared, config)

    cols = ["comm_tickets", "comm_revenue", "commission_flat3", "commission_tiered", "delta_existing",
            "inc_tickets", "true_inc_tickets", "displaced_tickets", "inc_revenue", "inc_commission",
            "inc_variable_cost", "net_impact"]
    g = fd.groupby("zone")[cols].sum().reindex(table.zone_names).fillna(0.0)
    g.insert(0, "flight_days", fd.groupby("zone").size().reindex(table.zone_names).fillna(0).astype(int))
    g["uplift"] = [fd.loc[fd.zone == z, "uplift"].max() if (fd.zone == z).any() else
                   (uplift or config.financials.uplift_by_zone).get(z, 0.0) for z in g.index]
    g["fare_inc"] = [fares.get(z, np.nan) for z in g.index]
    g["rate"] = [t.rate for t in table.tiers]
    if table.kind == "sliding":
        g["rate"] = np.where(g["inc_tickets"] > 0, g["inc_commission"] / (g["inc_tickets"] * g["fare_inc"]),
                             g["commission_tiered"] / g["comm_revenue"].replace(0, np.nan))
    g["commission_per_inc_ticket"] = g["rate"] * g["fare_inc"]
    g["net_marginal_revenue_per_ticket"] = (1 - c) * (g["fare_inc"] - vc)
    g["cost_test_pass"] = g["commission_per_inc_ticket"] < g["net_marginal_revenue_per_ticket"]
    g["fully_loaded_commission_per_inc_ticket"] = np.where(
        g["inc_tickets"] > 0, (g["inc_commission"] + g["delta_existing"]) / g["inc_tickets"].replace(0, np.nan),
        np.nan)
    g["fully_loaded_pass"] = np.where(
        g["inc_tickets"] > 0,
        g["fully_loaded_commission_per_inc_ticket"] < g["net_marginal_revenue_per_ticket"], None)
    g = g.reset_index().rename(columns={"index": "zone"})

    tot = {k: float(fd[k].sum()) for k in cols}
    tot["flight_days"] = int(len(fd))
    inc_t = tot["inc_tickets"]
    avg_fare = (fd["inc_tickets"] * fd["fare_inc"]).sum() / inc_t if inc_t else np.nan
    tot["commission_per_inc_ticket"] = tot["inc_commission"] / inc_t if inc_t else np.nan
    tot["net_marginal_revenue_per_ticket"] = (1 - c) * (avg_fare - vc) if inc_t else np.nan
    tot["cost_test_pass"] = bool(tot["commission_per_inc_ticket"] < tot["net_marginal_revenue_per_ticket"]) \
        if inc_t else None
    tot["fully_loaded_commission_per_inc_ticket"] = \
        (tot["inc_commission"] + tot["delta_existing"]) / inc_t if inc_t else np.nan
    tot["fully_loaded_pass"] = bool(tot["fully_loaded_commission_per_inc_ticket"]
                                    < tot["net_marginal_revenue_per_ticket"]) if inc_t else None
    tot["total_commission_new"] = tot["commission_tiered"] + tot["inc_commission"]
    tot["cannibalisation_share"] = c
    row = {"zone": "TOTAL", **{k: v for k, v in tot.items() if k in g.columns}}
    row["fare_inc"] = avg_fare
    g = pd.concat([g, pd.DataFrame([row])], ignore_index=True)
    return g, tot


def _breakeven_weights(compared: pd.DataFrame, config: EngineConfig, fd_inc: pd.DataFrame,
                       table: RateTable) -> tuple[pd.Series, str]:
    """Zone mix of incremental tickets used for break-even maths."""
    w = fd_inc.groupby("zone")["inc_tickets"].sum().reindex(table.zone_names).fillna(0.0)
    if w.sum() > 0:
        return w / w.sum(), "mix of incremental tickets implied by uplift_by_zone"
    w[:] = 0.0
    w.iloc[0] = 1.0
    return w, f"uplift is zero everywhere; assumes all incremental tickets land in {table.zone_names[0]}"


def break_even(
    compared: pd.DataFrame,
    config: EngineConfig,
    uplift: dict[str, float] | None = None,
    cannibalisation: float | None = None,
    rate_table: RateTable | None = None,
    curve_points: int = 41,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """Break-even incremental tickets, and the break-even curve.

    With N incremental tickets spread over zones by weight w_z:
      margin per ticket   m = sum w_z [(1-c)(fare_z - vc) - rate_z fare_z]
      net(N)              = N m - D        (D = change in commission on existing bookings)
    (a) net >= 0                         -> N = D / m
    (b-i) commission / commissionable revenue back to the flat rate:
          T0 + N k <= flat (R0 + N (1-c) f)   with k = sum w rate fare, f = sum w fare
          (impossible when incremental tickets carry an average rate >= flat)
    (b-ii) incremental net revenue (ex variable cost) covers the extra commission:
          N [(1-c) f - k] >= D

    Returns:
        (results dict, curve DataFrame of N vs net impact and commission)
    """
    fin = config.financials
    c = fin.cannibalisation_share if cannibalisation is None else cannibalisation
    vc = fin.variable_cost_per_pax
    table = rate_table or config.rate_table
    fd = incremental_by_flight_day(compared, config, uplift, c, table)
    w, basis = _breakeven_weights(compared, config, fd, table)
    fares = zone_fares(compared, config)
    zone_rates = fd.groupby("zone").apply(
        lambda d: (d["inc_commission"].sum() / (d["inc_tickets"] * d["fare_inc"]).sum())
        if d["inc_tickets"].sum() else (d["commission_tiered"].sum() / d["comm_revenue"].sum()
                                        if d["comm_revenue"].sum() else np.nan),
        include_groups=False)
    rates = pd.Series({t.name: (zone_rates.get(t.name) if pd.notna(zone_rates.get(t.name, np.nan))
                                else t.rate) for t in table.tiers})
    f = pd.Series({z: fares.get(z, 0.0) for z in table.zone_names})
    m = float((w * ((1 - c) * (f - vc) - rates * f)).sum())
    k = float((w * rates * f).sum())
    fbar = float((w * f).sum())
    D = float(fd["delta_existing"].sum())
    T0 = float(compared["commission_tiered"].sum())
    R0 = float(compared["comm_revenue"].sum())
    flat = config.flat_rate
    base_comm_tickets = float(compared["comm_tickets"].sum())
    seats_cap = float(fd.loc[fd["zone"].isin(w[w > 0].index), "available_seats"].sum())

    def _n(num: float, den: float) -> float | None:
        if num <= 0:
            return 0.0
        return num / den if den > 0 else None

    n_a = _n(D, m)
    n_bi = _n(T0 - flat * R0, flat * (1 - c) * fbar - k)
    n_bii = _n(D, (1 - c) * fbar - k)

    def _pack(n: float | None, why_not: str) -> dict[str, Any]:
        if n is None:
            return {"tickets": None, "achievable": False, "reason": why_not}
        return {"tickets": n, "pct_of_commissionable_tickets": n / base_comm_tickets if base_comm_tickets else None,
                "within_available_seats": n <= seats_cap, "achievable": True}

    res = {
        "weights_basis": basis,
        "zone_weights": w.to_dict(),
        "margin_per_inc_ticket": m,
        "delta_existing_commission": D,
        "available_seats_in_weighted_zones": seats_cap,
        "current_inc_tickets": float(fd["inc_tickets"].sum()),
        "a_net_impact_zero": _pack(n_a, "each incremental ticket loses money after commission and variable cost"),
        "b_i_commission_rate_back_to_flat": _pack(
            n_bi, f"incremental tickets carry an average commission rate ({k / fbar if fbar else 0:.2%}) "
                  f">= {flat:.1%} x (1 - cannibalisation), so adding volume cannot dilute the rate back to flat"),
        "b_ii_extra_commission_covered": _pack(n_bii, "commission exceeds net fare on each incremental ticket"),
    }

    top = max([x for x in (n_a, n_bii, res["current_inc_tickets"]) if x] or [100.0]) * 2
    ns = np.linspace(0, top, curve_points)
    curve = pd.DataFrame({
        "inc_tickets": ns,
        "net_impact": ns * m - D,
        "total_commission_tiered": T0 + ns * k,
        "total_commission_flat3_existing": flat * R0,
        "effective_rate": (T0 + ns * k) / (R0 + ns * (1 - c) * fbar) if R0 else np.nan,
    })
    return res, curve


def _uplift_profile(level: float, config: EngineConfig, table: RateTable) -> dict[str, float]:
    base = config.financials.uplift_by_zone
    if config.sensitivity.uplift_mode == "uniform":
        return {z: level for z in set(table.zone_names) | set(base)}
    anchor = base.get(config.rate_table.zone_names[0], 0.0)
    if not anchor:
        return {z: level for z in set(table.zone_names) | set(base)}
    return {z: level * v / anchor for z, v in base.items()}


def sensitivity_grid(compared: pd.DataFrame, config: EngineConfig) -> pd.DataFrame:
    """Net impact for every uplift level x cannibalisation share (long format).

    Uplift interpretation follows ``sensitivity.uplift_mode`` (see config).
    """
    rows = []
    for u in config.sensitivity.uplift_levels:
        prof = _uplift_profile(u, config, config.rate_table)
        for c in config.sensitivity.cannibalisation_levels:
            _, t = net_impact(compared, config, prof, c)
            rows.append({"uplift": u, "cannibalisation": c, "inc_tickets": t["inc_tickets"],
                         "inc_revenue": t["inc_revenue"], "inc_commission": t["inc_commission"],
                         "delta_existing": t["delta_existing"], "total_commission_new": t["total_commission_new"],
                         "net_impact": t["net_impact"], "cost_test_pass": t["cost_test_pass"]})
    return pd.DataFrame(rows)


def sensitivity_pivot(grid: pd.DataFrame, value: str = "net_impact") -> pd.DataFrame:
    """Pivot the sensitivity grid: rows = uplift, columns = cannibalisation."""
    return grid.pivot(index="uplift", columns="cannibalisation", values=value)


def rate_variant_table(
    fd_base: pd.DataFrame,
    config: EngineConfig,
    variants: list[RateTable] | None = None,
    forecast: pd.DataFrame | None = None,
    peaks: pd.DataFrame | None = None,
    lf_history: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Compare rate tables: commission on existing bookings and net impact at default uplift.

    Args:
        fd_base: Unclassified flight-days (:func:`build_flight_days`).
        variants: Rate tables to compare (default ``sensitivity.rate_variants``,
            or just the configured table if none are listed).
    """
    variants = variants or config.sensitivity.rate_variants or [config.rate_table]
    rows = []
    for v in variants:
        cls, _ = classify_flights(fd_base, config, v, forecast, peaks, lf_history)
        cmp_ = compare_models(cls, config)
        _, t = net_impact(cmp_, config, rate_table=v)
        counts = cmp_["zone"].value_counts().reindex(v.zone_names).fillna(0).astype(int)
        rows.append({
            "variant": v.name, "kind": v.kind, "tiers": len(v.tiers),
            "zone_counts": ", ".join(f"{z}:{n}" for z, n in counts.items()),
            "commission_flat3": t["commission_flat3"], "commission_tiered_existing": t["commission_tiered"],
            "delta_existing": t["delta_existing"], "inc_tickets": t["inc_tickets"],
            "inc_commission": t["inc_commission"], "net_impact": t["net_impact"],
            "cost_test_pass": t["cost_test_pass"],
        })
    return pd.DataFrame(rows)


__all__ = ["zone_fares", "incremental_by_flight_day", "net_impact", "break_even",
           "sensitivity_grid", "sensitivity_pivot", "rate_variant_table", "zone_index"]

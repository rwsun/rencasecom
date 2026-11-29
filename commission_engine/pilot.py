"""Pilot / test design: pilot vs control routes, KPIs, sample size and duration."""

from __future__ import annotations

from statistics import NormalDist
from typing import Any

import numpy as np
import pandas as pd

from .config import EngineConfig

KPI_COLUMNS = {
    "comm_tickets": "commissionable tickets per flight-day",
    "lf": "load factor",
    "commission": "commission cost per flight-day",
    "net_revenue": "revenue net of commission per flight-day",
}


def assign_pilot(compared: pd.DataFrame, config: EngineConfig,
                 flights: list[str] | None = None) -> pd.DataFrame:
    """Assign flights (routes) to pilot or control.

    Flights are ranked by average LF and cut into blocks; within each block
    one flight is randomly chosen (seeded) for the minority group. This keeps
    the groups balanced on LF. Pass ``flights`` to force a pilot list instead.

    Returns:
        One row per flight: flight_number, avg_lf, avg_comm_tickets, flight_days, group.
    """
    f = compared.groupby("flight_number").agg(
        avg_lf=("lf", "mean"), avg_comm_tickets=("comm_tickets", "mean"),
        flight_days=("lf", "size")).reset_index()
    if flights is not None:
        pilot = {str(x) for x in flights}
        f["group"] = np.where(f["flight_number"].isin(pilot), "pilot", "control")
        return f
    share = config.pilot.pilot_share
    minority, majority = ("pilot", "control") if share <= 0.5 else ("control", "pilot")
    block = max(2, int(round(1 / min(share, 1 - share))))
    rng = np.random.default_rng(config.pilot.seed)
    f = f.sort_values("avg_lf").reset_index(drop=True)
    groups = np.array([majority] * len(f), dtype=object)
    for start in range(0, len(f), block):
        idx = np.arange(start, min(start + block, len(f)))
        if len(idx) == block or rng.random() < len(idx) / block:
            groups[rng.choice(idx)] = minority
    f["group"] = groups
    return f


def pilot_kpis(compared: pd.DataFrame, assignment: pd.DataFrame) -> pd.DataFrame:
    """Baseline KPIs per group with the planned commission model applied.

    Pilot flights are costed under the tiered model, control under flat 3%.
    Also returns the relative pilot-vs-control gap as a balance check.
    """
    d = compared.merge(assignment[["flight_number", "group"]], on="flight_number")
    d["commission"] = np.where(d["group"] == "pilot", d["commission_tiered"], d["commission_flat3"])
    d["net_revenue"] = d["total_revenue"] - d["commission"]
    g = d.groupby("group").agg(
        flights=("flight_number", "nunique"), flight_days=("flight_number", "size"),
        comm_tickets_per_fd=("comm_tickets", "mean"), avg_lf=("lf", "mean"),
        total_commission=("commission", "sum"), commission_per_fd=("commission", "mean"),
        net_revenue=("net_revenue", "sum"), net_revenue_per_fd=("net_revenue", "mean"))
    if {"pilot", "control"} <= set(g.index):
        gap = (g.loc["pilot"] - g.loc["control"]) / g.loc["control"].replace(0, np.nan)
        gap.name = "pilot_vs_control_gap"
        g = pd.concat([g, gap.to_frame().T])
    return g.reset_index().rename(columns={"index": "group"})


def sample_size(compared: pd.DataFrame, config: EngineConfig,
                kpis: list[str] | None = None) -> pd.DataFrame:
    """Flight-days per group and pilot duration to detect a relative change of ``pilot.mde``.

    Two-sample comparison of means at flight-day level:
    ``n = 2 (z_{1-a/2} + z_{power})^2 sigma^2 / (mde x mean)^2``.
    Duration = n / flight-days per week per group (from the data's date span).
    Ignores clustering by flight and seasonality, so treat as a lower bound.
    """
    p = config.pilot
    z = NormalDist().inv_cdf(1 - p.alpha / 2) + NormalDist().inv_cdf(p.power)
    d = compared.copy()
    d["commission"] = d["commission_tiered"]
    d["net_revenue"] = d["total_revenue"] - d["commission_tiered"]
    span_days = (d["travel_date"].max() - d["travel_date"].min()).days + 1 if len(d) else 0
    weeks = max(span_days / 7, 1 / 7)
    fd_per_week = len(d) / weeks if len(d) else 0.0
    smaller_share = min(p.pilot_share, 1 - p.pilot_share)
    rows = []
    for k in kpis or list(KPI_COLUMNS):
        mu, sd = float(d[k].mean()), float(d[k].std(ddof=1)) if len(d) > 1 else 0.0
        delta = p.mde * mu
        n = int(np.ceil(2 * z**2 * sd**2 / delta**2)) if delta else None
        per_week = fd_per_week * smaller_share
        rows.append({
            "kpi": k, "description": KPI_COLUMNS.get(k, k), "mean": mu, "std": sd,
            "cv": sd / mu if mu else np.nan, "mde_relative": p.mde,
            "flight_days_per_group": n,
            "flight_days_per_week_per_group": per_week,
            "weeks_required": (n / per_week) if (n and per_week) else None,
            "primary": k == p.primary_kpi,
        })
    return pd.DataFrame(rows)


def pilot_design(compared: pd.DataFrame, config: EngineConfig,
                 flights: list[str] | None = None) -> dict[str, Any]:
    """Assignment, baseline KPIs and sample size in one call."""
    a = assign_pilot(compared, config, flights)
    return {"assignment": a, "kpis": pilot_kpis(compared, a), "sample_size": sample_size(compared, config)}

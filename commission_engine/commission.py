"""Commission calculation under the current (flat) and tiered models.

Only commissionable revenue earns commission; non-commissionable tickets are
never touched. All functions are pure and work on DataFrames.
"""

from __future__ import annotations

from typing import Literal

import pandas as pd

from .classify import FD_KEYS
from .config import EngineConfig
from .data import COMMISSIONABLE

Model = Literal["flat3", "tiered"]


def compute_commission(fd: pd.DataFrame, config: EngineConfig, model: Model = "tiered") -> pd.DataFrame:
    """Add a ``commission_<model>`` column to a classified flight-day table.

    Args:
        fd: Output of :func:`commission_engine.classify.classify_flights`
            (needs ``comm_revenue``; ``rate_tiered`` for the tiered model).
        config: Engine configuration (``flat_rate`` for "flat3").
        model: "flat3" = current flat rate on commissionable revenue;
            "tiered" = load-factor-tiered rate on commissionable revenue.
    """
    out = fd.copy()
    if model == "flat3":
        out["commission_flat3"] = out["comm_revenue"] * config.flat_rate
    elif model == "tiered":
        if "rate_tiered" not in out:
            raise ValueError("flight-days must be classified before computing tiered commission")
        out["commission_tiered"] = out["comm_revenue"] * out["rate_tiered"]
    else:
        raise ValueError(f"unknown model {model!r}")
    return out


def compare_models(fd: pd.DataFrame, config: EngineConfig) -> pd.DataFrame:
    """Per-flight-day comparison of current vs tiered commission on existing bookings.

    Returns the classified table plus commission_flat3, commission_tiered,
    commission_delta (tiered - flat) and effective rates.
    """
    out = compute_commission(compute_commission(fd, config, "flat3"), config, "tiered")
    out["commission_delta"] = out["commission_tiered"] - out["commission_flat3"]
    out["effective_rate_tiered"] = out["rate_tiered"].where(out["comm_revenue"] != 0, 0.0)
    return out


def row_level_commission(rows: pd.DataFrame, fd: pd.DataFrame, config: EngineConfig) -> pd.DataFrame:
    """Attach zone/rate to each clean row and compute both commissions per row.

    Non-commissionable rows get zero commission under both models. Used for
    aggregation by booking class; totals reconcile to the flight-day table.
    """
    z = fd[FD_KEYS + ["lf", "zone", "zone_rank", "rate_tiered", "day_of_week"]]
    out = rows.merge(z, on=FD_KEYS, how="left")
    is_comm = out["sale_type"] == COMMISSIONABLE
    out["comm_revenue"] = out["revenue"].where(is_comm, 0.0)
    out["comm_tickets"] = out["tickets"].where(is_comm, 0.0)
    out["commission_flat3"] = out["comm_revenue"] * config.flat_rate
    out["commission_tiered"] = out["comm_revenue"] * out["rate_tiered"]
    out["commission_delta"] = out["commission_tiered"] - out["commission_flat3"]
    return out


def aggregate(df: pd.DataFrame, by: str | list[str], zone_order: list[str] | None = None) -> pd.DataFrame:
    """Aggregate a compared flight-day (or row-level) table by any dimension(s).

    Returns tickets, revenue, commission under both models, delta, and
    effective rates. Flight-day counts are included when the input is the
    flight-day table.
    """
    by_l = [by] if isinstance(by, str) else list(by)
    agg: dict[str, tuple[str, str]] = {
        "comm_tickets": ("comm_tickets", "sum"),
        "comm_revenue": ("comm_revenue", "sum"),
        "commission_flat3": ("commission_flat3", "sum"),
        "commission_tiered": ("commission_tiered", "sum"),
    }
    if "total_tickets" in df:
        agg = {"flight_days": ("flight_number", "size"), "total_tickets": ("total_tickets", "sum"),
               "avg_lf": ("lf", "mean"), **agg}
    elif "tickets" in df:
        agg = {"tickets": ("tickets", "sum"), "revenue": ("revenue", "sum"), **agg}
    g = df.groupby(by_l, dropna=False).agg(**agg).reset_index()
    g["commission_delta"] = g["commission_tiered"] - g["commission_flat3"]
    rev = g["comm_revenue"].where(g["comm_revenue"] != 0)
    g["effective_rate_flat3"] = (g["commission_flat3"] / rev).fillna(0.0)
    g["effective_rate_tiered"] = (g["commission_tiered"] / rev).fillna(0.0)
    g["share_of_tiered_commission"] = g["commission_tiered"] / g["commission_tiered"].sum() \
        if g["commission_tiered"].sum() else 0.0
    if zone_order and by_l == ["zone"]:
        g["zone"] = pd.Categorical(g["zone"], categories=zone_order, ordered=True)
        g = g.sort_values("zone").reset_index(drop=True)
        g["zone"] = g["zone"].astype(str)
    if by_l == ["day_of_week"]:
        order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        g["_o"] = g["day_of_week"].map({d: i for i, d in enumerate(order)})
        g = g.sort_values("_o").drop(columns="_o").reset_index(drop=True)
    return g


def zone_summary(compared: pd.DataFrame, config: EngineConfig) -> pd.DataFrame:
    """Aggregate by zone, including zones with no flight-days, with a TOTAL row."""
    names = config.rate_table.zone_names
    g = aggregate(compared, "zone", zone_order=names)
    missing = [z for z in names if z not in set(g["zone"])]
    if missing:
        g = pd.concat([g, pd.DataFrame({"zone": missing})], ignore_index=True).fillna(0.0)
        g["zone"] = pd.Categorical(g["zone"], categories=names, ordered=True)
        g = g.sort_values("zone").reset_index(drop=True)
        g["zone"] = g["zone"].astype(str)
    g["nominal_rate"] = g["zone"].map({t.name: t.rate for t in config.rate_table.tiers})
    total = {
        "zone": "TOTAL",
        "flight_days": g["flight_days"].sum(),
        "total_tickets": g["total_tickets"].sum(),
        "avg_lf": compared["lf"].mean() if len(compared) else 0.0,
        "comm_tickets": g["comm_tickets"].sum(),
        "comm_revenue": g["comm_revenue"].sum(),
        "commission_flat3": g["commission_flat3"].sum(),
        "commission_tiered": g["commission_tiered"].sum(),
    }
    total["commission_delta"] = total["commission_tiered"] - total["commission_flat3"]
    rev = total["comm_revenue"] or float("nan")
    total["effective_rate_flat3"] = total["commission_flat3"] / rev if total["comm_revenue"] else 0.0
    total["effective_rate_tiered"] = total["commission_tiered"] / rev if total["comm_revenue"] else 0.0
    total["share_of_tiered_commission"] = 1.0 if total["commission_tiered"] else 0.0
    g = pd.concat([g, pd.DataFrame([total])], ignore_index=True)
    g["flight_days"] = g["flight_days"].astype(int)
    return g

"""Flight-day aggregation and zone classification.

Load factor is computed on ALL tickets for a flight-day (every booking class,
commissionable and non-commissionable) divided by capacity.
"""

from __future__ import annotations

import pandas as pd

from .config import EngineConfig, RateTable
from .data import COMMISSIONABLE, NON_COMMISSIONABLE
from .rates import apply_hysteresis, rate_for, zone_for, zone_index

FD_KEYS = ["flight_number", "travel_date"]


class MissingInputError(ValueError):
    """Raised when a zone mode needs an input table that was not supplied."""


def build_flight_days(rows: pd.DataFrame, capacity: int) -> pd.DataFrame:
    """Aggregate clean rows to one row per flight-day.

    Returns columns: flight_number, travel_date, day_of_week, total_tickets,
    total_revenue, comm_tickets, comm_revenue, noncomm_tickets, noncomm_revenue,
    lf, available_seats.
    """
    rows = rows.astype({"tickets": float, "revenue": float})
    piv = rows.pivot_table(index=FD_KEYS, columns="sale_type", values=["tickets", "revenue"],
                           aggfunc="sum", fill_value=0.0)
    fd = pd.DataFrame(index=piv.index)
    for st, prefix in ((COMMISSIONABLE, "comm"), (NON_COMMISSIONABLE, "noncomm")):
        fd[f"{prefix}_tickets"] = piv["tickets"][st] if st in piv["tickets"] else 0.0
        fd[f"{prefix}_revenue"] = piv["revenue"][st] if st in piv["revenue"] else 0.0
    fd = fd.reset_index()
    fd["total_tickets"] = fd["comm_tickets"] + fd["noncomm_tickets"]
    fd["total_revenue"] = fd["comm_revenue"] + fd["noncomm_revenue"]
    fd["lf"] = fd["total_tickets"] / capacity
    fd["available_seats"] = (capacity - fd["total_tickets"]).clip(lower=0)
    fd["day_of_week"] = fd["travel_date"].dt.day_name()
    cols = ["flight_number", "travel_date", "day_of_week", "total_tickets", "total_revenue",
            "comm_tickets", "comm_revenue", "noncomm_tickets", "noncomm_revenue", "lf",
            "available_seats"]
    return fd[cols].sort_values(FD_KEYS).reset_index(drop=True)


def assign_zones(fd: pd.DataFrame, table: RateTable, lf_col: str = "lf_basis") -> pd.DataFrame:
    """Add ``zone``, ``zone_rank`` and ``rate_tiered`` from an LF column."""
    out = fd.copy()
    out["zone_rank"] = out[lf_col].map(lambda x: zone_index(x, table))
    out["zone"] = out[lf_col].map(lambda x: zone_for(x, table))
    out["rate_tiered"] = out[lf_col].map(lambda x: rate_for(x, table))
    return out


def classify_flights(
    fd: pd.DataFrame,
    config: EngineConfig,
    rate_table: RateTable | None = None,
    forecast: pd.DataFrame | None = None,
    peaks: pd.DataFrame | None = None,
    lf_history: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    """Assign each flight-day a zone and tiered rate according to the zone mode.

    Modes (``config.zone_mode.mode``):
      * ``final``: zone from final LF. With the sample data this is the only
        option, and is a proxy for LF at the time of booking.
      * ``forecast``: zone from forecast LF locked ``forecast_lock_days`` before
        departure. Needs ``forecast`` (flight_number, travel_date, forecast_lf).
      * ``historical_peak``: as ``final`` (or ``forecast`` if supplied), but
        flights whose historical peak LF > threshold start in the top tier.
        Needs ``peaks`` (flight_number, peak_lf).

    Hysteresis (``settlement.hysteresis_points`` > 0) is applied when
    ``lf_history`` (flight_number, travel_date, as_of, lf) is supplied: the
    zone is the end state of the hysteresis path over the history followed by
    the basis LF. Without history it has no effect (noted in the output).

    Args:
        fd: Output of :func:`build_flight_days`.
        config: Engine configuration.
        rate_table: Override ``config.rate_table`` (used for variants).
        forecast, peaks, lf_history: Optional inputs, see above.

    Returns:
        (flight-day DataFrame with added lf_basis, basis_source, peak_override,
        zone, zone_rank, rate_tiered; list of notes/warnings)
    """
    table = rate_table or config.rate_table
    zm = config.zone_mode
    notes: list[str] = []
    out = fd.copy()
    out["lf_basis"] = out["lf"]
    out["basis_source"] = "final_lf"
    out["peak_override"] = False

    def _missing(what: str) -> None:
        msg = f"zone mode '{zm.mode}' needs a {what} table, which was not supplied"
        if not zm.fallback_to_final_if_missing:
            raise MissingInputError(msg)
        notes.append(msg + "; fell back to final LF.")

    use_forecast = zm.mode == "forecast" or (zm.mode == "historical_peak" and forecast is not None)
    if use_forecast:
        if forecast is None:
            _missing("forecast")
        else:
            f = forecast[["flight_number", "travel_date", "forecast_lf"]].copy()
            f["flight_number"] = f["flight_number"].astype(str)
            out = out.merge(f, on=FD_KEYS, how="left")
            has = out["forecast_lf"].notna()
            out.loc[has, "lf_basis"] = out.loc[has, "forecast_lf"]
            out.loc[has, "basis_source"] = f"forecast_lf_D-{zm.forecast_lock_days}"
            if (~has).any():
                notes.append(f"{int((~has).sum())} flight-days had no forecast LF; used final LF.")
            out = out.drop(columns="forecast_lf")

    out = assign_zones(out, table)

    hband = config.settlement.hysteresis_points
    if hband > 0:
        if lf_history is None:
            notes.append("Hysteresis is configured but no LF history was supplied; "
                         "with a single LF snapshot it has no effect.")
        else:
            h = lf_history.copy()
            h["flight_number"] = h["flight_number"].astype(str)
            h = h.sort_values("as_of")
            groups = {k: g["lf"].tolist() for k, g in h.groupby(FD_KEYS)}
            zones = []
            for _, r in out.iterrows():
                seq = groups.get((r["flight_number"], r["travel_date"]), []) + [r["lf_basis"]]
                zones.append(apply_hysteresis(seq, table, hband)[-1])
            out["zone"] = zones
            out["zone_rank"] = out["zone"].map(table.zone_names.index)
            if table.kind == "tiers":
                rates = {t.name: t.rate for t in table.tiers}
                out["rate_tiered"] = out["zone"].map(rates)

    if zm.mode == "historical_peak":
        if peaks is None:
            _missing("historical peak LF")
        else:
            p = peaks[["flight_number", "peak_lf"]].copy()
            p["flight_number"] = p["flight_number"].astype(str)
            out = out.merge(p, on="flight_number", how="left")
            hit = out["peak_lf"].round(9) > round(zm.historical_peak_threshold, 9)
            top = table.tiers[-1]
            out.loc[hit, ["zone", "zone_rank", "rate_tiered"]] = [top.name, len(table.tiers) - 1, top.rate]
            out["peak_override"] = hit.fillna(False).astype(bool)
            out = out.drop(columns="peak_lf")

    if zm.mode == "final" or out["basis_source"].eq("final_lf").all():
        notes.append("Sample data only contains final LF, so zones use final LF as a proxy "
                     "for LF at the time of booking.")
    out["zone_rank"] = out["zone_rank"].astype(int)
    return out, notes

"""Orchestration: run the full analysis and package results for a frontend.

``run_analysis`` is the single entry point most callers need. It takes clean
rows (or a file via ``analyse_file``) and returns an :class:`AnalysisResult`
holding tidy DataFrames, a JSON-safe summary and the assumptions list.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, BinaryIO

import numpy as np
import pandas as pd

from .agency import archetype_impact, behaviour_risks, cliff_effects
from .classify import build_flight_days, classify_flights
from .commission import aggregate, compare_models, row_level_commission, zone_summary
from .config import EngineConfig, load_config
from .data import DataQualityReport
from .financials import break_even, net_impact, rate_variant_table, sensitivity_grid, sensitivity_pivot
from .io import load_data
from .pilot import pilot_design


@dataclass
class AnalysisResult:
    """Everything the engine produces.

    Attributes:
        summary: JSON-safe headline numbers (see :func:`build_summary`).
        tables: Tidy DataFrames keyed by name (see README for the list).
        assumptions: Every default/assumption used, as readable strings.
        notes: Warnings raised during the run (e.g. final-LF proxy).
        quality: Data quality report (None when rows were passed in pre-cleaned).
        config: The configuration used.
    """

    summary: dict[str, Any]
    tables: dict[str, pd.DataFrame]
    assumptions: list[str]
    notes: list[str]
    quality: DataQualityReport | None
    config: EngineConfig
    extras: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, include_tables: bool = False) -> dict[str, Any]:
        """JSON-serialisable view. Tables are included as lists of records on request."""
        d: dict[str, Any] = {
            "summary": self.summary,
            "assumptions": self.assumptions,
            "notes": self.notes,
            "data_quality": self.quality.to_dict() if self.quality else None,
            "config": self.config.model_dump(),
            "tables_available": sorted(self.tables),
        }
        if include_tables:
            d["tables"] = {k: df_to_records(v) for k, v in self.tables.items()}
        return to_jsonable(d)


def to_jsonable(obj: Any) -> Any:
    """Recursively convert numpy/pandas scalars, NaN and dates into JSON-safe values."""
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(obj, (pd.Timestamp, datetime, date)):
        return obj.isoformat()[:10]
    if obj is pd.NA or obj is pd.NaT:
        return None
    return obj


def df_to_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    """DataFrame -> JSON-safe list of dicts (index kept if it is meaningful)."""
    d = df.reset_index() if not isinstance(df.index, pd.RangeIndex) else df
    d = d.copy()
    d.columns = [str(c) for c in d.columns]
    return to_jsonable(d.to_dict(orient="records"))


def build_assumptions(config: EngineConfig) -> list[str]:
    """Readable list of every default/assumption in the configuration."""
    rt = config.rate_table
    fin, st, zm, ag, pl, sens = (config.financials, config.settlement, config.zone_mode,
                                 config.agency, config.pilot, config.sensitivity)
    tiers = "; ".join(
        f"{t.name}: LF >= {t.min_lf:.0%}" + (f" and < {rt.tiers[i + 1].min_lf:.0%}" if i + 1 < len(rt.tiers) else "")
        + f" -> {t.rate:.2%}" for i, t in enumerate(rt.tiers))
    fares = (", ".join(f"{k} ${v:,.2f}" for k, v in fin.fare_by_zone.items()) if fin.fare_by_zone
             else "average commissionable fare in each zone (from the data)")
    return [
        f"Capacity: {config.capacity} seats per flight. LF = all tickets on the flight-day "
        f"(every booking class, commissionable and non-commissionable) / {config.capacity}.",
        f"Current model: flat {config.flat_rate:.1%} on commissionable revenue only.",
        f"Rate table '{rt.name}' ({rt.kind}): {tiers}. Lower bounds are inclusive "
        "(exactly 70% = AMBER, exactly 80% = RED).",
        "Only commissionable tickets earn commission; non-commissionable tickets are never touched.",
        f"Zone mode: {zm.mode}. The sample data only has final LF, so final-LF mode is a proxy for "
        f"LF at the time of booking. Forecast lock: D-{zm.forecast_lock_days}. Historical-peak "
        f"override threshold: peak LF > {zm.historical_peak_threshold:.0%} starts in {rt.tiers[-1].name}.",
        f"Settlement: zone locked at {st.zone_lock.replace('_', ' ')}; commission locks at "
        f"{st.commission_lock}; hysteresis +/-{st.hysteresis_points * 100:.0f} LF points "
        "(needs LF history to have any effect).",
        "Uplift by zone (incremental commissionable tickets as % of existing commissionable tickets): "
        + ", ".join(f"{k} {v:.0%}" for k, v in fin.uplift_by_zone.items())
        + (". Capped at available seats." if fin.cap_uplift_at_available_seats else ". Not capped."),
        f"Incremental ticket fare: {fares}.",
        f"Variable cost per incremental passenger: ${fin.variable_cost_per_pax:,.2f}.",
        f"Cannibalisation share: {fin.cannibalisation_share:.0%}. Displaced tickets earn tiered commission "
        "but bring no new revenue or variable cost; the commission they would have earned on their "
        "original flight is not credited back.",
        "Incremental tickets do not change a flight's zone." if not fin.reclassify_after_uplift
        else "Incremental tickets are added to LF and flights are re-zoned.",
        "Zero behaviour change baseline: existing bookings are re-priced under the tiered model with no "
        "volume response.",
        "Cost test: commission per incremental ticket (rate x fare) < (1 - cannibalisation) x "
        "(fare - variable cost). Fully-loaded variant also spreads the change in commission on "
        "existing bookings over incremental tickets.",
        "Break-even (b): primary = incremental tickets needed for total commission / commissionable "
        "revenue to return to the flat rate; secondary = incremental net fare (ex variable cost) "
        "covering the extra commission. Zone mix of incremental tickets follows the uplift settings.",
        f"Sensitivity: uplift {sens.uplift_levels} x cannibalisation {sens.cannibalisation_levels}; "
        f"uplift mode '{sens.uplift_mode}'"
        + (" (level = GREEN uplift, other zones keep their ratio to GREEN)." if sens.uplift_mode == "scale_profile"
           else " (same uplift in every zone)."),
        "Agency archetypes (share of commissionable revenue by zone): "
        + "; ".join(f"{k} = {'data mix' if v == 'actual' else ', '.join(f'{z} {s:.0%}' for z, s in v.items())}"
                    for k, v in ag.archetypes.items())
        + f"; each with ${ag.annual_commissionable_revenue:,.0f} commissionable revenue.",
        f"Cliff window +/-{ag.cliff_window_points * 100:.0f} LF points; bunching window "
        f"+/-{ag.bunching_window_points * 100:.0f} points, flag if below/above > {ag.bunching_ratio_flag}.",
        f"Pilot: {pl.pilot_share:.0%} of flights, LF-matched blocks, seed {pl.seed}; alpha {pl.alpha}, "
        f"power {pl.power}, MDE {pl.mde:.0%} relative, primary KPI {pl.primary_kpi}. Sample size ignores "
        "clustering by flight and seasonality (lower bound).",
        "Data cleaning: exact duplicate rows dropped; rows sharing a key with different values summed; "
        "rows missing key fields or numeric values dropped; negative values kept and flagged.",
    ]


def build_summary(compared: pd.DataFrame, zones: pd.DataFrame, impact_totals: dict[str, Any],
                  be: dict[str, Any], archetypes: pd.DataFrame, config: EngineConfig) -> dict[str, Any]:
    """Headline numbers for the results summary."""
    flat = float(compared["commission_flat3"].sum())
    tiered = float(compared["commission_tiered"].sum())
    counts = compared["zone"].value_counts().reindex(config.rate_table.zone_names).fillna(0).astype(int)
    return to_jsonable({
        "flight_days": int(len(compared)),
        "flights": int(compared["flight_number"].nunique()),
        "date_range": [compared["travel_date"].min(), compared["travel_date"].max()],
        "zone_mode": config.zone_mode.mode,
        "zone_basis_note": "Sample data has final LF only; final LF is a proxy for LF at booking."
        if config.zone_mode.mode == "final" else None,
        "zone_counts": counts.to_dict(),
        "totals": {
            "tickets": float(compared["total_tickets"].sum()),
            "commissionable_tickets": float(compared["comm_tickets"].sum()),
            "commissionable_share_of_tickets": float(compared["comm_tickets"].sum() / compared["total_tickets"].sum())
            if compared["total_tickets"].sum() else None,
            "revenue": float(compared["total_revenue"].sum()),
            "commissionable_revenue": float(compared["comm_revenue"].sum()),
        },
        "existing_bookings": {
            "commission_flat3": flat,
            "commission_tiered": tiered,
            "change": tiered - flat,
            "change_pct": (tiered - flat) / flat if flat else None,
            "by_zone": zones.set_index("zone")[["flight_days", "comm_revenue", "commission_flat3",
                                                "commission_tiered", "commission_delta"]].to_dict(orient="index"),
        },
        "net_impact": {k: impact_totals[k] for k in (
            "inc_tickets", "true_inc_tickets", "inc_revenue", "inc_commission", "inc_variable_cost",
            "delta_existing", "net_impact", "total_commission_new", "commission_per_inc_ticket",
            "net_marginal_revenue_per_ticket", "cost_test_pass", "fully_loaded_commission_per_inc_ticket",
            "fully_loaded_pass")},
        "break_even": be,
        "agency_archetypes": archetypes.set_index("archetype")[["change", "change_pct_of_earnings", "outcome"]]
        .to_dict(orient="index"),
    })


def run_analysis(
    rows: pd.DataFrame,
    config: EngineConfig | None = None,
    forecast: pd.DataFrame | None = None,
    peaks: pd.DataFrame | None = None,
    lf_history: pd.DataFrame | None = None,
    quality: DataQualityReport | None = None,
    pilot_flights: list[str] | None = None,
) -> AnalysisResult:
    """Run every analysis on clean rows.

    Args:
        rows: Clean row-level data (from :func:`commission_engine.io.load_data`
            or :func:`commission_engine.data.validate_and_clean`).
        config: Engine configuration (default: ``config/default.yaml``).
        forecast: Optional forecast-LF table for zone mode "forecast".
        peaks: Optional historical-peak table for zone mode "historical_peak".
        lf_history: Optional LF snapshots for hysteresis.
        quality: Data quality report to attach to the result.
        pilot_flights: Force a pilot flight list instead of random assignment.

    Returns:
        :class:`AnalysisResult`.
    """
    config = config or load_config()
    fd_base = build_flight_days(rows, config.capacity)
    classified, notes = classify_flights(fd_base, config, None, forecast, peaks, lf_history)
    compared = compare_models(classified, config)
    rows_c = row_level_commission(rows, compared, config)
    zones = zone_summary(compared, config)
    impact_zone, impact_tot = net_impact(compared, config)
    be, be_curve = break_even(compared, config)
    grid = sensitivity_grid(compared, config)
    variants = rate_variant_table(fd_base, config, None, forecast, peaks, lf_history)
    arche = archetype_impact(compared, config)
    cliffs = cliff_effects(compared, config)
    risks = behaviour_risks(compared, config)
    pilot = pilot_design(compared, config, pilot_flights)

    tables = {
        "flight_days": compared,
        "by_zone": zones,
        "by_flight": aggregate(compared, "flight_number"),
        "by_day_of_week": aggregate(compared, "day_of_week"),
        "by_booking_class": aggregate(rows_c, "booking_class"),
        "net_impact_by_zone": impact_zone,
        "break_even_curve": be_curve,
        "sensitivity_grid": grid,
        "sensitivity_net_impact": sensitivity_pivot(grid, "net_impact"),
        "sensitivity_total_commission": sensitivity_pivot(grid, "total_commission_new"),
        "rate_variants": variants,
        "agency_archetypes": arche,
        "cliff_effects": cliffs,
        "behaviour_risks": risks,
        "pilot_assignment": pilot["assignment"],
        "pilot_kpis": pilot["kpis"],
        "pilot_sample_size": pilot["sample_size"],
    }
    summary = build_summary(compared, zones, impact_tot, be, arche, config)
    if quality is not None:
        summary["data_quality_ok"] = quality.ok
    return AnalysisResult(summary=summary, tables=tables, assumptions=build_assumptions(config),
                          notes=notes, quality=quality, config=config)


def analyse_file(source: str | Path | BinaryIO | bytes, config: EngineConfig | None = None,
                 sheet: str = "TKT DATA", filename: str | None = None, **kwargs: Any) -> AnalysisResult:
    """Load, validate and analyse a file in one call (kwargs go to :func:`run_analysis`)."""
    config = config or load_config()
    rows, quality = load_data(source, sheet=sheet, capacity=config.capacity, filename=filename)
    return run_analysis(rows, config, quality=quality, **kwargs)

"""Green / Amber / Red load-factor-tiered travel agency commission engine.

Typical use::

    from commission_engine import load_config, load_data, run_analysis
    cfg = load_config()                       # config/default.yaml
    rows, quality = load_data("tickets.xlsx")
    result = run_analysis(rows, cfg, quality=quality)
    result.summary["existing_bookings"]

Lower-level building blocks (pure functions on DataFrames) are re-exported
below; see README.md for signatures.
"""

from .agency import archetype_impact, behaviour_risks, cliff_effects
from .classify import MissingInputError, build_flight_days, classify_flights
from .commission import aggregate, compare_models, compute_commission, row_level_commission, zone_summary
from .config import EngineConfig, RateTable, Tier, load_config, with_overrides
from .data import DataQualityReport, SchemaError, validate_and_clean
from .engine import AnalysisResult, analyse_file, build_assumptions, run_analysis
from .financials import break_even, net_impact, rate_variant_table, sensitivity_grid, sensitivity_pivot
from .io import load_data, load_forecast, load_peaks
from .pilot import assign_pilot, pilot_design, pilot_kpis, sample_size
from .rates import apply_hysteresis, rate_for, zone_for

__all__ = [
    "AnalysisResult", "DataQualityReport", "EngineConfig", "MissingInputError", "RateTable", "SchemaError",
    "Tier", "aggregate", "analyse_file", "apply_hysteresis", "archetype_impact", "assign_pilot",
    "behaviour_risks", "break_even", "build_assumptions", "build_flight_days", "classify_flights",
    "cliff_effects", "compare_models", "compute_commission", "load_config", "load_data", "load_forecast",
    "load_peaks", "net_impact", "pilot_design", "pilot_kpis", "rate_for", "rate_variant_table",
    "row_level_commission", "run_analysis", "sample_size", "sensitivity_grid", "sensitivity_pivot",
    "validate_and_clean", "with_overrides", "zone_for", "zone_summary",
]

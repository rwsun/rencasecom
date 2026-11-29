"""Configuration model for the commission engine.

All business assumptions (capacity, rates, tier boundaries, uplift, costs,
settlement rules, pilot parameters) live in one validated :class:`EngineConfig`
object. It can be built from defaults, a YAML/JSON file, or a dict (e.g. a
request body from a frontend), and merged with partial overrides.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "default.yaml"


class Tier(BaseModel):
    """One rate tier. ``min_lf`` is an inclusive lower bound on load factor."""

    name: str
    min_lf: float = Field(ge=0.0)
    rate: float = Field(ge=0.0, le=1.0)


class RateTable(BaseModel):
    """A swappable rate schedule.

    ``kind="tiers"``: step function, rate of the tier whose ``min_lf`` is the
    highest one <= LF. ``kind="sliding"``: rate linearly interpolated over
    ``points`` ([lf, rate] pairs); ``tiers`` still name the reporting zones.
    """

    name: str = "custom"
    kind: Literal["tiers", "sliding"] = "tiers"
    tiers: list[Tier]
    points: list[tuple[float, float]] | None = None

    @field_validator("tiers")
    @classmethod
    def _sort_tiers(cls, v: list[Tier]) -> list[Tier]:
        if not v:
            raise ValueError("rate table needs at least one tier")
        v = sorted(v, key=lambda t: t.min_lf)
        if v[0].min_lf != 0.0:
            raise ValueError("first tier must start at min_lf = 0")
        names = [t.name for t in v]
        if len(set(names)) != len(names):
            raise ValueError("tier names must be unique")
        if len({t.min_lf for t in v}) != len(v):
            raise ValueError("tier min_lf values must be unique")
        return v

    @model_validator(mode="after")
    def _check_points(self) -> "RateTable":
        if self.kind == "sliding":
            if not self.points or len(self.points) < 2:
                raise ValueError("sliding rate table needs >= 2 points")
            self.points = sorted((float(a), float(b)) for a, b in self.points)
        return self

    @property
    def zone_names(self) -> list[str]:
        """Zone names ordered from lowest to highest LF."""
        return [t.name for t in self.tiers]

    @property
    def boundaries(self) -> list[float]:
        """Interior tier boundaries (e.g. [0.70, 0.80])."""
        return [t.min_lf for t in self.tiers[1:]]


class ZoneMode(BaseModel):
    mode: Literal["final", "forecast", "historical_peak"] = "final"
    forecast_lock_days: int = 21
    historical_peak_threshold: float = 0.85
    fallback_to_final_if_missing: bool = False


class Settlement(BaseModel):
    zone_lock: Literal["forecast_date", "daily"] = "forecast_date"
    commission_lock: Literal["issuance", "hold"] = "issuance"
    hysteresis_points: float = Field(default=0.0, ge=0.0, le=0.2)


class Financials(BaseModel):
    uplift_by_zone: dict[str, float] = {"GREEN": 0.20, "AMBER": 0.05, "RED": 0.0}
    fare_by_zone: dict[str, float] | None = None
    variable_cost_per_pax: float = 60.0
    cannibalisation_share: float = Field(default=0.0, ge=0.0, le=1.0)
    cap_uplift_at_available_seats: bool = True
    reclassify_after_uplift: bool = False


class Sensitivity(BaseModel):
    uplift_levels: list[float] = [0.0, 0.05, 0.10, 0.20, 0.30]
    cannibalisation_levels: list[float] = [0.0, 0.25, 0.50]
    uplift_mode: Literal["scale_profile", "uniform"] = "scale_profile"
    rate_variants: list[RateTable] = []


class Agency(BaseModel):
    annual_commissionable_revenue: float = 100_000.0
    archetypes: dict[str, dict[str, float] | Literal["actual"]] = {
        "green_focused": {"GREEN": 0.80, "AMBER": 0.15, "RED": 0.05},
        "red_focused": {"GREEN": 0.05, "AMBER": 0.15, "RED": 0.80},
        "mixed": "actual",
    }
    cliff_window_points: float = 0.05
    bunching_window_points: float = 0.02
    bunching_ratio_flag: float = 1.5


class Pilot(BaseModel):
    pilot_share: float = Field(default=0.5, gt=0.0, lt=1.0)
    seed: int = 42
    alpha: float = 0.05
    power: float = 0.80
    mde: float = 0.10
    primary_kpi: str = "comm_tickets"


class EngineConfig(BaseModel):
    """Root configuration object. See ``config/default.yaml`` for documentation."""

    capacity: int = Field(default=250, gt=0)
    flat_rate: float = Field(default=0.03, ge=0.0, le=1.0)
    rate_table: RateTable
    zone_mode: ZoneMode = ZoneMode()
    settlement: Settlement = Settlement()
    financials: Financials = Financials()
    sensitivity: Sensitivity = Sensitivity()
    agency: Agency = Agency()
    pilot: Pilot = Pilot()


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(
    path: str | Path | None = None, overrides: dict[str, Any] | None = None
) -> EngineConfig:
    """Load a config from YAML/JSON (default: ``config/default.yaml``).

    Args:
        path: YAML or JSON file. ``None`` uses the packaged default.
        overrides: Partial nested dict deep-merged on top (e.g. from an API call).
            Lists (such as ``rate_table.tiers``) are replaced, not merged.

    Returns:
        A validated :class:`EngineConfig`.
    """
    p = Path(path) if path else DEFAULT_CONFIG_PATH
    text = p.read_text()
    raw = json.loads(text) if p.suffix.lower() == ".json" else yaml.safe_load(text)
    if overrides:
        raw = _deep_merge(raw, overrides)
    return EngineConfig.model_validate(raw)


def with_overrides(config: EngineConfig, overrides: dict[str, Any]) -> EngineConfig:
    """Return a new config with a partial nested dict deep-merged in."""
    return EngineConfig.model_validate(_deep_merge(config.model_dump(), overrides))

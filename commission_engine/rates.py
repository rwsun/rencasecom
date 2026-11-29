"""Rate-table lookups: LF -> zone and LF -> commission rate.

Boundary convention: a tier's ``min_lf`` is inclusive, so with the default
table LF = 0.70 is AMBER and LF = 0.80 is RED. LF values are rounded to 9
decimals before comparison so 175/250 compares equal to 0.70 exactly.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from .config import RateTable

_PRECISION = 9


def _r(x: float) -> float:
    return round(float(x), _PRECISION)


def zone_index(lf: float, table: RateTable) -> int:
    """Index (0 = lowest LF tier) of the tier containing ``lf``."""
    lf_r = _r(lf)
    idx = 0
    for i, t in enumerate(table.tiers):
        if lf_r >= _r(t.min_lf):
            idx = i
    return idx


def zone_for(lf: float, table: RateTable) -> str:
    """Zone name for a load factor."""
    return table.tiers[zone_index(lf, table)].name


def rate_for(lf: float, table: RateTable) -> float:
    """Commission rate for a load factor (step for tiers, interpolated for sliding)."""
    if table.kind == "sliding":
        xs, ys = zip(*table.points)  # type: ignore[arg-type]
        return float(np.interp(_r(lf), xs, ys))
    return table.tiers[zone_index(lf, table)].rate


def zone_rate(zone: str, table: RateTable) -> float:
    """Nominal rate of a named tier."""
    for t in table.tiers:
        if t.name == zone:
            return t.rate
    raise KeyError(f"zone {zone!r} not in rate table {table.name!r}")


def apply_hysteresis(lf_sequence: Sequence[float], table: RateTable, band: float,
                     initial_zone: str | None = None) -> list[str]:
    """Zone path over a sequence of LF observations with a hysteresis band.

    A flight moves UP into tier k only once LF >= boundary_k + band, and moves
    DOWN out of tier k only once LF < boundary_k - band. Inside the band it
    keeps its previous zone, which damps flip-flopping and cliff effects.

    Args:
        lf_sequence: LF snapshots in time order (e.g. daily forecasts).
        table: Rate table defining the boundaries.
        band: Half-width of the band in LF units (0.02 = +/-2 points).
        initial_zone: Starting zone; default = plain zone of the first LF.

    Returns:
        The zone after each observation.
    """
    if not lf_sequence:
        return []
    mins = [_r(t.min_lf) for t in table.tiers]
    names = table.zone_names
    cur = names.index(initial_zone) if initial_zone else zone_index(lf_sequence[0], table)
    out: list[str] = []
    for lf in lf_sequence:
        x = _r(lf)
        while cur < len(mins) - 1 and x >= _r(mins[cur + 1] + band):
            cur += 1
        while cur > 0 and x < _r(mins[cur] - band):
            cur -= 1
        out.append(names[cur])
    return out

"""Agency perspective: archetype winners/losers, cliff effects, behaviour risks.

The data has no agency IDs, so agencies are represented as archetypes defined
by how their commissionable revenue is split across zones.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .config import EngineConfig


def effective_zone_rates(compared: pd.DataFrame, config: EngineConfig) -> dict[str, float]:
    """Effective tiered rate per zone (commission / commissionable revenue), nominal if no revenue."""
    out = {}
    for t in config.rate_table.tiers:
        d = compared[compared["zone"] == t.name]
        rev = d["comm_revenue"].sum()
        out[t.name] = float(d["commission_tiered"].sum() / rev) if rev else t.rate
    return out


def actual_zone_mix(compared: pd.DataFrame, config: EngineConfig) -> dict[str, float]:
    """Share of commissionable revenue by zone in the data."""
    rev = compared.groupby("zone")["comm_revenue"].sum().reindex(config.rate_table.zone_names).fillna(0.0)
    total = rev.sum()
    return (rev / total).to_dict() if total else {z: 0.0 for z in rev.index}


def archetype_impact(compared: pd.DataFrame, config: EngineConfig) -> pd.DataFrame:
    """Commission change per agency archetype, current flat vs tiered.

    Each archetype earns ``agency.annual_commissionable_revenue`` split by its
    zone mix ("actual" = the data's mix). Returns $ and % change in earnings
    and a winner/loser label.
    """
    rates = effective_zone_rates(compared, config)
    rev = config.agency.annual_commissionable_revenue
    rows = []
    for name, mix in config.agency.archetypes.items():
        m = actual_zone_mix(compared, config) if mix == "actual" else dict(mix)
        s = sum(m.values())
        m = {z: v / s for z, v in m.items()} if s else m
        flat = rev * config.flat_rate
        tiered = rev * sum(v * rates.get(z, 0.0) for z, v in m.items())
        change = tiered - flat
        rows.append({
            "archetype": name,
            "zone_mix": ", ".join(f"{z} {v:.0%}" for z, v in m.items()),
            "commissionable_revenue": rev,
            "commission_flat3": flat,
            "commission_tiered": tiered,
            "change": change,
            "change_pct_of_earnings": change / flat if flat else np.nan,
            "effective_rate_tiered": tiered / rev if rev else np.nan,
            "outcome": "winner" if change > 0.005 else ("loser" if change < -0.005 else "neutral"),
        })
    return pd.DataFrame(rows)


def cliff_effects(compared: pd.DataFrame, config: EngineConfig) -> pd.DataFrame:
    """Earnings discontinuity at each tier boundary.

    For each boundary b: rates either side, flight-days within
    ``agency.cliff_window_points`` below/above, and the agency commission lost
    on the whole flight when ONE extra ticket tips it from just below b to b
    (= flight commissionable revenue x rate drop), for the average flight in
    the window and the largest in the sample.
    """
    tiers = config.rate_table.tiers
    w = config.agency.cliff_window_points
    cap = config.capacity
    hb = config.settlement.hysteresis_points
    avg_rev_all = compared["comm_revenue"].mean() if len(compared) else 0.0
    rows = []
    for i in range(1, len(tiers)):
        b = tiers[i].min_lf
        lo, hi = tiers[i - 1], tiers[i]
        lfr = compared["lf_basis"].round(9)
        below = compared[(lfr >= round(b - w, 9)) & (lfr < round(b, 9))]
        above = compared[(lfr >= round(b, 9)) & (lfr < round(b + w, 9))]
        near = pd.concat([below, above])
        avg_rev = near["comm_revenue"].mean() if len(near) else avg_rev_all
        drop = lo.rate - hi.rate

        def _per_ticket(d: pd.DataFrame) -> float:
            t = d["comm_tickets"].sum()
            return float(d["commission_tiered"].sum() / t) if t else np.nan

        rows.append({
            "boundary": f"{lo.name}->{hi.name} at {b:.0%}",
            "boundary_lf": b,
            "boundary_tickets": int(np.ceil(round(b * cap, 9))),
            "rate_below": lo.rate,
            "rate_above": hi.rate,
            "rate_drop": drop,
            "flight_days_just_below": len(below),
            "flight_days_just_above": len(above),
            "avg_commission_per_flight_day_below": float(below["commission_tiered"].mean()) if len(below) else np.nan,
            "avg_commission_per_flight_day_above": float(above["commission_tiered"].mean()) if len(above) else np.nan,
            "commission_per_comm_ticket_below": _per_ticket(below),
            "commission_per_comm_ticket_above": _per_ticket(above),
            "avg_comm_revenue_near_boundary": avg_rev,
            "earnings_lost_by_tipping_ticket_avg_flight": avg_rev * drop,
            "earnings_lost_by_tipping_ticket_max_flight": float(compared["comm_revenue"].max() * drop)
            if len(compared) else 0.0,
            "hysteresis_band": hb,
            "note": (f"With +/-{hb:.0%} hysteresis the flight must reach {b + hb:.0%} to move up "
                     f"and fall below {b - hb:.0%} to move back" if hb else "No hysteresis configured"),
        })
    return pd.DataFrame(rows)


def behaviour_risks(compared: pd.DataFrame, config: EngineConfig,
                    steering_spread_flag: float = 0.02) -> pd.DataFrame:
    """Simple rule-based behaviour-risk checks.

    * Steering: $ incentive per ticket to sell a low-LF flight instead of a
      high-LF one, and the current share of commissionable tickets on low-LF
      flights (baseline to monitor).
    * Holding / ticket timing: flagged when settlement rules leave room for it
      (daily zone recomputation, commission locking at seat hold, final-LF basis).
    * Bunching: flight-days just below vs just above each boundary.
    """
    tiers = config.rate_table.tiers
    st = config.settlement
    rows: list[dict[str, Any]] = []
    fare = compared["comm_revenue"].sum() / compared["comm_tickets"].sum() \
        if compared["comm_tickets"].sum() else 0.0
    spread = tiers[0].rate - tiers[-1].rate
    low = compared["zone"] == tiers[0].name
    comm_share = compared.loc[low, "comm_tickets"].sum() / compared["comm_tickets"].sum() \
        if compared["comm_tickets"].sum() else 0.0
    all_share = compared.loc[low, "total_tickets"].sum() / compared["total_tickets"].sum() \
        if compared["total_tickets"].sum() else 0.0
    rows.append({
        "check": "steering",
        "metric": f"extra commission per ticket moved {tiers[-1].name}->{tiers[0].name}",
        "value": spread * fare,
        "flag": spread >= steering_spread_flag,
        "note": (f"Rate spread {spread:.1%} x avg commissionable fare ${fare:,.0f}. Baseline: "
                 f"{comm_share:.1%} of commissionable vs {all_share:.1%} of all tickets are on "
                 f"{tiers[0].name} flights; monitor this gap in the pilot. Steering to emptier "
                 "flights is the intended behaviour; the risk is displacement (cannibalisation)."),
    })
    timing_flag = st.zone_lock == "daily" or st.commission_lock == "hold"
    rows.append({
        "check": "holding_ticket_timing",
        "metric": "settlement rules",
        "value": f"zone_lock={st.zone_lock}, commission_lock={st.commission_lock}",
        "flag": timing_flag,
        "note": ("Daily recomputation or locking at hold lets agencies hold seats while a flight is "
                 "low-LF and issue later at the higher rate." if timing_flag else
                 "Zone locked at forecast date and commission locks at issuance: timing risk mitigated."),
    })
    if config.zone_mode.mode == "final":
        rows.append({
            "check": "final_lf_basis",
            "metric": "zone mode",
            "value": "final",
            "flag": True,
            "note": "Final LF is only known at departure, so agencies cannot know the rate when selling; "
                    "use forecast mode in production. Final LF is used here only because the sample "
                    "data has nothing else.",
        })
    bw = config.agency.bunching_window_points
    lfr = compared["lf_basis"].round(9)
    for t in tiers[1:]:
        b = t.min_lf
        nb = int(((lfr >= round(b - bw, 9)) & (lfr < round(b, 9))).sum())
        na = int(((lfr >= round(b, 9)) & (lfr < round(b + bw, 9))).sum())
        ratio = nb / na if na else (np.inf if nb else np.nan)
        rows.append({
            "check": f"bunching_at_{b:.0%}",
            "metric": f"flight-days in [{b - bw:.0%},{b:.0%}) vs [{b:.0%},{b + bw:.0%})",
            "value": f"{nb} vs {na}",
            "flag": bool(nb >= 3 and ratio > config.agency.bunching_ratio_flag),
            "note": "Pre-scheme baseline; re-run on pilot data. A rising below/above ratio suggests "
                    "agencies are managing volume to stay under the boundary.",
        })
    return pd.DataFrame(rows)

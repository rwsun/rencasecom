"""Deterministic synthetic ticket data for tests and demos.

Six flights x seven dates (42 flight-days). Totals span all zones and include
exact boundary cases: 175 tickets (LF 70.0%) and 200 tickets (LF 80.0%), plus
174 / 199 (just below), a flight-day with no commissionable rows, and one with
commissionable rows that sum to zero tickets.
"""

from __future__ import annotations

import pandas as pd

FLIGHTS = ["101", "202", "303", "404", "505", "606"]
DATES = pd.date_range("2026-03-02", periods=7, freq="D")  # Monday..Sunday
CLASS_FARES = {"Y": 300.0, "B": 200.0, "M": 120.0}
CLASS_SPLIT = {"Y": 0.2, "B": 0.3, "M": 0.5}

# total tickets per flight (row) x date (column)
TOTALS = [
    [100, 120, 140, 160, 174, 175, 180],   # 101: GREEN..AMBER, boundary at 70%
    [190, 199, 200, 210, 230, 250, 205],   # 202: AMBER..RED, boundary at 80%
    [60, 80, 90, 110, 130, 150, 168],      # 303: all GREEN
    [176, 185, 195, 198, 172, 179, 188],   # 404: mostly AMBER
    [220, 240, 245, 201, 215, 225, 235],   # 505: all RED
    [50, 70, 100, 130, 150, 160, 170],     # 606: GREEN
]
COMM_SHARE = 0.10
NO_COMM = ("303", 0)          # flight-day with only non-commissionable rows
ZERO_COMM = ("606", 0)        # commissionable rows with 0 tickets / $0


def make_rows() -> pd.DataFrame:
    """Raw rows using the spreadsheet's original column headers."""
    out = []
    for fi, f in enumerate(FLIGHTS):
        for di, d in enumerate(DATES):
            total = TOTALS[fi][di]
            comm_total = round(total * COMM_SHARE)
            if (f, di) in (NO_COMM, ZERO_COMM):
                comm_total = 0
            remaining_comm, remaining_non = comm_total, total - comm_total
            classes = list(CLASS_SPLIT)
            for ci, c in enumerate(classes):
                last = ci == len(classes) - 1
                ct = remaining_comm if last else round(comm_total * CLASS_SPLIT[c])
                nt = remaining_non if last else round((total - comm_total) * CLASS_SPLIT[c])
                remaining_comm -= ct
                remaining_non -= nt
                if not ((f, di) == NO_COMM):
                    out.append([f, d, c, "COMMISSIONABLE TICKETS", ct * CLASS_FARES[c], ct])
                out.append([f, d, c, "NON COMMISSIONABLE TICKETS", nt * CLASS_FARES[c] * 0.9, nt])
    return pd.DataFrame(out, columns=["Flight Number", "Travel Date", "Booking Class", "Sale Type",
                                      "$ Revenue", "# Tickets"])


if __name__ == "__main__":
    import sys

    path = sys.argv[1] if len(sys.argv) > 1 else "synthetic_tkt_data.xlsx"
    df = make_rows()
    if path.endswith(".csv"):
        df.to_csv(path, index=False)
    else:
        df.to_excel(path, sheet_name="TKT DATA", index=False)
    print(f"wrote {len(df)} rows to {path}")

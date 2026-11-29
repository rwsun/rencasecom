from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from commission_engine import load_config, run_analysis, validate_and_clean  # noqa: E402
from synthetic import make_rows  # noqa: E402

COLS = ["Flight Number", "Travel Date", "Booking Class", "Sale Type", "$ Revenue", "# Tickets"]
C, N = "COMMISSIONABLE TICKETS", "NON COMMISSIONABLE TICKETS"


def mk(flight_days: list[tuple[str, str, int, int, float]]) -> pd.DataFrame:
    """Tiny raw dataset: (flight, date, total_tickets, comm_tickets, comm_fare) per flight-day.

    Non-commissionable tickets get a $100 fare; all rows are class Y.
    """
    rows = []
    for f, d, total, comm, fare in flight_days:
        rows.append([f, d, "Y", C, comm * fare, comm])
        rows.append([f, d, "Y", N, (total - comm) * 100.0, total - comm])
    return pd.DataFrame(rows, columns=COLS)


@pytest.fixture
def config():
    return load_config()


@pytest.fixture
def raw():
    return make_rows()


@pytest.fixture
def clean(raw):
    rows, _ = validate_and_clean(raw)
    return rows


@pytest.fixture
def result(clean, config):
    return run_analysis(clean, config)


@pytest.fixture
def green_heavy(config):
    """Mostly GREEN flights, so the tiered model costs more than flat (like the real sample)."""
    days = [("1", f"2026-01-{d:02d}", 120, 20, 200.0) for d in range(1, 8)]
    days += [("2", "2026-01-01", 210, 10, 200.0)]
    rows, _ = validate_and_clean(mk(days))
    return rows

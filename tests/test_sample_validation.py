"""Validation against the real sample file (62 flight-days).

Skipped unless data/TKT_DATA.xlsx exists or COMMISSION_SAMPLE_DATA points to the file.
"""

import os
from pathlib import Path

import pytest

from commission_engine import analyse_file, load_config

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = Path(os.environ.get("COMMISSION_SAMPLE_DATA", ROOT / "data" / "TKT_DATA.xlsx"))

pytestmark = pytest.mark.skipif(not SAMPLE.exists(), reason=f"sample data not found at {SAMPLE}")


@pytest.fixture(scope="module")
def sample():
    return analyse_file(SAMPLE, load_config())


def test_flight_days(sample):
    assert sample.summary["flight_days"] == 62


def test_flat_commission(sample):
    assert sample.summary["existing_bookings"]["commission_flat3"] == pytest.approx(14_952, abs=0.5)


def test_tiered_commission(sample):
    assert sample.summary["existing_bookings"]["commission_tiered"] == pytest.approx(17_312, abs=5)


def test_zone_counts(sample):
    assert sample.summary["zone_counts"] == {"GREEN": 38, "AMBER": 11, "RED": 13}

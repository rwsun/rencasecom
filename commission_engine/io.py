"""File I/O: reading ticket data and optional zone-mode inputs.

Kept separate from business logic so a frontend can pass DataFrames directly
(see :func:`commission_engine.data.validate_and_clean`).
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import BinaryIO

import pandas as pd

from .data import DataQualityReport, validate_and_clean

DEFAULT_SHEET = "TKT DATA"


def read_raw(source: str | Path | BinaryIO | bytes, sheet: str = DEFAULT_SHEET,
             filename: str | None = None) -> pd.DataFrame:
    """Read a raw table from an Excel workbook or CSV.

    Args:
        source: Path, file-like object, or raw bytes.
        sheet: Excel sheet name. If absent, falls back to the first sheet.
        filename: Hint for the format when ``source`` is bytes/file-like.
    """
    if isinstance(source, bytes):
        source = BytesIO(source)
    name = str(source) if isinstance(source, (str, Path)) else (filename or "")
    if name.lower().endswith((".csv", ".txt")):
        return pd.read_csv(source)
    with pd.ExcelFile(source) as xls:
        use = sheet if sheet in xls.sheet_names else xls.sheet_names[0]
    if hasattr(source, "seek"):
        source.seek(0)
    return pd.read_excel(source, sheet_name=use)


def load_data(source: str | Path | BinaryIO | bytes, sheet: str = DEFAULT_SHEET,
              capacity: int = 250, filename: str | None = None) -> tuple[pd.DataFrame, DataQualityReport]:
    """Read, validate and clean ticket data.

    Args:
        source: Excel (.xlsx/.xls) or CSV path, file-like object, or bytes.
        sheet: Sheet name for Excel input (default "TKT DATA").
        capacity: Seats per flight, used for the over-capacity data check.
        filename: Format hint when ``source`` is not a path.

    Returns:
        (clean row-level DataFrame, DataQualityReport). See
        :func:`commission_engine.data.validate_and_clean` for the schema.
    """
    raw = read_raw(source, sheet=sheet, filename=filename)
    return validate_and_clean(raw, capacity=capacity)


def load_forecast(source: str | Path | BinaryIO | bytes, filename: str | None = None) -> pd.DataFrame:
    """Read a forecast-LF table (columns: flight_number, travel_date, forecast_lf)."""
    df = read_raw(source, filename=filename)
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    df["flight_number"] = df["flight_number"].astype(str).str.strip()
    df["travel_date"] = pd.to_datetime(df["travel_date"]).dt.normalize()
    df["forecast_lf"] = pd.to_numeric(df["forecast_lf"])
    return df[["flight_number", "travel_date", "forecast_lf"]]


def load_peaks(source: str | Path | BinaryIO | bytes, filename: str | None = None) -> pd.DataFrame:
    """Read a historical-peak table (columns: flight_number, peak_lf)."""
    df = read_raw(source, filename=filename)
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    df["flight_number"] = df["flight_number"].astype(str).str.strip()
    df["peak_lf"] = pd.to_numeric(df["peak_lf"])
    return df[["flight_number", "peak_lf"]]

"""Schema validation and cleaning of ticket data (pure: no file I/O).

Input rows are one flight x travel date x booking class x sale type, with
revenue and tickets aggregated. :func:`validate_and_clean` maps raw column
names to the canonical schema, fixes what it safely can, and returns a
:class:`DataQualityReport` describing every issue found.

Canonical columns after cleaning::

    flight_number (str), travel_date (datetime64), booking_class (str),
    sale_type ("COMMISSIONABLE" | "NON_COMMISSIONABLE"),
    revenue (float), tickets (float)
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

import pandas as pd

COMMISSIONABLE = "COMMISSIONABLE"
NON_COMMISSIONABLE = "NON_COMMISSIONABLE"
KEY_COLUMNS = ["flight_number", "travel_date", "booking_class", "sale_type"]
VALUE_COLUMNS = ["revenue", "tickets"]
CANONICAL_COLUMNS = KEY_COLUMNS + VALUE_COLUMNS

# Normalised raw header -> canonical name.
_COLUMN_ALIASES: dict[str, str] = {
    "flightnumber": "flight_number",
    "flightno": "flight_number",
    "flight": "flight_number",
    "traveldate": "travel_date",
    "departuredate": "travel_date",
    "date": "travel_date",
    "bookingclass": "booking_class",
    "class": "booking_class",
    "rbd": "booking_class",
    "saletype": "sale_type",
    "revenue": "revenue",
    "$revenue": "revenue",
    "revenue$": "revenue",
    "tickets": "tickets",
    "#tickets": "tickets",
    "tickets#": "tickets",
    "numtickets": "tickets",
}


@dataclass
class DataIssue:
    """One data quality finding."""

    severity: str  # "error" | "warning" | "info"
    code: str
    message: str
    count: int = 0
    examples: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class DataQualityReport:
    """Summary of schema validation and cleaning."""

    rows_raw: int = 0
    rows_clean: int = 0
    flight_days: int = 0
    column_mapping: dict[str, str] = field(default_factory=dict)
    issues: list[DataIssue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True when no error-severity issue was found."""
        return not any(i.severity == "error" for i in self.issues)

    def add(self, severity: str, code: str, message: str, rows: pd.DataFrame | None = None,
            count: int | None = None) -> None:
        examples: list[dict[str, Any]] = []
        if rows is not None and len(rows):
            examples = rows.head(5).astype(str).to_dict(orient="records")
        n = count if count is not None else (len(rows) if rows is not None else 0)
        self.issues.append(DataIssue(severity, code, message, n, examples))

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["ok"] = self.ok
        return d


class SchemaError(ValueError):
    """Raised when required columns are missing."""


def _norm_header(name: str) -> str:
    return re.sub(r"[\s_\-\.]+", "", str(name).strip().lower())


def _norm_sale_type(v: Any) -> str | None:
    if pd.isna(v):
        return None
    s = re.sub(r"[\s_\-]+", "", str(v).upper())
    if s.startswith("NON") and "COMMISSIONABLE" in s:
        return NON_COMMISSIONABLE
    if "COMMISSIONABLE" in s:
        return COMMISSIONABLE
    return None


def map_columns(raw: pd.DataFrame) -> dict[str, str]:
    """Map raw headers to canonical names. Raises SchemaError if any are missing."""
    mapping: dict[str, str] = {}
    for col in raw.columns:
        canon = _COLUMN_ALIASES.get(_norm_header(col))
        if canon and canon not in mapping.values():
            mapping[col] = canon
    missing = [c for c in CANONICAL_COLUMNS if c not in mapping.values()]
    if missing:
        raise SchemaError(
            f"Missing required columns: {missing}. Found: {list(raw.columns)}. "
            "Expected: Flight Number, Travel Date, Booking Class, Sale Type, $ Revenue, # Tickets."
        )
    return mapping


def validate_and_clean(raw: pd.DataFrame, capacity: int = 250) -> tuple[pd.DataFrame, DataQualityReport]:
    """Validate the schema and clean raw ticket rows.

    Rules (each reported in the returned report):
      * Missing required columns -> :class:`SchemaError`.
      * Rows missing a key field, an unparseable date, or an unknown sale type
        -> dropped (error-severity issue).
      * Non-numeric revenue/tickets -> dropped. Blank revenue/tickets -> dropped.
      * Exact duplicate rows -> dropped (warning).
      * Rows sharing a key but with different values -> summed (warning).
      * Negative revenue/tickets (refunds) -> kept, flagged (warning).
      * Flight-days whose total tickets exceed capacity -> flagged (warning).
      * Non-integer ticket counts -> flagged (warning).

    Args:
        raw: DataFrame as read from the "TKT DATA" sheet.
        capacity: Seats per flight, for the over-capacity check.

    Returns:
        (clean DataFrame with canonical columns, DataQualityReport)
    """
    report = DataQualityReport(rows_raw=len(raw))
    mapping = map_columns(raw)
    report.column_mapping = {str(k): v for k, v in mapping.items()}
    df = raw[list(mapping)].rename(columns=mapping).copy()
    df["_row"] = range(2, len(df) + 2)  # spreadsheet-style row number (header = 1)

    # Fully blank rows are common in Excel exports - drop silently but count them.
    blank = df[CANONICAL_COLUMNS].isna().all(axis=1)
    if blank.any():
        report.add("info", "blank_rows", "Fully blank rows dropped.", count=int(blank.sum()))
        df = df[~blank]

    # Keys
    df["flight_number"] = df["flight_number"].map(lambda v: None if pd.isna(v) else str(v).strip())
    df["flight_number"] = df["flight_number"].map(
        lambda s: s[:-2] if isinstance(s, str) and s.endswith(".0") else s
    )
    df["booking_class"] = df["booking_class"].map(
        lambda v: None if pd.isna(v) else str(v).strip().upper()
    )
    df["travel_date"] = pd.to_datetime(df["travel_date"], errors="coerce").dt.normalize()
    raw_sale = df["sale_type"].copy()
    df["sale_type"] = df["sale_type"].map(_norm_sale_type)

    bad_sale = df["sale_type"].isna() & raw_sale.notna()
    if bad_sale.any():
        report.add("error", "invalid_sale_type",
                   "Unrecognised Sale Type (expected COMMISSIONABLE / NON COMMISSIONABLE); rows dropped.",
                   df[bad_sale])
    missing_key = df[KEY_COLUMNS].isna().any(axis=1) | df["flight_number"].eq("") | df["booking_class"].eq("")
    missing_key_only = missing_key & ~bad_sale
    if missing_key_only.any():
        report.add("error", "missing_key",
                   "Rows missing flight number, travel date (or unparseable date), booking class or sale type; rows dropped.",
                   df[missing_key_only])
    df = df[~missing_key]

    # Values
    for col in VALUE_COLUMNS:
        num = pd.to_numeric(df[col], errors="coerce")
        bad = num.isna()
        if bad.any():
            report.add("error", f"invalid_{col}", f"Missing or non-numeric {col}; rows dropped.", df[bad])
        df[col] = num
        df = df[~bad]

    neg = (df["revenue"] < 0) | (df["tickets"] < 0)
    if neg.any():
        report.add("warning", "negative_values", "Negative revenue or tickets (refunds?) kept as-is.", df[neg])
    frac = (df["tickets"] % 1) != 0
    if frac.any():
        report.add("warning", "fractional_tickets", "Non-integer ticket counts.", df[frac])
    zero_rev = (df["tickets"] > 0) & (df["revenue"] == 0)
    if zero_rev.any():
        report.add("warning", "zero_revenue", "Tickets with zero revenue.", df[zero_rev])

    # Duplicates
    exact = df.duplicated(subset=CANONICAL_COLUMNS, keep="first")
    if exact.any():
        report.add("warning", "exact_duplicates", "Exact duplicate rows dropped.", df[exact])
        df = df[~exact]
    key_dup = df.duplicated(subset=KEY_COLUMNS, keep=False)
    if key_dup.any():
        report.add("warning", "key_duplicates_summed",
                   "Rows with the same flight/date/class/sale type but different values were summed.",
                   df[key_dup])
        df = df.groupby(KEY_COLUMNS, as_index=False).agg(
            revenue=("revenue", "sum"), tickets=("tickets", "sum"), _row=("_row", "min")
        )

    df = df.sort_values(KEY_COLUMNS).reset_index(drop=True)

    fd = df.groupby(["flight_number", "travel_date"], as_index=False)["tickets"].sum()
    over = fd[fd["tickets"] > capacity]
    if len(over):
        report.add("warning", "over_capacity",
                   f"Flight-days with more tickets than capacity ({capacity}); LF > 100%.", over)
    fd_comm = df[df["sale_type"] == COMMISSIONABLE].groupby(["flight_number", "travel_date"]).size()
    no_comm = len(fd) - len(fd_comm)
    if no_comm:
        report.add("info", "no_commissionable_tickets",
                   "Flight-days with no commissionable rows (commission = 0).", count=no_comm)

    report.rows_clean = len(df)
    report.flight_days = len(fd)
    return df[CANONICAL_COLUMNS].copy(), report

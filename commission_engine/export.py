"""Excel and JSON export of an AnalysisResult."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

import pandas as pd

if TYPE_CHECKING:
    from .engine import AnalysisResult


def _flatten(d: dict, prefix: str = "") -> list[tuple[str, object]]:
    out: list[tuple[str, object]] = []
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.extend(_flatten(v, key + "."))
        elif isinstance(v, list):
            out.append((key, json.dumps(v, default=str)))
        else:
            out.append((key, v))
    return out


def export_excel(result: "AnalysisResult", target: str | Path | BinaryIO, include_charts: bool = True) -> None:
    """Write the summary, assumptions, data quality, every table and (optionally) charts to Excel.

    Args:
        result: Output of :func:`commission_engine.engine.run_analysis`.
        target: Path or binary buffer.
        include_charts: Embed the PNG charts on a "Charts" sheet.
    """
    with pd.ExcelWriter(target, engine="openpyxl") as xw:
        pd.DataFrame(_flatten(result.summary), columns=["metric", "value"]).to_excel(
            xw, sheet_name="Summary", index=False)
        pd.DataFrame({"assumption": result.assumptions + [f"NOTE: {n}" for n in result.notes]}).to_excel(
            xw, sheet_name="Assumptions", index=False)
        if result.quality is not None:
            q = result.quality
            pd.DataFrame([{"severity": i.severity, "code": i.code, "message": i.message, "count": i.count}
                          for i in q.issues] or [{"severity": "info", "code": "none",
                                                  "message": "No issues found", "count": 0}]).to_excel(
                xw, sheet_name="Data quality", index=False)
        for name, df in result.tables.items():
            sheet = name[:31]
            keep_index = not isinstance(df.index, pd.RangeIndex)
            out = df.copy()
            for c in out.columns:
                if pd.api.types.is_datetime64_any_dtype(out[c]):
                    out[c] = out[c].dt.date
            if keep_index:
                out.columns = [str(c) for c in out.columns]
            out.to_excel(xw, sheet_name=sheet, index=keep_index)
        for ws in xw.book.worksheets:
            for col in ws.columns:
                width = max(len(str(c.value)) if c.value is not None else 0 for c in col[:200])
                ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 80)
        if include_charts:
            from openpyxl.drawing.image import Image

            from .charts import CHARTS, chart_png

            ws = xw.book.create_sheet("Charts")
            for i, name in enumerate(CHARTS):
                img = Image(BytesIO(chart_png(result, name)))  # in-memory: no temp files
                img.width, img.height = img.width * 0.5, img.height * 0.5
                ws.add_image(img, f"A{1 + i * 36}")


def export_excel_bytes(result: "AnalysisResult", include_charts: bool = True) -> bytes:
    """Excel workbook as bytes (for API downloads)."""
    buf = BytesIO()
    export_excel(result, buf, include_charts)
    return buf.getvalue()


def export_json(result: "AnalysisResult", path: str | Path, include_tables: bool = False) -> None:
    """Write the results summary (and optionally all tables) as JSON."""
    Path(path).write_text(json.dumps(result.to_dict(include_tables=include_tables), indent=2))

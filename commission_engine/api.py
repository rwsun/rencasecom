"""Optional FastAPI layer over the engine.

Run:  uvicorn commission_engine.api:app --reload
Docs: http://127.0.0.1:8000/docs (OpenAPI, generated)

State is held in memory (datasets and analyses keyed by id); swap
``_STORE`` for a database or cache in production.
"""

from __future__ import annotations

import uuid
from typing import Any

import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, ValidationError

from .charts import CHARTS, chart_png
from .classify import MissingInputError
from .config import EngineConfig, load_config, with_overrides
from .data import DataQualityReport, SchemaError
from .engine import AnalysisResult, df_to_records, run_analysis
from .export import export_excel_bytes
from .io import load_data, load_forecast, load_peaks

app = FastAPI(title="Load-factor tiered commission engine", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class _Dataset(BaseModel):
    model_config = {"arbitrary_types_allowed": True}
    rows: Any
    quality: Any
    forecast: Any = None
    peaks: Any = None


_STORE: dict[str, dict[str, Any]] = {"datasets": {}, "analyses": {}}


class AnalysisRequest(BaseModel):
    """Body for POST /analysis."""

    dataset_id: str
    config_overrides: dict[str, Any] | None = None
    pilot_flights: list[str] | None = None
    include_tables: bool = False


def _dataset(dataset_id: str) -> _Dataset:
    ds = _STORE["datasets"].get(dataset_id)
    if ds is None:
        raise HTTPException(404, f"dataset {dataset_id} not found")
    return ds


def _analysis(analysis_id: str) -> AnalysisResult:
    res = _STORE["analyses"].get(analysis_id)
    if res is None:
        raise HTTPException(404, f"analysis {analysis_id} not found")
    return res


def _config(overrides: dict[str, Any] | None) -> EngineConfig:
    try:
        return with_overrides(load_config(), overrides) if overrides else load_config()
    except ValidationError as e:
        raise HTTPException(422, f"invalid config: {e}") from e


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check."""
    return {"status": "ok"}


@app.get("/config/default")
def default_config() -> dict[str, Any]:
    """The default configuration (edit and send back as ``config_overrides``)."""
    return load_config().model_dump()


@app.post("/datasets")
async def upload_dataset(file: UploadFile = File(...), sheet: str = Form("TKT DATA"),
                         capacity: int = Form(250)) -> dict[str, Any]:
    """Upload ticket data (Excel or CSV). Returns a dataset id and the data quality report."""
    try:
        rows, quality = load_data(await file.read(), sheet=sheet, capacity=capacity, filename=file.filename)
    except SchemaError as e:
        raise HTTPException(422, str(e)) from e
    did = uuid.uuid4().hex[:12]
    _STORE["datasets"][did] = _Dataset(rows=rows, quality=quality)
    return {"dataset_id": did, "rows": len(rows), "data_quality": quality.to_dict()}


@app.post("/datasets/{dataset_id}/forecast")
async def upload_forecast(dataset_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    """Attach a forecast-LF table (flight_number, travel_date, forecast_lf) for zone mode 'forecast'."""
    ds = _dataset(dataset_id)
    ds.forecast = load_forecast(await file.read(), filename=file.filename)
    return {"dataset_id": dataset_id, "forecast_rows": len(ds.forecast)}


@app.post("/datasets/{dataset_id}/peaks")
async def upload_peaks(dataset_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    """Attach a historical-peak table (flight_number, peak_lf) for zone mode 'historical_peak'."""
    ds = _dataset(dataset_id)
    ds.peaks = load_peaks(await file.read(), filename=file.filename)
    return {"dataset_id": dataset_id, "peak_rows": len(ds.peaks)}


@app.post("/analysis")
def analyse(req: AnalysisRequest) -> dict[str, Any]:
    """Run the full analysis. Returns an analysis id, summary, assumptions and notes."""
    ds = _dataset(req.dataset_id)
    cfg = _config(req.config_overrides)
    try:
        res = run_analysis(ds.rows, cfg, forecast=ds.forecast, peaks=ds.peaks,
                           quality=ds.quality, pilot_flights=req.pilot_flights)
    except MissingInputError as e:
        raise HTTPException(422, str(e)) from e
    aid = uuid.uuid4().hex[:12]
    _STORE["analyses"][aid] = res
    return {"analysis_id": aid, **res.to_dict(include_tables=req.include_tables)}


@app.get("/analysis/{analysis_id}/tables")
def list_tables(analysis_id: str) -> list[str]:
    """Names of the tables available for an analysis."""
    return sorted(_analysis(analysis_id).tables)


@app.get("/analysis/{analysis_id}/tables/{name}")
def get_table(analysis_id: str, name: str) -> list[dict[str, Any]]:
    """One table as a list of records."""
    res = _analysis(analysis_id)
    if name not in res.tables:
        raise HTTPException(404, f"table {name} not found; available: {sorted(res.tables)}")
    return df_to_records(res.tables[name])


@app.get("/analysis/{analysis_id}/charts/{name}.png")
def get_chart(analysis_id: str, name: str) -> Response:
    """One chart as PNG: cost_by_zone, current_vs_new, break_even_curve, sensitivity_heatmap."""
    if name not in CHARTS:
        raise HTTPException(404, f"chart {name} not found; available: {list(CHARTS)}")
    return Response(chart_png(_analysis(analysis_id), name), media_type="image/png")


@app.get("/analysis/{analysis_id}/export.xlsx")
def export(analysis_id: str, charts: bool = True) -> Response:
    """Excel workbook with summary, assumptions, data quality, all tables and charts."""
    data = export_excel_bytes(_analysis(analysis_id), include_charts=charts)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="commission_analysis_{analysis_id}.xlsx"'})

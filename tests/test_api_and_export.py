from io import BytesIO

import openpyxl
from fastapi.testclient import TestClient

from commission_engine.api import app
from commission_engine.export import export_excel_bytes


def test_excel_export(result):
    wb = openpyxl.load_workbook(BytesIO(export_excel_bytes(result)))
    assert {"Summary", "Assumptions", "by_zone", "net_impact_by_zone", "Charts"} <= set(wb.sheetnames)
    assert len(wb["Charts"]._images) == 4


def test_api_end_to_end(raw):
    client = TestClient(app)
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/config/default").json()["capacity"] == 250

    csv = raw.to_csv(index=False).encode()
    r = client.post("/datasets", files={"file": ("tkt.csv", csv, "text/csv")})
    assert r.status_code == 200, r.text
    did = r.json()["dataset_id"]
    assert r.json()["data_quality"]["ok"]

    r = client.post("/analysis", json={"dataset_id": did,
                                       "config_overrides": {"financials": {"variable_cost_per_pax": 50}}})
    assert r.status_code == 200, r.text
    body = r.json()
    aid = body["analysis_id"]
    assert body["summary"]["flight_days"] == 42
    assert body["config"]["financials"]["variable_cost_per_pax"] == 50

    assert "by_zone" in client.get(f"/analysis/{aid}/tables").json()
    rows = client.get(f"/analysis/{aid}/tables/by_zone").json()
    assert rows[-1]["zone"] == "TOTAL"
    png = client.get(f"/analysis/{aid}/charts/cost_by_zone.png")
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"
    x = client.get(f"/analysis/{aid}/export.xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"

    assert client.get("/analysis/nope/tables/by_zone").status_code == 404
    assert client.post("/analysis", json={"dataset_id": did, "config_overrides":
                                          {"zone_mode": {"mode": "forecast"}}}).status_code == 422
    assert client.post("/analysis", json={"dataset_id": did, "config_overrides":
                                          {"capacity": -1}}).status_code == 422


def test_api_rejects_bad_schema():
    client = TestClient(app)
    r = client.post("/datasets", files={"file": ("x.csv", b"a,b\n1,2\n", "text/csv")})
    assert r.status_code == 422

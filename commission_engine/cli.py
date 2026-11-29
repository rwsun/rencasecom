"""Command line: python -m commission_engine.cli DATA.xlsx [--config C.yaml] [--out outputs/]"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .charts import save_charts
from .config import load_config
from .engine import analyse_file
from .export import export_excel, export_json


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Run the tiered commission analysis.")
    ap.add_argument("data", help="Excel/CSV ticket data (sheet 'TKT DATA')")
    ap.add_argument("--config", default=None, help="YAML/JSON config (default config/default.yaml)")
    ap.add_argument("--sheet", default="TKT DATA")
    ap.add_argument("--out", default="outputs", help="output directory")
    a = ap.parse_args(argv)

    cfg = load_config(a.config)
    res = analyse_file(a.data, cfg, sheet=a.sheet)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    export_excel(res, out / "commission_analysis.xlsx")
    export_json(res, out / "summary.json")
    save_charts(res, out / "charts")
    s = res.summary
    eb = s["existing_bookings"]
    print(json.dumps({"flight_days": s["flight_days"], "zone_counts": s["zone_counts"],
                      "commission_flat3": round(eb["commission_flat3"], 2),
                      "commission_tiered": round(eb["commission_tiered"], 2),
                      "net_impact": round(s["net_impact"]["net_impact"], 2),
                      "data_quality_ok": s.get("data_quality_ok")}, indent=2))
    for n in res.notes:
        print("NOTE:", n)
    print(f"Wrote {out}/commission_analysis.xlsx, summary.json, charts/")


if __name__ == "__main__":
    main()

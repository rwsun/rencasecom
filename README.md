# Load-factor-tiered commission engine (Green / Amber / Red)

This is the backend engine for comparing the airline's current **flat 3% commission** with a model that pays agencies by **load-factor tier**:

- **GREEN:** LF < 70% earns 5%
- **AMBER:** 70% ≤ LF < 80% earns 2.5%
- **RED:** LF ≥ 80% earns 1%

There is no UI. Everything is exposed as pure, documented Python functions on DataFrames, with an optional FastAPI layer a frontend can call.

> **Validated on the sample data** (`data/TKT_DATA.xlsx`, sheet `TKT DATA`, 566 rows, 62 flight-days):
> - 3% model = **$14,952.10**
> - tiered model = **$17,312.02**
> - 38 GREEN / 11 AMBER / 13 RED
>
> `tests/test_sample_validation.py` checks these and is skipped if the file is absent (or point `COMMISSION_SAMPLE_DATA` at another copy). The rest of the suite uses deterministic synthetic data (`tests/synthetic.py`). Loading the sample takes about 11 seconds: the sheet has about 1M formatted blank rows, which are dropped during cleaning.

## Setup

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -r requirements.txt
```

```bash
.venv/bin/python -m pytest
```

## Quick start

From the command line:

```bash
.venv/bin/python -m commission_engine.cli data/TKT_DATA.xlsx --out outputs
```

This writes `outputs/commission_analysis.xlsx`, `outputs/summary.json` and `outputs/charts/*.png`, then prints the headline totals.

From Python:

```python
from commission_engine import load_config, load_data, run_analysis, with_overrides
from commission_engine.export import export_excel

cfg = load_config()                                   # config/default.yaml
rows, quality = load_data("data/TKT_DATA.xlsx")       # validate + clean
result = run_analysis(rows, cfg, quality=quality)

result.summary["existing_bookings"]                   # flat vs tiered totals
result.tables["by_zone"]                              # tidy DataFrame
result.assumptions                                    # every default used

# What-if: change a parameter without touching files
cfg2 = with_overrides(cfg, {"financials": {"cannibalisation_share": 0.25}})
export_excel(run_analysis(rows, cfg2, quality=quality), "outputs/what_if.xlsx")
```

As an API:

```bash
.venv/bin/uvicorn commission_engine.api:app --reload
```

OpenAPI docs are then served at http://127.0.0.1:8000/docs.

## Project layout

| Path | Contents |
|---|---|
| `config/default.yaml` | Every business parameter, with comments |
| `commission_engine/config.py` | Validated config model (pydantic), loading and merging overrides |
| `commission_engine/data.py` | Schema mapping, validation, cleaning and the data quality report (pure) |
| `commission_engine/io.py` | Reading Excel/CSV files (the only module that touches files on input) |
| `commission_engine/rates.py` | LF → zone and rate lookups, hysteresis |
| `commission_engine/classify.py` | Flight-day aggregation and zone modes |
| `commission_engine/commission.py` | Flat and tiered commission, aggregation |
| `commission_engine/financials.py` | Net impact, cost test, break-even, sensitivity, rate variants |
| `commission_engine/agency.py` | Agency archetypes, cliff effects, behaviour-risk checks |
| `commission_engine/pilot.py` | Pilot and control assignment, KPIs, sample size |
| `commission_engine/engine.py` | `run_analysis` orchestration, summary, assumptions, JSON helpers |
| `commission_engine/charts.py` | Matplotlib PNG charts |
| `commission_engine/export.py` | Excel and JSON export |
| `commission_engine/api.py` | Optional FastAPI layer |
| `commission_engine/cli.py` | Command-line runner |
| `tests/` | pytest suite and synthetic data generator |

Business logic never reads or writes files. A frontend can call `validate_and_clean(df)` and `run_analysis(rows, cfg)` directly with DataFrames.

## Public functions

Everything below is importable from `commission_engine`. `fd` means a flight-day DataFrame. `compared` means the output of `compare_models`.

### Config and data

| Signature | What it does |
|---|---|
| `load_config(path=None, overrides=None) -> EngineConfig` | Loads YAML/JSON (default `config/default.yaml`) and deep-merges optional overrides. |
| `with_overrides(config, overrides: dict) -> EngineConfig` | Returns a new config with a partial nested dict merged in. Lists are replaced, not merged. |
| `load_data(source, sheet="TKT DATA", capacity=250, filename=None) -> (rows, DataQualityReport)` | Reads Excel/CSV (path, bytes or file object), then validates and cleans it. |
| `validate_and_clean(raw: DataFrame, capacity=250) -> (rows, DataQualityReport)` | Pure validation and cleaning of a raw table. Raises `SchemaError` if required columns are missing. |
| `load_forecast(source) -> DataFrame` | Reads a forecast table: `flight_number, travel_date, forecast_lf`. |
| `load_peaks(source) -> DataFrame` | Reads a historical-peak table: `flight_number, peak_lf`. |

### Classification and commission

| Signature | What it does |
|---|---|
| `build_flight_days(rows, capacity) -> fd` | Aggregates to one row per flight-day: tickets, revenue (commissionable and not), LF, available seats, day of week. |
| `classify_flights(fd, config, rate_table=None, forecast=None, peaks=None, lf_history=None) -> (fd, notes)` | Adds `lf_basis`, `basis_source`, `zone`, `zone_rank`, `rate_tiered` and `peak_override` according to the zone mode. Raises `MissingInputError` if a needed table is absent, unless fallback is enabled. |
| `zone_for(lf, table) -> str`, `rate_for(lf, table) -> float` | Single-value lookups. Lower bounds are inclusive. Sliding tables interpolate. |
| `apply_hysteresis(lf_sequence, table, band, initial_zone=None) -> list[str]` | Zone path over a series of LF snapshots with a ±band around each boundary. |
| `compute_commission(fd, config, model="flat3" \| "tiered") -> fd` | Adds `commission_flat3` or `commission_tiered`. |
| `compare_models(fd, config) -> compared` | Adds both commissions and `commission_delta` (tiered minus flat). |
| `row_level_commission(rows, compared, config) -> DataFrame` | Per-row commission with the flight-day's zone attached (used for booking-class views). |
| `aggregate(df, by, zone_order=None) -> DataFrame` | Groups by any column(s): tickets, revenue, both commissions, delta and effective rates. |
| `zone_summary(compared, config) -> DataFrame` | By-zone table with every zone present and a `TOTAL` row. |

### Financials

| Signature | What it does |
|---|---|
| `net_impact(compared, config, uplift=None, cannibalisation=None, rate_table=None) -> (by_zone, totals)` | Incremental tickets, revenue, commission, variable cost, change on existing bookings and net impact. Includes the per-zone and total cost test (marginal and fully loaded). |
| `break_even(compared, config, uplift=None, cannibalisation=None, rate_table=None, curve_points=41) -> (dict, curve)` | Incremental tickets needed for (a) net impact = 0, (b-i) commission rate back to flat, and (b-ii) extra commission covered. Also returns the curve as a DataFrame. |
| `sensitivity_grid(compared, config) -> DataFrame` | Long table over uplift × cannibalisation. |
| `sensitivity_pivot(grid, value="net_impact") -> DataFrame` | Pivot of the grid: rows = uplift, columns = cannibalisation. |
| `rate_variant_table(fd_base, config, variants=None, forecast=None, peaks=None, lf_history=None) -> DataFrame` | Compares rate tables (tiers or sliding, any number of tiers). |

### Agency and pilot

| Signature | What it does |
|---|---|
| `archetype_impact(compared, config) -> DataFrame` | Commission change in $ and % for the green-focused, red-focused and mixed archetypes, with a winner/loser label. |
| `cliff_effects(compared, config) -> DataFrame` | At each boundary: rates either side, flight-days just below and above, and the earnings lost when one ticket tips a flight over. |
| `behaviour_risks(compared, config, steering_spread_flag=0.02) -> DataFrame` | Steering, holding/timing, final-LF-basis and bunching checks, each with a flag. |
| `assign_pilot(compared, config, flights=None) -> DataFrame` | LF-matched, seeded assignment of flights to pilot or control. Pass `flights` to force a list. |
| `pilot_kpis(compared, assignment) -> DataFrame` | Baseline KPIs per group plus a pilot-vs-control balance gap. |
| `sample_size(compared, config, kpis=None) -> DataFrame` | Flight-days per group and weeks needed to detect the minimum detectable effect, per KPI. |
| `pilot_design(compared, config, flights=None) -> dict` | Runs all three pilot functions in one call. |

### Orchestration and output

| Signature | What it does |
|---|---|
| `run_analysis(rows, config=None, forecast=None, peaks=None, lf_history=None, quality=None, pilot_flights=None) -> AnalysisResult` | Runs everything. |
| `analyse_file(source, config=None, sheet="TKT DATA", filename=None, **kw) -> AnalysisResult` | Loads a file, then runs `run_analysis`. |
| `AnalysisResult.to_dict(include_tables=False) -> dict` | JSON-safe summary, assumptions, notes, data quality and config. |
| `build_assumptions(config) -> list[str]` | Readable list of every default used. |
| `export.export_excel(result, target, include_charts=True)` | Writes Excel: Summary, Assumptions, Data quality, one sheet per table, and Charts. |
| `export.export_excel_bytes(result) -> bytes`, `export.export_json(result, path, include_tables=False)` | Byte and JSON variants of the export. |
| `charts.save_charts(result, out_dir) -> dict[str, Path]`, `charts.chart_png(result, name) -> bytes` | PNG charts: `cost_by_zone`, `current_vs_new`, `break_even_curve`, `sensitivity_heatmap`. |

### `AnalysisResult.tables`

| Name | Grain / contents |
|---|---|
| `flight_days` | One row per flight-day: LF, zone, rate, commissionable tickets and revenue, both commissions, delta |
| `by_zone` | Per zone plus `TOTAL` |
| `by_flight`, `by_day_of_week`, `by_booking_class` | The same measures aggregated |
| `net_impact_by_zone` | Incremental economics, cost test (marginal and fully loaded), plus `TOTAL` |
| `break_even_curve` | Net impact, total commission and effective rate as functions of incremental tickets |
| `sensitivity_grid` | Long table of uplift × cannibalisation results |
| `sensitivity_net_impact`, `sensitivity_total_commission` | 5×3 pivots of that grid |
| `rate_variants` | One row per rate table in `sensitivity.rate_variants` |
| `agency_archetypes`, `cliff_effects`, `behaviour_risks` | Agency perspective |
| `pilot_assignment`, `pilot_kpis`, `pilot_sample_size` | Pilot design |

`AnalysisResult.summary` holds:

- `flight_days`, `flights`, `date_range`, `zone_mode`, `zone_basis_note`, `zone_counts`
- `totals`
- `existing_bookings`: flat, tiered, change, change %, `by_zone`
- `net_impact`: including `cost_test_pass` and `fully_loaded_pass`
- `break_even`
- `agency_archetypes`
- `data_quality_ok`

## API endpoints

| Method | Path | Body / params | Response |
|---|---|---|---|
| GET | `/health` | none | `{"status": "ok"}` |
| GET | `/config/default` | none | Full default config as JSON. Edit it and send parts back as `config_overrides`. |
| POST | `/datasets` | multipart: `file` (xlsx/csv), `sheet` (default `TKT DATA`), `capacity` (default 250) | `{dataset_id, rows, data_quality}`. Returns 422 on a schema error. |
| POST | `/datasets/{dataset_id}/forecast` | multipart `file` with `flight_number, travel_date, forecast_lf` | `{dataset_id, forecast_rows}` |
| POST | `/datasets/{dataset_id}/peaks` | multipart `file` with `flight_number, peak_lf` | `{dataset_id, peak_rows}` |
| POST | `/analysis` | JSON `{dataset_id, config_overrides?, pilot_flights?, include_tables?}` | `{analysis_id, summary, assumptions, notes, data_quality, config, tables_available[, tables]}`. Returns 422 on an invalid config or a missing zone-mode input. |
| GET | `/analysis/{analysis_id}/tables` | none | List of table names |
| GET | `/analysis/{analysis_id}/tables/{name}` | none | The table as a list of records |
| GET | `/analysis/{analysis_id}/charts/{name}.png` | `name`: `cost_by_zone`, `current_vs_new`, `break_even_curve` or `sensitivity_heatmap` | PNG image |
| GET | `/analysis/{analysis_id}/export.xlsx` | `?charts=true` | Excel workbook |

Example override body:

```json
{
  "dataset_id": "…",
  "config_overrides": {
    "rate_table": {"tiers": [{"name": "GREEN", "min_lf": 0, "rate": 0.04},
                             {"name": "AMBER", "min_lf": 0.7, "rate": 0.02},
                             {"name": "RED", "min_lf": 0.8, "rate": 0.01}]},
    "financials": {"uplift_by_zone": {"GREEN": 0.1, "AMBER": 0.05, "RED": 0}, "cannibalisation_share": 0.25}
  }
}
```

Datasets and analyses are stored in memory, in `api._STORE`. Replace that with a database or cache for anything multi-user.

## Config reference (`config/default.yaml`)

| Key | Default | Meaning |
|---|---|---|
| `capacity` | 250 | Seats per flight |
| `flat_rate` | 0.03 | Current model rate on commissionable revenue |
| `rate_table.kind` | `tiers` | `tiers` (step function) or `sliding` (linear over `points`) |
| `rate_table.tiers[]` | GREEN 0/5%, AMBER 0.70/2.5%, RED 0.80/1% | `{name, min_lf (inclusive), rate}`. Any number of tiers. |
| `rate_table.points` | none | `[[lf, rate], …]`, used only by sliding tables |
| `zone_mode.mode` | `final` | `final`, `forecast` or `historical_peak` |
| `zone_mode.forecast_lock_days` | 21 | Forecast lock point (label/documentation; the forecast table supplies the values) |
| `zone_mode.historical_peak_threshold` | 0.85 | Peak LF above this starts the flight in the top tier |
| `zone_mode.fallback_to_final_if_missing` | false | Use final LF instead of raising when a mode's table is missing |
| `settlement.zone_lock` | `forecast_date` | `forecast_date` or `daily`. A behaviour-risk flag fires if `daily`. |
| `settlement.commission_lock` | `issuance` | `issuance` or `hold`. A behaviour-risk flag fires if `hold`. |
| `settlement.hysteresis_points` | 0.0 | ±band around boundaries (0.02 = ±2 points). Needs `lf_history`. |
| `financials.uplift_by_zone` | GREEN 0.20, AMBER 0.05, RED 0 | Incremental commissionable tickets as a share of existing ones |
| `financials.fare_by_zone` | null | Fare override. Null uses the average commissionable fare in each zone. |
| `financials.variable_cost_per_pax` | 60 | $ per incremental passenger |
| `financials.cannibalisation_share` | 0 | Share of incremental tickets displaced from other flights |
| `financials.cap_uplift_at_available_seats` | true | Never sell more than 250 seats |
| `financials.reclassify_after_uplift` | false | Re-zone flights after adding incremental tickets |
| `sensitivity.uplift_levels` / `cannibalisation_levels` | [0,.05,.1,.2,.3] / [0,.25,.5] | Sensitivity grid axes |
| `sensitivity.uplift_mode` | `scale_profile` | Level = GREEN uplift with other zones scaled, or `uniform` |
| `sensitivity.rate_variants[]` | 5 tables | Base, 4/2/1, 6/3/0, sliding 5→1, four-tier |
| `agency.annual_commissionable_revenue` | 100,000 | $ per archetype |
| `agency.archetypes` | green_focused, red_focused, mixed (`actual`) | Zone mix of commissionable revenue |
| `agency.cliff_window_points`, `bunching_window_points`, `bunching_ratio_flag` | 0.05, 0.02, 1.5 | Cliff and bunching checks |
| `pilot.pilot_share`, `seed`, `alpha`, `power`, `mde`, `primary_kpi` | 0.5, 42, 0.05, 0.8, 0.10, `comm_tickets` | Pilot design |

## Assumptions (defaults)

`build_assumptions(config)` generates this list, and it is included in every result and Excel export.

1. LF = **all** tickets on the flight-day (every booking class, commissionable and non-commissionable) ÷ 250.
2. Tier lower bounds are inclusive: exactly 70% is AMBER and exactly 80% is RED. LF is rounded to 9 decimals before comparison.
3. Only commissionable revenue earns commission. The current model is 3% of commissionable revenue.
4. **The sample data has final LF only.** Final-LF mode is a proxy for LF at the time of booking. Forecast mode needs a forecast table and historical-peak mode needs a peaks table.
5. Uplift applies to commissionable tickets: GREEN 20%, AMBER 5%, RED 0%. It is capped at available seats and does not re-zone the flight.
6. The fare for incremental tickets is the average commissionable fare in that zone. Variable cost is $60 per passenger.
7. Cannibalisation share is 0%. Displaced tickets earn tiered commission but bring no new revenue or variable cost. The 3% they would have earned on their original flight is not credited back, which is conservative for the airline.
8. Existing bookings are re-priced with zero behaviour change.
9. **Cost test (marginal):** rate × fare < (1 − cannibalisation) × (fare − variable cost). A fully-loaded variant also spreads the change on existing bookings over the incremental tickets.
10. **Break-even:**
    - (a) net impact ≥ 0.
    - (b-i), primary: total commission ÷ commissionable revenue returns to 3%. This is reported as *not achievable* when incremental tickets carry an average rate ≥ 3%, because extra volume can never dilute the rate in that case.
    - (b-ii), secondary: incremental net fare covers the extra commission.
    - The zone mix of incremental tickets follows the uplift settings.
11. **Sensitivity:** an uplift level is the GREEN uplift, and other zones keep their ratio to GREEN.
12. **Agency archetypes:**
    - green-focused: 80/15/5
    - red-focused: 5/15/80
    - mixed: the data's mix
    - each with $100k of commissionable revenue
13. **Pilot:** LF-matched blocks, seeded. Sample size uses a two-sample normal approximation at flight-day level, which ignores clustering and seasonality, so treat it as a lower bound.
14. **Cleaning:**
    - exact duplicates are dropped
    - rows sharing a key with different values are summed
    - rows with missing keys or values are dropped
    - negative values are kept and flagged

## Tests

```bash
.venv/bin/python -m pytest -q
```

The suite covers:

- **Reconciliation:** totals match the data at row, flight-day, zone (TOTAL), class, flight and day-of-week level, and zone totals add up to the overall total.
- **Commission rules:** flat = 3% of commissionable revenue, and non-commissionable rows never earn commission.
- **Boundaries:** exactly 174/175/199/200/250 tickets and float precision.
- **Zero commissionable tickets:** zero tickets on a flight-day, only non-commissionable rows, and an all-zero dataset.
- **Data cleaning rules.**
- **Zone modes:** forecast, a missing table with and without fallback, and the historical-peak override.
- **Hysteresis.**
- **Swappable rate tables:** sliding and four-tier tables, plus rate-table validation.
- **Financials:**
  - a hand-checked net-impact case
  - the seat cap
  - cost test pass and fail
  - break-even (a) brings net impact to 0
  - (b-i) not achievable and achievable cases
- **Other outputs:** sensitivity shape, rate variants, agency and pilot outputs, and JSON safety.
- **Export and API:** Excel export and an API end-to-end run.

`tests/test_sample_validation.py` checks the $14,952 / $17,312 / 38-11-13 targets against `data/TKT_DATA.xlsx`.

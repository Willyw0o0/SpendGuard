# 017: BI as code: Superset, an Excel report, and file extracts for Tableau

**Status:** Accepted, 2026-12-01

## Problem

Three audiences need the same numbers in different tools. The fraud ops team wants a live operations dashboard. Program and finance partners want a weekly file they can open in Excel. Executives want one polished page, and William wants a public Tableau link for his portfolio. Dashboards built by clicking in a UI are hard to review, rebuild, or explain, and each tool tends to grow its own copy of the business logic.

## Options

1. **Click the dashboards together** in each tool and keep screenshots. Fast once, impossible to rebuild after `make reset`.
2. **Superset dashboard built from a Python script over the REST API, exported to YAML and imported on start.** The repo holds the definition. Business logic stays in dbt marts.
3. **Metabase or Grafana for business dashboards.** Metabase is simpler but its export story is weaker. Grafana is already here for telemetry, but it is built for time series, not tables and category breakdowns.

For Tableau Public: it reads files, not databases, so the choice is between a Hyper extract (needs the Tableau SDK) and plain CSV files (any tool reads them).

## Decision

- **Superset, option 2.** `dashboards/superset/build_dashboard.py` creates the database connection, 6 datasets, 11 charts, and the layout, then exports them to `dashboards/superset/export/`. On a fresh install `superset-init` imports that export. The export stores no password: `init.sh` fills in `bi_reader` from `.env`.
- **Datasets are mart tables, never custom SQL.** Every metric definition lives in dbt, has tests, and appears in the data dictionary. Superset only sums and divides (rates are always rate of sums).
- **Excel report from openpyxl.** `dashboards/excel/weekly_report.py` writes values to detail sheets and puts Excel formulas on the Summary sheet, so a reader can click any headline number and trace it.
- **CSV extract for Tableau.** `dashboards/tableau/executive.sql` holds named queries. `extract.py` runs them as `bi_reader` and writes one CSV per query. Power BI runs the same SQL directly.
- **One read only login, `bi_reader`,** for all three. It cannot see PII and has a 60 second query limit.

## Tradeoffs

- Superset's export has quirks. A layout made over the API names charts by id only, so the export appended a duplicate row. `tidy_export()` fixes the layout and file names. A Superset upgrade may need changes there.
- Saved charts carry no `query_context`, so Superset's alerts and reports features cannot run them headless. The UI works. We would add query contexts if we turned on scheduled reports.
- The Excel file shows formulas without cached results until Excel recalculates (it does on open). LibreOffice verifies the formulas in a test.
- CSV extracts go stale. The guide says to rerun `make tableau-extract`. A live connection would need a paid Tableau license.
- Rebuilding the dashboard deletes and recreates it in Superset, so manual edits in the UI are lost. Same rule as Grafana: the repo is the source of truth.

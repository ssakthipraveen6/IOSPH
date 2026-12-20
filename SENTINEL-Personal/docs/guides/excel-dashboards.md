# Excel & CSV App Dashboards

SENTINEL's **App dashboards** view renders charts from one `.xlsx` workbook or `.csv` file per application in `SENTINEL_EXCEL_DASHBOARDS_DIR`.

## One file per app

- File name: `<app id>.xlsx` or `<app id>.csv` matching the app id in the inventory (for example `jenkins.xlsx`, `bitbucket.csv`).
- `.xlsx` and `.csv` files are supported. `.xls` and `.xlsm` (macro-enabled) workbooks are refused.
- Excel lock files (`~$jenkins.xlsx`) and dot-files (`.hidden.xlsx`) are ignored.
- For `.csv` files, the file is read as a single sheet named after the file stem, and numeric strings are automatically parsed as numbers.

## Data sheets

Every sheet whose name does not start with `_` is treated as a data sheet:

- Row 1 holds column headers (trimmed; blank headers become `column_<n>`, duplicates get `_2`, `_3`).
- Rows below row 1 are records.
- Formulas are read with `data_only=True` (the last value saved by Excel). If a formula has no saved value, the cell is left empty and a warning is shown.
- An optional `env` column (any case) filters rows by `prod`, `staging`, or `all`. Blank `env` cells default to the app's own environment from the inventory.

## `_charts` sheet (optional)

Add a `_charts` sheet to define specific charts (one row per chart):

| Column | Required | Values | Default |
| --- | --- | --- | --- |
| `chart` | yes | unique id (`a-z`, `0-9`, `-`) | none |
| `title` | no | display title | sheet name |
| `sheet` | yes | data sheet name | none |
| `type` | no | `line`, `bar`, `pie`, `donut`, `stat`, `table` | `line` when `x` is a date column, else `bar` |
| `x` | no | header used for labels or time | first column |
| `y` | no | comma-separated headers to plot | all numeric columns except `x` |
| `sort_by` | no | header to sort by | sheet row order |
| `sort_dir` | no | `asc`, `desc` | `desc` |
| `top_n` | no | whole number `1` to `500` | all rows (max `500`) |
| `unit` | no | unit label (`%`, `ms`, `builds`, etc.) | empty |

Any data sheet not named by a `_charts` row automatically becomes one chart using the defaults above.

## External chart config (`config/excel-charts.yaml`, optional)

If you do not want to modify exported `.xlsx` or `.csv` reports to add a `_charts` sheet, define chart types externally in `config/excel-charts.yaml` (keyed by `<app id>`). Each entry uses the same columns as `_charts` (`chart`, `title`, `sheet`, `type`, `x`, `y`, `sort_by`, `sort_dir`, `top_n`, `unit`).

## Limits

- Maximum file size: **10 MB**
- Maximum data rows per sheet: **50,000**
- Maximum sheets per workbook: **20**
- Maximum charts per workbook: **50**
- Maximum points returned per chart: **500**

# SENTINEL Demo Data (`demo/`)

This folder holds **sample prod/staging-shaped reference payloads** used to document and inspect the simulated telemetry generated for the `stg_demo` environment and the `/demo` view.

## How Demo Simulation Works

1. **In-process metric simulation (`backend/sentinel/demo/metrics.py` & `catalog.py`):**
   - When the active environment is `stg_demo` (selected in the top environment switcher), `EnvGuardedMetrics` routes PromQL `instant`, `instant_by_name`, `range`, and `metric_names` queries to `DemoMetricsClient`.
   - `DemoMetricsClient` uses the deterministic diurnal + story-driven generators in `sentinel.demo.catalog` and `inventory-demo/` so every view (`/`, `/infra-health`, `/apps`, `/hosts`, `/databases`, `/anomalies`, `/demo`) displays realistic values and uPlot time-series graphs **even when VictoriaMetrics and ClickHouse are not running locally**.
2. **In-process log & trace simulation (`backend/sentinel/demo/logs.py` & `traces.py`):**
   - `EnvRoutedLogStore` and `EnvRoutedTraceStore` generate realistic `INFO`/`WARN`/`ERROR` logs and distributed trace spans for `stg_demo`.
3. **Reference snapshot (`demo/sample-metrics-snapshot.json`):**
   - Contains example prod/stg-shaped instant metric samples, host health counters, HTTP latency, DB connections, Avi VIP pool status, and NAS utilization matching the Prometheus/OTLP schemas expected from real collectors.
   - **The `hosts` list drives DEMO.** For each host listed, `cpu_pct`, `mem_pct` and `disk_pct` are the numbers SENTINEL shows for that host in DEMO (Hosts page, host page graphs, Infra health), with ±1% movement so graphs are not flat. Read by `backend/sentinel/demo/catalog.py` (`DEMO_VALUES_FILE`, `_pinned`).

## Change the DEMO numbers

1. Edit `hosts[]` in `sample-metrics-snapshot.json`. `host` must be a host in `inventory-demo/` (for example `demo-art-app-01`, `demo-jnk-ctl-01`, `demo-ib-wrk-01`).
2. Restart the API (the file is read once per process).
3. Pick **DEMO** in the header and open `/hosts`.

Hosts not in the file keep the generated day/night pattern. `demo-art-db-01` keeps its "disk filling up" story so the capacity forecast still has a trend. The other sections of the file (`applications`, databases, Avi, NAS) are reference values only: they show what prod and staging send, and are not read yet.

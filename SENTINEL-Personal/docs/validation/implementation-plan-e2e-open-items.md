# Implementation plan: open items from the 6 Dec end-to-end validation

For: Antigravity. Written by Claude, 7 Dec 2026, against SENTINEL-Personal as it stands after the fix round (backend 693 tests, vitest 137).
Source: `docs/e2e-validation-2026-12-06.md` ("What failed" table and "Fix round" section).

Rules for this work:
- Edit the local SENTINEL-Personal folder only. Run no git commands.
- One step at a time. After each step: `pytest -q` in `backend/`, then `npx vitest run`, `npx tsc -b --noEmit`, `npx eslint src`, `npx vite build` in `frontend/`. All must stay green.
- Add the tests named in each step to `backend/tests/jobs/test_e2e_open_items.py`, unless the step names another file.
- Don't touch what the fix round changed unless a step says so: `health/host_pct.py`, `signal_coverage.py`, the placeholder rule in `setup_check.py`, or the `pack_up` normalising in `jobs/registry.py`.
- Claude validates after each step on the real test setup (PostgreSQL, ClickHouse, VictoriaMetrics, collector 0.160).

Already done in the fix round, so skip: **#7** (Artifactory licence date) and **#17** (models for `db_query_stats` and `saved_searches` are now imported by `sentinel/models.py`, so `alembic check` sees them).

Still open: #8 to #16, #18, #19 and M7, grouped into 6 steps below.

| Step | Items | Size |
|---|---|---|
| 1 | #8 changes still in progress count for correlation | M |
| 2 | #9 ServiceNow CI names or sys_ids, #10 windowed change sync | M |
| 3 | #11 Java stack traces, #12 app log files documented, #15 empty fallbacks, #16 site label | M |
| 4 | #13 store outage must not resolve or fire alerts, #18 error text | S |
| 5 | #14 Jenkins folder jobs, #19 Java agent checksum | S |
| 6 | M7 per-core CPU view, docs update | S |

---

## Step 1: changes in progress count as the likely change (#8)

**Problem.** `correlate/engine.py` links a ServiceNow change only when `chg.closed_at` is set and closed before the outage. This happens in two places: the shared-item path (around line 213) and the per-candidate scoring (around line 411). A change still in Implement when the outage starts is ignored. That is the most common real cause.

**Change.**
1. Add one helper in `correlate/engine.py`:
   ```python
   def change_relation(chg: Change, at: datetime, lookback_s: float) -> tuple[str, float] | None:
       """How a change relates to an outage that started at ``at``.

       ("in_progress", minutes since it started) when it started before ``at`` and was not
       closed before ``at``; ("finished", minutes since it closed) when it closed within
       ``lookback_s`` before ``at``; else None.
       """
   ```
   - "Started" means `actual_start` (ServiceNow `work_start`). Fall back to `planned_start` only when `state` is Implement or Review.
   - "Not closed" means `closed_at` is None or later than `at`.
   - An in-progress change counts only if it started no more than `cfg.change_lookback_minutes` before `at`. That stops a week-long change from matching everything.
2. Use the helper in both places. Reason text:
   - in progress: `change CHG… in progress, started N min before`
   - finished: `change CHG… finished N min before` (as today)
3. Scoring:
   - in progress gets the full `w.servicenow_change` weight;
   - finished keeps today's weight.
   - If both kinds exist for a candidate, the in-progress change wins `likely_change`.
4. The maintenance-window logic in `maintenance.py` already holds changes in Implement. Do not change it.

**Tests.**
- An in-progress change (started 40 min before, not closed) on the root CI → `likely_change` is set and the reason says "in progress".
- A change started 3 days before and still open → not linked.
- A change closed 10 min before → linked as "finished", as today.
- A change closed after the outage started → counts as in progress.
- Shared-item path: the same cases for a `shared/<id>` root.

**Done when.** On the test setup, change CHG0040001 (Bitbucket upgrade, in Implement, started 40 min before `bitbucket_api_down`) shows as the likely change on the problem card.

---

## Step 2: ServiceNow CI identity and windowed change sync (#9, #10)

**Problem #9.** The docs and `_TEMPLATE.yaml` say `snow_ci: CI-MYAPP` (a CI **name**). But `itsm/servicenow.py` queries `cmdb_ciIN…` and compares the result with `cmdb_ci` returned as a **sys_id** (`sysparm_exclude_reference_link=true`). With names, nothing matches.

**Decision.** Accept both forms, because teams know CI names and nobody wants to look up sys_ids.
- A value that is 32 hex characters is a sys_id.
- Anything else is a CI name.

**Change.**
1. In `itsm/servicenow.py`, add `_ci_clause(ci_values) -> str`. It builds `cmdb_ciIN<sys_ids>` for sys_ids and `cmdb_ci.nameIN<names>` for names, joined with `^NQ`. Use it in `changes()`, `incidents()` and `requests()`. In `open_incident_for` (`cmdb_ci={ci_id}`), use `cmdb_ci.name=` when it is a name.
2. Ask for both forms of the CI back: add `sysparm_fields` with `cmdb_ci,cmdb_ci.name` (keep the other fields already read). Set `Change.ci`, `Incident.ci` and `RequestItem.ci` to the form the inventory uses for that CI: the name when the inventory value is a name, else the sys_id. Do this through a map built from the requested `ci_values`.
3. Incident creation (`create_incident`): ServiceNow needs a sys_id or exact display value in `cmdb_ci`. Before posting, resolve a name once with `GET cmdb_ci?sysparm_query=name=<name>&sysparm_fields=sys_id&sysparm_limit=1`. Cache the result per process for 1 hour.
4. Docs: in `_TEMPLATE.yaml`, `docs/inventory.md` and the `production-readiness-map.md` row for `snow_ci`, write: "CI name as shown in ServiceNow (or its sys_id)".

**Problem #10.** `changes(ci_ids, start, end)` ignores `start` and `end`. Every 5 minutes it pages every change ever raised on about 90 CIs.

**Change.**
1. In `changes()`, add `^sys_updated_on>=<start>` to the query. Use the existing `_snow_date` format.
2. In the `sync_changes` job:
   - The first run (no row in `changes`) uses `start = now - 90 days` (today's view window).
   - Later runs use `start = last successful sync - 10 min`.
   - Store the last successful sync time in the `settings` table under the key `snow.changes.last_sync`.
3. Keep the upsert by change number, so updated changes overwrite their old rows.

**Tests.** Use a fake ServiceNow (`httpx.MockTransport`) and assert on the query strings:
- names → `cmdb_ci.nameIN`;
- sys_ids → `cmdb_ciIN`;
- mixed → both, joined with `^NQ`.
- The second sync includes `sys_updated_on>=`.
- `create_incident` with a name posts the resolved sys_id.

**Done when.** The test setup's inventory uses names (`CI-BITBUCKET`), and changes sync and link to the right apps. The fake ServiceNow log shows windowed queries after the first run.

---

## Step 3: agent log collection (#11, #12, #15, #16)

Files: `collect/templates/agent-linux.yaml.j2`, `agent-windows.yaml.j2`, `collect/agent_config.py`, `inventory/models.py`, `inventory-example/apps/_TEMPLATE.yaml`, `inventory-example/apps/bitbucket.yaml`, `docs/inventory.md`.

**#11 Java stack traces are lost.** The `filelog/custom_N` receivers have no multi-line join, and continuation lines have no severity, so `filter/minlevel` drops them.
1. Add an optional `multiline_start` to `LogRule` (regex, default `None`). The renderer uses it, or this default for file sources: `^(\d{4}-\d{2}-\d{2}|\[\d{4}-\d{2}-\d{2}|\d{2}:\d{2}:\d{2})`.
2. In both templates, inside each `filelog/custom_N` receiver, before `operators`:
   ```yaml
   multiline:
     line_start_pattern: '{{ rule.multiline_start }}'
   ```
   With this, a stack trace becomes one record. It carries the severity of its first line, so `filter/minlevel` keeps or drops it as a whole.
3. `file_paths` is a list of strings today. Change it to a list of `{path, multiline_start}` dicts, and update the loop in the template.

**#12 App log files are undocumented.** In `_TEMPLATE.yaml` under `log_rules`, add an example for a file source, with a comment saying a `source` that starts with `/` or a drive letter is a file path:
```yaml
# - source: /var/atlassian/application-data/bitbucket/log/atlassian-bitbucket.log
#   min_level: WARN
#   multiline_start: '^\d{4}-\d{2}-\d{2}'
```
Add a real (commented-out) file rule to `inventory-example/apps/bitbucket.yaml` and `jenkins.yaml`. Add a short "Application log files" section to `docs/inventory.md`.

**#15 Empty fallbacks render `- []`.** In both templates, wrap the second `priority_levels` entry (metrics and logs), and the `otlphttp/vmN` exporters and pipelines, in `{% if ingest_fallbacks %}`. With no fallbacks, the failover connector has only the `[metrics/vip]` level.

**#16 The site label is always "primary".** In `agent_config.py`, `site="primary"` is hard-coded (around line 109).
1. Add `site: str | None = None` to `NodeGroup` in `inventory/models.py`. `Component` already has `site`.
2. Render `site = comp.site or app_file.site (if present) or "primary"`. Accept a `sentinel_site=` host var from `hosts/<app>.ini` if the hosts loader already keeps host vars. If it doesn't, leave that out and note it.

**Tests** (in `backend/tests/collect/test_agent_render_open_items.py`):
- Render with a file rule → the `multiline.line_start_pattern` is present, and the default is used when it is not set.
- `ingest_fallbacks=[]` → no `- []` in the output, and the YAML parses.
- A component with `site: site2` → `sentinel.site` value `site2`.
- Validate every rendered config with the real collector when it is available: `otelcol-contrib validate --config` (skip if the binary is missing).

**Done when.** On the test setup, a Java exception written to the Bitbucket log arrives in ClickHouse as one record with all its `at …` lines. An agent rendered with empty fallbacks starts.

---

## Step 4: metrics store outage (#13, #18)

**#13.** In `alerts/engine.py` (around lines 136 to 146), `StoreUnavailable` becomes "no samples":
- firing threshold rules move to resolving and later send "resolved";
- every `absence` rule fires.

**Change.**
1. `_eval` returns a third outcome, `UNKNOWN`, when `StoreUnavailable` is raised. Any small sentinel object or enum is fine.
2. In the evaluation loop, an `UNKNOWN` rule keeps its current state exactly:
   - no move to resolving;
   - no new firing;
   - `resolving_since` is not reset.
   - Count it in `sentinel_alert_rules_unknown` (gauge, written with the other engine metrics).
3. When every metric rule comes back `UNKNOWN` in one tick:
   - log one warning "metrics store unavailable, alert states held";
   - write `sentinel_alerts_held{reason="store_unavailable"} 1`.
   - Platform health already shows store errors, so this needs no UI.

**#18.** `stores/metrics.py` line 99 raises `StoreUnavailable("No VictoriaMetrics nodes configured")` when nodes are configured but all failed with no exception text. Use that message only when `self.urls` is empty. Otherwise use `"All VictoriaMetrics nodes unreachable: <node list>"`.

**Tests.**
- A firing rule plus a metrics client that raises `StoreUnavailable` for 10 ticks → still firing, no resolved notification.
- An absence rule during an outage does not fire.
- After the store is back, normal evaluation resumes.
- The error message differs for empty and unreachable node lists.

**Done when.** On the test setup, stopping VictoriaMetrics for 10 minutes while `bitbucket_api_down` fires sends no "resolved" and fires no absence rule. Starting it again resumes normal evaluation.

---

## Step 5: Jenkins folder jobs and the Java agent checksum (#14, #19)

**#14.** `actions/executors.py` builds `{base_url}/job/{action.target}/…`. For `ops/clear-workspace`, Jenkins needs `/job/ops/job/clear-workspace/`.
1. Add `jenkins_job_path(target: str) -> str`. It splits on `/`, drops empty parts and an existing `job` segment, then joins the parts as `job/<a>/job/<b>`. Use it in all three URLs (lines 46, 65, 67).
2. `ops/job/clear-workspace` (already in Jenkins form) must give the same result.

**#19.** `deploy/versions.json` still has `"FILL: sha256 …"` for `opentelemetry-javaagent-2.27.0.jar`.
1. Fill it with the SHA-256 of the official v2.27.0 release jar. Download it from the GitHub release and check it against the release's published checksum file. Record the source URL in the commit note in `docs/`.
2. In `build-bundle.ps1`, make any value starting with `FILL` a hard failure ("checksum not set for <file>"), not a skipped check.

**Tests.** `jenkins_job_path` cases: `a` → `job/a`; `a/b` → `job/a/job/b`; `a/job/b` → `job/a/job/b`; `/a/b/` → `job/a/job/b`. Also add a test that `versions.json` has no value starting with `FILL`.

**Done when.** The test setup's fake Jenkins gets `/job/ops/job/clear-workspace/buildWithParameters`. `build-bundle.ps1` fails loudly on a FILL checksum.

---

## Step 6: per-core CPU view and docs (M7)

**Problem.** Collector 0.160 sends CPU time and utilization without a per-core `cpu` label. `api/hosts.py cpu_busy_by_host_and_core` then returns one core called `all`, and the host page draws a one-bar "per core" chart.

**Change (no collector change).**
1. When the only core is `all`, the API returns `per_core: null` and `cpu_pct` (overall busy, from `health/host_pct.cpu_busy_query`).
2. The host page shows the per-core chart only when `per_core` has more than one core. Otherwise it shows the overall CPU line with the note "Per-core figures are not sent by the agent (collector 0.160)".
3. Do not add a per-CPU option to the agent. It multiplies CPU series by the core count across about 1,000 hosts.

**Tests.**
- Backend: `cpu_busy_by_host_and_core` with no `cpu` label → the API returns `per_core: null`.
- Vitest: the host page with `per_core: null` shows the note and no per-core chart.

**Docs for the whole plan.**
- `docs/production-readiness-map.md`: add the `SENTINEL_ALERT_ON_PLACEHOLDER_ENDPOINTS` row (default false; true only on test setups) from the fix round. Update the `snow_ci` row (step 2).
- `docs/inventory.md`: application log files (step 3), `site` on components and node groups, and `snow_ci` names or sys_ids.
- `docs/e2e-validation-2026-12-06.md`: mark each item fixed with the step number.

**Done when.** The host page for `bb-emea-01` shows overall CPU and the note, with no single-bar chart. The docs above are updated.

---

## Order and hand-off

Do the steps in order (1 → 6). Steps 1 and 2 both touch ServiceNow change data, so finish 1 before starting 2. After each step, post the test counts and the list of files changed. Claude then validates that step on the real test setup before the next one starts.

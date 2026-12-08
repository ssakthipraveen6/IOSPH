# SENTINEL-Personal: cleanup plan before the staging handover

Written 2026-12-06 by Claude. It merges `docs/cleanup.doc`, `docs/duplicate-code.docs` and Claude's code audit of the same day.
Updated 06:35 IST with Praveen's answers: remove the old Demo view (A12) and build ChatOps (Part F).
Updated 06:40 IST: merge Security and Compliance into one view with tabs (D12); Correlation tiles open their components (Part G).
Antigravity carries out the tasks; Claude validates them afterwards.
Line numbers are from 2026-12-06 06:30 IST. Search for the quoted text if a line has moved.

**Rules**
- Do not run any git commands.
- Keep `docs/theme-backup/`. It is the rollback for the glass dashboards work.
- After each part, run the backend tests (`pytest`) and the frontend tests (`npm test`). The baseline is backend 662 and frontend 118 passing. Run `npm run build` too.
- Paths: `B/` = `backend/sentinel/`, `F/` = `frontend/src/`.

---

## Part A. Delete unused files

| # | Delete | Why | Done when |
|---|---|---|---|
| A1 | Every `receipts/` and `review-receipts/` folder (22 `receipts.jsonl` in 11 places: root, `backend/`, `B/`, `B/api/`, `config/`, `docs/`, `frontend/`, `F/`, `F/views/`, `F/views/hosts/`, `F/views/infra/`) | Agent tool-call logs, not product code | `find . -name receipts -o -name review-receipts` (outside node_modules/.venv) returns nothing |
| A2 | `config/global.yaml`, `config/cyberark.yaml`, `config/telemetry.yaml` | No code reads them. Every value is a `sentinel.env` key | Files gone. The last section of `docs/production-readiness-map.md` ("Files in config/ that the code does not read") is removed |
| A3 | `F/App.css`, `F/index.css`, `F/assets/react.svg` | Not imported. `main.tsx:4` imports only `theme/tokens.css` | Files gone; `npm run build` passes |
| A4 | `B/predict/anomaly.py` (`AnomalyDetector`) and its test | Replaced by `B/predict/detectors.py`. Only a test uses it | No `predict.anomaly` import left; tests pass |
| A5 | `signals.py` in packs artifactory, bitbucket, fortify, github, nexusiq, sonarqube, teamcity | Each poller's `key_signals()` replaced the `SIGNALS` dict. Keep `packs/jenkins/signals.py` and `packs/generic/signals.py`, which pollers import | Files gone. `backend/tests/packs/test_pack_contract.py:30` (`assert (pdir / "signals.py").exists()`) and line 37-38 (`PRODUCED_BY_COLLECTOR`) are changed to read from the pack object; test passes |
| A6 | Dead functions: `_metric_by_comp` (`B/api/databases.py:15`), `peer_node` (`B/inventory/connections.py:62`), `_all_apps` (`B/readiness.py:101`), `default_window` (`B/stores/traces.py:264`) | No callers anywhere | `grep -rn` for each name returns nothing |
| A7 | Export `useCurrentUser` (`F/auth/UserContext.tsx:6`) | No callers | Removed, or kept with a comment saying who will use it |
| A8 | Legacy APIs `GET /api/ui-config` (`B/api/switches.py:267`) and `GET /api/inventory` (`B/api/inventory.py:13`) | Replaced by `/api/bootstrap` and `/api/inventory/files`. No UI callers | Routes and their tests removed. `README.md` endpoint count is updated |
| A9 | Two copies of `eol.yaml`: `versions/eol.yaml` (read by `B/security/eol.py:12`) and `B/versions/eol.yaml` (read by `B/versions/drift.py:79`) | The two copies can drift apart | One file, `versions/eol.yaml`. Both readers use it, with the newer entries of both merged |
| A10 | Move out of `docs/` into `docs/archive/` (do not delete): `plan-14-goal-completion.md`, `plan-15-deep-analysis.md`, `plan-16-control-plane-and-closing-gaps.md`, `plan-17-consolidated.md`, `performance-and-demo-plan.md`, `validation-report-2026-12-04.md`, `code-health-and-vulnerability-report.md`, `comparison-webdesign-vs-personal.md`, `cleanup.doc`, `duplicate-code.docs` | Working notes, not handover docs. Keep `implementation-plan-glass-dashboards.md` in `docs/` while that work is open | `docs/` holds only handover docs plus the glass plan |
| A11 | Do NOT ship: `backend/sentinel_dev.db`, `frontend/test-results/`, `backend/sentinel.egg-info/`, every `__pycache__/` | Dev artefacts | `deploy/build-bundle.ps1` excludes them (check its file list) |
| A12 | Old Demo view (Praveen approved removal 2026-12-06): `F/views/demo/DemoView.tsx` and `DemoView.test.tsx`; the `demo` nav item `F/shell/nav.ts:98`; `F/App.tsx:29` (lazy import) and `:237-238` (route); the `demo` entry `F/shell/prefetch.ts:209-212`; `B/api/demo.py` (`/api/demo/*`) and its `include_router` in `B/main.py:28` and `:379`; `B/demo/data.py` (only `api/demo.py` imports `DEMO_DATA`); `backend/tests/test_demo.py` and the `/api/demo` rows in `backend/tests/api/test_route_auth.py` | Replaced by the STG_DEMO environment. **Keep** the rest of `B/demo/` (catalog, metrics, feed, seed, correlation_seed, issues_seed, logs, traces, guard) and `inventory-demo/`, `excel-dashboards-demo/`: STG_DEMO uses them | No `views/demo` or `/api/demo` reference left (`grep -rn`); the DEMO env button still shows demo data in every view; tests pass |


## Part B. Wire up files that ship but are never loaded

| # | Task | Files | Done when |
|---|---|---|---|
| B1 | Load `inventory-example/technologies.yaml` | `B/collect/agent_config.py:93-98` uses `DEFAULT_TECH_RULES` only. Call `load_technologies_file(<inventory_dir>/technologies.yaml)` from `B/discover/technology.py:21` (it falls back to the defaults when the file is missing) | Rendering an agent config uses a process name added only in the YAML (new test) |
| B2 | Load `inventory-example/action-templates.yaml` into the Fix actions catalogue | `B/inventory/action_templates.py` (`load_action_templates`, `expand_template`); `B/api/actions.py:25` `list_action_catalogue` | A template from the YAML appears on Fix actions and expands its parameters. Unsafe parameters are still refused (test) |
| B3 | Add `sentinel agents render-tracing --all-java` using `render_all_java_on_host` | `B/collect/tracing_agent.py:68`, `B/cli.py:257-275` | CLI test writes one env file per Java process on a host |
| B4 | ChatOps | Praveen chose to build it. See Part F | Part F done |

## Part C. Backend APIs that have no screen

| # | Task | Backend (already built) | Done when |
|---|---|---|---|
| C1 | Logs view: saved searches | `B/api/logs.py:213` GET, `:235` POST, `:257` PUT, `:278` DELETE `/api/logs/saved` | Save, load, rename and delete from the Logs view |
| C2 | Logs view: live tail and context | `:294` `/api/logs/tail`, `:333` `/api/logs/context` | Tail toggle streams new lines; clicking a line shows ±N lines around it |
| C3 | Logs view: patterns and advanced query | `:366` `/api/logs/patterns`, `:162` POST `/api/logs/query` | Patterns tab and a query box work in STG_DEMO |
| C4 | Settings: log rules and field test | `:423` GET and `:433` POST `/api/logs/rules`, `:403` POST `/api/logs/fields/test` | Admin can list, add and test a rule |
| C5 | Settings: anomaly tuning | `B/api/anomalies.py:103` GET `/tuning`, `:111` POST `/tuning/reset` | Panel shows values; reset is audited |
| C6 | Alerts: rule backtest | `B/api/alerts.py:106` POST `/api/alerts/rules/backtest` | "Test this rule" shows how often it would have fired |
| C7 | Collectors: validate and roll out config | `B/api/platform.py:278` POST `/api/collectors/config/validate`, `:296` POST `/api/collectors/rollout` | Buttons on the Collectors view, operator role or higher |
| C8 | Platform health series and entity page | `B/api/platform.py:241` `/api/platform/series`; `B/api/estate.py:220` `/api/entity/{kind}/{id}` | Chart on Platform health; `EntityLink` opens the entity page. Or delete both routes if Praveen says no |

## Part D. Speed: instant page switching

| # | Task | Files | Done when |
|---|---|---|---|
| D1 | Make prefetch keys match the keys pages use. Export one path constant per view and use it in both places | `F/shell/prefetch.ts:51` (`/api/services`; the page uses `/api/services?window_min=60`), `:55` (`/api/traces`; the page adds a query), `:203` (`/api/audit`; `F/views/access-audit/AccessAuditView.tsx:54` uses its own key), `:123` logs, `:139` changes, `:195` fleet | Unit test: for every view, each prefetch key equals the key its page asks for with default filters |
| D2 | Preload all tile data after sign-in | `F/shell/prefetch.ts:242-256` `preloadAllChunks` prefetches only home, apps and problems. Prefetch every view that is on in nav (respect switches and phase), 4 at a time, on idle | With the network tab open, every sidebar page opens with no skeleton after the first load |
| D3 | Cache settings | `F/api/queryClient.ts:10-12`: `staleTime` 15 s → 60 s, `refetchOnWindowFocus` → false. Add a background `refetchInterval` of 60 s on estate tiles (Home, Infra health, Console overview) so data is never more than about 1 minute old | Switching tabs triggers no refetch storm; tiles still update every minute |
| D4 | Keep the cache across a browser reload | Add `@tanstack/query-sync-storage-persister` with sessionStorage, keyed by env. Clear it on logout and on env switch | F5 paints the last data at once, then refreshes |
| D5 | `keepPreviousData: true` on filterable lists | `F/views/catalog/CatalogView.tsx`, `F/views/hosts/HostsList.tsx`, databases view | No skeleton flash when a filter changes |
| D6 | Smaller first table page | `CatalogView.tsx:399` and `HostsList.tsx:231` `pageSize={100}` → 50 | Pages render with fewer DOM nodes |
| D7 | Server cache on read-heavy APIs that have none | Add `@cached_view(10.0)` to the GET list routes in `B/api/problems.py`, `B/api/inbox.py`, `B/api/changes.py`, `B/api/anomalies.py`, `B/api/excel_dash.py`. Not on logs (`B/api/logs.py`), which are query-specific | A second identical request within 10 s does not hit the store (Server-Timing shows it) |
| D8 | Environment facts on infra pages | `B/api/infra.py:173` (catalog) and `:286` (console overview): apps already come env-filtered from `inventory_store.current`, but show app-level facts (version, licence) only when `request_scope(request).has_home_app(app_id)` | Test: in STG, a PROD-home app's version does not appear |
| D9 | Merge duplicate backend helpers (checked against the code) | `_iso()` in 7 files: `B/api/anomalies.py:32`, `B/api/correlation.py:41`, `B/api/inbox.py:95`, `B/api/issues.py:40`, `B/correlate/risks.py:29`, `B/journeys/schedule.py:34`, `B/readiness.py:407` → one `iso_utc()` in a new `B/timeutil.py`. Note: `readiness.py` takes a float epoch and `schedule.py` a non-optional datetime, so the helper must accept `datetime | float | None`. `_parse_time()` in `B/issues/clients.py:35` and `B/packs/artifactory/geo.py:11` → `B/timeutil.py` too | One copy each; tests pass |
| D10 | Pack boilerplate | The 9 identical 93-byte `rules.yaml` in packs aquasec, argocd, argoworkflows, bitbucket, fortify, generic, github, nexusiq, performancecenter: make `load_rules_yaml` (`B/packs/base.py`) return `[]` when a pack has no `rules.yaml`, then delete the 9 placeholders (keep artifactory, sonarqube, teamcity, which have real rules; check jenkins and internal_service). Repeated HTTP fetch + status-200 `PackCheck` code in `B/packs/*/poller.py` → one `http_check()` helper in `B/packs/base.py` | Placeholders gone; `test_pack_contract.py:31` (`rules.yaml` exists) changed to allow none; every poller uses the helper |
| D11 | Merge duplicate frontend helpers | `toneVar` (`F/shared/ConsolePrimitives.tsx:3`, `F/auth/ServiceUnavailablePage.tsx:15`) and `toneColor` (`F/shared/KpiStrip.tsx:19`) → one export in `F/shared/status.ts`. `toggleTheme` (`F/auth/LoginPage.tsx:87`, `F/auth/ServiceUnavailablePage.tsx:40`) → `F/shared/theme.ts`. `setParam` (`F/views/catalog/CatalogView.tsx:109`, `F/views/hosts/HostsList.tsx:64`) → a `useSearchParam()` hook in `F/shared/`. Modal list keys `go`/`onKey` (`F/shell/FindAsset.tsx`, `F/shell/QuickSearch.tsx`) → one `useListNavigation()` hook | One copy each; vitest and Playwright pass |
| D12 | Merge Security and Compliance into one view with tabs (Praveen chose this, 2026-12-06) | Both read only `/api/security`. Make `F/views/security/SecurityView.tsx` one page with tabs **Findings** (today's SecurityView) and **Per-app posture** (today's `F/views/compliance/ComplianceView.tsx` body, moved into a component). Tab in the URL: `/security?tab=posture`. Remove the `compliance` nav item (`F/shell/nav.ts:69`), its branch in `F/App.tsx:111`, and its entry in `F/shell/prefetch.ts`. Redirect `/compliance` to `/security?tab=posture` so old links work. Keep the view switch: one `security` switch covers both tabs (check `B/switches.py` and `B/api/view_gate.py` for a `compliance` id and fold it in). Leave Home vs Console overview and Network edge vs Storage as they are (intended overlap; one shared fetch) | One "Security & EOL" nav entry with 2 tabs; `/compliance` lands on the posture tab; tests moved and passing; `docs/views-and-files-map.md` updated |

Not duplicates (from `duplicate-code.docs`, checked, do **not** merge): `_db_queries` in `B/collect/gateway_config.py:111` (builds the collector's SQL per DB engine) and `B/jobs/db_jobs.py:90` (the worker job that runs them) only share a name. Rename the job function to `_run_db_queries` for clarity. `loadMore` in `F/views/access-audit/AccessAuditView.tsx:98` (page counter) and `F/views/logs/LogsView.tsx:94` (async, `before` timestamp cursor) work differently; leave them.


## Part F. Build ChatOps: Teams and Slack buttons (Praveen chose to build, 2026-12-06)

Today `B/notify/chatops.py` has only `verify_chatops_signature` (line 15, Slack `v0` HMAC scheme) and `handle_chatops_action` (line 23, acknowledge only). No route calls them and nothing sends chat messages.

| # | Task | Files | Done when |
|---|---|---|---|
| F1 | Settings | `B/config.py`: `chatops_enabled` (default false), `chatops_provider` (`teams` / `slack`), `chatops_webhook_url_secret` (CyberArk name of the incoming webhook URL), `chatops_signing_secret` (CyberArk name of the Slack signing secret or Teams outgoing-webhook key), `chatops_channel_by_app` (optional). Add the keys with `FILL` to `config/sentinel.env` and `.example`, names to `config/secrets.yaml`, and rows to `docs/production-readiness-map.md` | `sentinel setup-check` lists them; off by default |
| F2 | Send cards | New `B/notify/chat_send.py`: post a Teams Adaptive Card or a Slack Block Kit message for (a) new P1/P2 alerts with an **Acknowledge** button, and (b) new approval requests (fix action, incident) with **Approve** and **Reject** buttons and a link to the Approvals page. Called from `B/alerts/notify.py` and where requests are created in `B/approvals/requests.py` / `B/api/approvals.py` | In STG_DEMO a test webhook receives one card per new alert and per new request; no card when `chatops_enabled=false` |
| F3 | Callback route | New `POST /api/chatops/callback` in `B/api/chatops.py`, registered in `B/main.py`. Verify the signature (Slack: existing `verify_chatops_signature` plus a 5-minute timestamp window; Teams: HMAC-SHA256 of the body with the base64 key, `Authorization: HMAC …`). Not behind the session cookie or CSRF, only the signature | Unsigned, wrong-signature or old-timestamp calls get 401 and are audited |
| F4 | Map chat users to SENTINEL users | Look the chat user's e-mail/UPN up in AD (`B/auth/ldap.py`) and resolve the role through `SENTINEL_GROUP_ROLES`, the same as a web sign-in | A chat user not in a SENTINEL AD group gets "not allowed" in chat; tests for each role |
| F5 | Actions | Extend `handle_chatops_action` (line 23) with `approve` and `reject`, calling the same `approve()` (`B/approvals/requests.py:78`) and `reject()` (`:139`) the web uses. All rules stay: no self-approval, operator first then manager, two different people, P1/P2 need management. Emergency override stays web-only | Tests: self-approval refused, same person twice refused, viewer refused, operator then manager approves, and audit events `chatops.request.approve/reject` written |
| F6 | Update the card | After an action, update the original card ("Approved by X, waiting for manager" / "Rejected by X") using the provider's response URL | The card in the test channel shows the new state |
| F7 | Docs | `README.md`, `docs/architecture.md`, `Details.md`, `docs/views-and-files-map.md` (Approvals and Alerts rows), and `pre-req/`: how to create the Teams incoming + outgoing webhook or the Slack app, and which SENTINEL URL to give it (the callback must be reachable from Teams/Slack, through the corporate proxy or relay) | Steps written with the exact settings |

## Part G. Correlation view: every tile item opens its component (Praveen, 2026-12-06)

Today nothing inside the Correlation tiles is a link, except the app names on the Risks tab (`F/views/correlation/RiskList.tsx:52`). All of the items below render as plain text in `F/views/correlation/CorrelationView.tsx`. Use one helper so every tile links the same way.

**G0. Helper.** Add `nodePath(id: string): string | null` to `F/shared/EntityLink.tsx` (next to `entityPath`). It maps the dependency-map ids (format in `B/inventory/depmap.py:7-20`):

| Node id | Opens |
|---|---|
| `app:<app>` | `/apps/<app>` |
| `<app>/<component>` | `/apps/<app>/<component>` |
| `group:<app>/<group>` | `/hosts?app=<app>&group=pool` (HostsList already reads `app` and `group`, `F/views/hosts/HostsList.tsx:59-60`) |
| `host:<name>` | `/hosts/<name>` |
| `avi:<vs>` | `/network-edge?vs=<vs>` (new: NetworkEdgeView must read `vs`, filter to that virtual service and open its row) |
| `nas:<export>` | `/storage?export=<export>` (new: StorageView reads only `status` today, `F/views/storage/StorageView.tsx:27`; add `export`) |
| `shared/<id>` | `/dependencies?node=shared/<id>` (new: DependenciesView highlights the node) |
| `k8s:<cluster>/<ns>` | `/kubernetes/<cluster>/<ns>` (route exists, `F/App.tsx:257`) |
| `ip:<x>` | no link (not in the inventory) |

Return `null` for unknown ids, and render plain text then.

| # | Tile (in `CorrelationView.tsx`) | Item that must become a link | Target | Done when |
|---|---|---|---|---|
| G1 | **Chain: apps to infrastructure**, `ChainDiagram`, the node box (lines ~205-225) | Each node box | `nodePath(n.id)`. Make the box a `<Link>` (keep the `ref` for the connector lines on the outer div), with a hover style and keyboard focus | Clicking any node opens its page; lines still draw; Enter on a focused node works |
| G2 | **Summary** (lines ~419-433) | Root, each affected app, each at-risk app, likely change | Root → `nodePath(problem.root_id)` (add `root_id` to the API answer if only the label is there); apps → `/apps/<app>`; likely change → `/changes?q=<number>` (new: ChangesView reads `q`) | Each name is a link |
| G3 | **Why this root**, `Candidates` (line 249) | Each candidate label | `nodePath(c.id)` | Each candidate opens its component |
| G4 | **Timeline**, `Timeline` (line 276) | The item of each event | alert → `/apps/<app>/<component>` from `e.item` (component id); change → `/changes?q=<e.title>`; host_change → `/hosts/<e.item>` | Each row's item is a link; the alert row also links to `/alerts?id=<alert id>` (add `alert_id` to the event in `B/api/correlation.py:188`) |
| G5 | **Blast radius**, `BlastRadius` (line 296) | Each app, and each item in `via` | app → `/apps/<app>`; `via` items → `nodePath` | Links in both lists |
| G6 | **Risks tab**, `RiskList.tsx` (line 46) | `r.item` / title (today only the apps link) | runway → `nodePath(item)` (capacity item); expiry → `/licences`; change → `/changes?q=<r.change>`; single_point → `nodePath(item)` | Every risk row opens its source |
| G7 | **Was the root right?**, `VerdictPanel.tsx` | Each choice in the list shows its kind and has a small "open" link | `nodePath(choice)` | Operator can check a component before choosing it |
| G8 | Tests | `F/views/correlation/CorrelationView.test.tsx` | One test per tile that the expected `href` is rendered; a unit test of `nodePath` for every id kind | vitest passes; the STG_DEMO problems (`demo-prb-nas`, `-change`, `-vip`, `-host`, `-ldap`) are clicked through in the browser with no dead link |

## Part E. Handover docs

| # | Task | Files | Done when |
|---|---|---|---|
| E1 | Add the missing settings to `config/sentinel.env` and `config/sentinel.env.example`, with `FILL` placeholders, then add rows to `docs/production-readiness-map.md` section 1 | From `B/config.py`: `jenkins_url` (241), `jenkins_user_secret` (242), `jenkins_token_secret` (243), `winrm_user_secret` (232), `winrm_password_secret` (233), `ssh_user_secret` (237), `ssh_password_secret` (238), `ssh_key_path` (239), `nas_rest_url` (222), `smtp_user_secret` (175), `smtp_password_secret` (176), `clickhouse_write_password_secret` (84), `ingest_tokens` (92). Each secret name also goes in `config/secrets.yaml` | `sentinel setup-check` lists them as FILL. Every row's line number in the map matches the file (Claude will re-check every row) |
| E2 | Re-check every line number in `docs/production-readiness-map.md` after E1 | The whole of section 1 moves down | Every `Line` cell points at its key |
| E3 | Function list for the staging team: regenerate `Details.md` (script: `/mnt/project-files/sentinel/validation3-docs/make_details.py`, or rewrite it to walk the folders) | It now misses 48 of 235 backend files (e.g. `readiness.py`, `api/correlation.py`, `api/traces.py`, `stores/*`, `demo/*`, `discover/technology.py`) and about 40 frontend files (e.g. `shell/prefetch.ts`, `api/queryClient.ts`, the correlation, traces, readiness, scorecard, console-overview, dependencies and compliance views) | Every `.py` under `B/` and every non-test `.ts/.tsx` under `F/` has an entry with its functions and one line on what each does |
| E4 | Link the function list from the readiness map | Add a section at the top of `docs/production-readiness-map.md`: "Every function and its use: see Details.md; every view and the code behind it: see docs/views-and-files-map.md" | The link is there |
| E5 | Add the shipping steps to the readiness map | Rebuild `frontend/dist` with `deploy/build-bundle.ps1` (`npm run build`) before shipping; set `frontend/public/unavailable.html` as the static 502/503 page on the Avi VIP / IIS | Both steps listed with the file to change |
| E6 | Update `README.md` (last changed 4 Dec) | Endpoint count (line 111, "82 of them"); STG_DEMO; Data readiness view; tracing (phase 2, off by default); caching (bootstrap, React Query, server cache); links to `docs/production-readiness-map.md`, `docs/views-and-files-map.md`, `docs/cli-debug-guide.md`, `pre-req/`; new views and `ServiceUnavailablePage` | Each item mentioned and linked |
| E7 | Update `docs/architecture.md` | Add `/api/bootstrap`, the cache layers (React Query, prefetch, `cached_view`), the scorecard, console-overview, compliance and dependencies views, and `ServiceUnavailablePage` | Part 1 and Part 2 both mention them |
| E8 | Update `docs/go-live-checklist.md` | Link the readiness map; add "`SENTINEL_DEMO_ENV=false` in prod"; add D8 as a check before multi-env staging validation | Items present |
| E9 | Update `docs/views-and-files-map.md` | Add `/console-overview`, `/dependencies`, `/scorecard`. Fix line 6: `useApi` is in `shared/useApi.ts`, not `api/client.ts`. Add the new Logs, Settings, Alerts and Collectors features from Part C | Every folder in `F/views/` has a row |

---

**Suggested order:** E1 and E2 first, because staging needs them. Then A (with A12), G (Correlation links, small and visible), D (with D12), E3 to E9, B, F (ChatOps), and finally C, which is the largest.
Tell Claude after each part, and Claude will validate it against this list.

# Plan 13: Fast page loads and the stg_demo sample-data mode

Written 2026-12-05 for Antigravity. Reviewed against the local SENTINEL-Personal code of the same day.

What Praveen asked for:

1. Every view shows its layout, tiles and placeholders at once. Each tile fills in as soon as its own data arrives.
2. Review the code for performance, front end and back end.
3. Add a **stg_demo** environment with sample data that fills every view, tile and field, so the whole UI can be checked end to end. Keep it behind a switch, so it can be turned off after validation.

"Make no mistakes, need clean code." Do the steps in the order given, and keep every existing test green.

---

## 0. Rules for this plan

- **Never run git.** Work in the local folder only.
- Allowed new dependency: `@tanstack/react-query` (v5, latest 5.x) in `frontend/package.json`. Add no other new packages, front end or back end.
- Each step lists its files, the change, its tests and how to check it. A step is done only when its tests pass and the full suites still pass:
  - back end: `pytest -q` in `backend/`
  - front end: `npx tsc -b`, `npx vitest run` and `npx eslint .` in `frontend/`
  - Playwright: `npx playwright test`
- Keep the existing patterns: sync FastAPI endpoints, `require_role`, `request_scope` / `request_scopes`, `switches_for_request`, `useApi`, `ViewFrame`, `DataTable` and the CSS variables in `index.css`.
- Write no fake data outside `sentinel/demo/`. `tests/test_no_fake_data.py` already exempts `backend/sentinel/demo/` and must keep passing. The front end needs no generated data, because all demo values come from the API.
- Comments explain *why*, in plain English, like the rest of the code.

---

## 1. What we measured and why it is slow

### 1.1 Back-end timings

Every GET API that the views call (49 paths, Appendix A) was run in a sandbox copy of the code, using:

- the example inventory (17 apps, 73 hosts), and then a generated one (15 apps, 1,950 hosts);
- a stand-in VictoriaMetrics that answers each call after 30 ms;
- a stand-in log store that answers each call after 90 ms.

"VM calls" means sequential calls to VictoriaMetrics for one request.

| API | Cold (ms) | VM calls | Notes |
|---|---|---|---|
| /api/avi-nas | 369 | 11 | 11 sequential instant queries plus 1 range query |
| /api/apps/{app}/key | 310 | 5 + 1 log query | 1 instant + 1 range query per signal; pulls 5,000 log lines and runs the regex in Python |
| /api/platform | 230 | 6 + 4 HTTP | node pings with a 2 s timeout each, one after another |
| /api/databases | 215 | 7 | |
| /api/hosts (1,950 hosts) | 222 | 4 | **546 KB** response; asks for raw per-core, per-state CPU series (about 62,000 series at 8 cores) |
| /api/capacity | 190 | 3 | |
| /api/apps/{app} | 129 | 2 | golden-signal range queries, one after another |
| /api/checks | 126 | 3 | 24 h range of every component's status, used to compute success % |
| /api/logs, /facets, /volume | 95 each | 1 each | facets runs 4 ClickHouse queries |
| /api/inventory/map (1,950 hosts) | 14 | 0 | **496 KB**, sent without compression |
| /api/estate | 74 | 2 | |

PostgreSQL/SQLite reads were all under 15 ms. **The database is not the bottleneck.** Calls to the stores and how the UI waits for them are.

### 1.2 Root causes, ranked

1. **Calls to a store that is down or missing take seconds each, and many calls run one after another.**
   - `MetricsClient` (`stores/metrics.py`) uses a single 10 s timeout for connect and read. It tries every node on every call and does not remember a dead node. A powered-off node therefore costs up to 10 s **per query**: `/api/avi-nas` alone makes 12.
   - On Windows, a connection to a port with nothing listening takes about 2 s before it fails, because Windows retries the connect ([curl author's write-up](https://daniel.haxx.se/blog/2024/08/14/slow-tcp-connect-on-windows/)). So on the laptop, if VictoriaMetrics is not running, every VM call costs about 2 s. `sentinel.dev.env` does not set ClickHouse nodes, so the defaults `localhost:8123` and `localhost:8124` are tried: two failed connects per log query.
   - Likely laptop cost per page: avi-nas about 24 s, platform about 12 s plus 8 s of pings, App page about 14 s, Logs about 12 s or more.
2. **`ClickHouseLogStore` opens a new client for every query** (`_query` and `search` call `clickhouse_connect.get_client` each time). Opening a client costs extra round trips to the server before the real query runs. `facets` pays this 4 times.
3. **The UI waits for everything before it shows anything.**
   - `ViewFrame` swaps all page content for "Loading…" while `loading` is true.
   - AppPage, HomeView, HostPage, SecurityView, FeaturesView, JenkinsOps, ScopedLogs and ScopedChanges return a "Loading…" line until their first fetch finishes.
   - `Layout` re-mounts `<main key={env}>`, so every env switch starts from nothing.
4. **The UI has no request cache.** `useApi` and the ~20 hand-written `apiFetch` effects fetch again on every mount. Going back to a tab you just left waits for the network again. `/api/ui-config` is fetched 3 times on start (Sidebar, QuickSearch and ViewRouter) and `/api/ping` twice.
5. **Raw series instead of server-side aggregation.**
   - Hosts: CPU per core per state, memory per state and filesystem per mount, all summed in Python.
   - Checks: a 24 h range of every component's status.
   - Kubernetes: `kube_pod_status_phase` for every pod.
   - On a real estate these are megabytes from VictoriaMetrics per request.
6. **No gzip.** Lists of servers and the inventory map are 0.5 MB as plain JSON.
7. **Small items:**
   - `pack_facts` has no index that starts with `kind` (estate, counts and licences filter on kind).
   - `/api/problems` has no limit.
   - Two `BaseHTTPMiddleware` layers add some overhead to every request.
   - `get_app` uses `pack_for(app_id)` where every other endpoint uses `pack_for(app.pack or app_id)`. This is a bug: it is fixed in step C3 because demo apps need it.

### 1.3 A correctness risk found during review

`envscope.series_filter` sends several `extra_filters[]` values and relies on VictoriaMetrics joining them with OR. Current VictoriaMetrics cluster docs say several `extra_filters` / `extra_label` args are now joined with **AND**, and that OR goes inside a single arg ([docs](https://docs.victoriametrics.com/victoriametrics/cluster-victoriametrics/)). Step A3 changes the client to send **one** `extra_filters[]` value, with the selectors joined by `or` inside it. That works under both behaviours.

---

## Part A: Back end

### A1. Store clients fail fast and remember dead nodes

**Files:** `sentinel/net.py`, `sentinel/stores/metrics.py`, `sentinel/stores/logs.py`, `sentinel/config.py`, `backend/sentinel.dev.env`, `config/sentinel.env.example`

**1. New settings in `config.py`** (put them with the other store settings):

```python
store_connect_timeout_s: float = 1.5   # a node that does not accept a connection in this time is skipped
store_read_timeout_s: float = 15.0     # long range queries still get time to answer
store_node_retry_s: float = 30.0       # how long a failed node is skipped before it is tried again
```

**2. `net.make_client`** accepts `timeout: float | httpx.Timeout`, so callers can pass `httpx.Timeout(read, connect=connect)`.

**3. New `sentinel/stores/nodes.py`, class `NodePool`.** It is thread-safe and shared by `MetricsClient` and `ClickHouseLogStore`:

```python
class NodePool:
    """Node order for failover: healthy nodes first, and a node that failed is skipped
    for retry_s seconds instead of making every request wait for it again."""
    def __init__(self, urls: list[str], retry_s: float = 30.0, clock=time.monotonic): ...
    def ordered(self) -> list[str]:      # healthy first (in configured order), then dead ones whose retry time has passed
    def mark_ok(self, url: str) -> None
    def mark_failed(self, url: str) -> None
```

- If every node is marked dead, `ordered()` still returns the one whose retry time ends soonest. A request then fails after one connect timeout, not N.

**4. `MetricsClient`:**
- Takes `pool: NodePool | None`, `connect_timeout` and `read_timeout`.
- `_get` loops over `self._pool.ordered()`, calls `mark_failed` on `httpx.ConnectError`, `ConnectTimeout` or a 5xx, and calls `mark_ok` on success.
- 401 and 403 keep today's behaviour (`StoreUnavailable`) but **do not** mark the node dead.

**5. `ClickHouseLogStore`:**
- Keeps **one client per node**, created lazily and cached in a dict guarded by a `threading.Lock`.
- Create clients with `connect_timeout=settings.store_connect_timeout_s`, `send_receive_timeout=settings.store_read_timeout_s` and `autogenerate_session_id=False`. A client shared across threads must not use sessions.
- On failure, drop that node's cached client and `mark_failed` it.
- `search` uses `_query`, so the duplicated failover loop goes away.

**6. Wiring:** `main.py` and `worker.py` pass the new settings in.

**7. `sentinel.dev.env`** gets:

```
SENTINEL_VICTORIA_NODES=["http://127.0.0.1:8428"]
SENTINEL_CLICKHOUSE_NODES=["http://127.0.0.1:8123"]
```

`127.0.0.1` avoids the extra IPv6 `::1` attempt on Windows. Also change `frontend/vite.config.ts` to proxy to `http://127.0.0.1:8000`.

**Tests:**
- New `tests/stores/test_nodes.py`:
  - order, skip while dead, retry after `retry_s` (fake clock), all dead;
  - thread safety with 8 threads.
- Extend `tests/stores/test_metrics*.py`:
  - with an `httpx.MockTransport` that raises `ConnectError` for node 1, a second call does **not** call node 1 again within 30 s;
  - 401 does not mark the node dead.
- New `test_clickhouse_client_reuse`: with a `client_factory` stub, 5 queries create 1 client per node.

**Check:** with VictoriaMetrics stopped, `/api/avi-nas` answers in under 2 s on the laptop, and in under 0.1 s on the second call.

### A2. Do the independent store calls of one request together, and merge same-shape queries

**New file `sentinel/stores/fanout.py`:**

```python
_POOL = ThreadPoolExecutor(max_workers=16, thread_name_prefix="store-fanout")

def gather(calls: dict[str, Callable[[], T]], timeout_s: float) -> dict[str, T | StoreUnavailable]:
    """Run independent store calls at the same time. A call that fails or runs past timeout_s
    gives StoreUnavailable for that key only, so one slow query cannot blank the whole page."""
```

Copy the current `contextvars` context into each call (`contextvars.copy_context().run`). Without it, `current_env` is lost in the worker threads.

**Merge instant queries that differ only by metric name** into one query, with a new `MetricsClient.instant_by_name(names, extra_filters=None) -> dict[str, list[Sample]]`. It sends `{__name__=~"a|b|c"}` and splits the result by `labels["__name__"]`.

Apply it to these endpoints. Keep each response shape exactly as it is today: existing tests assert on it.

| Endpoint | Today | After |
|---|---|---|
| `api/avi_nas.py` | 11 instant + 1 range | 1 `instant_by_name` (all avi_*, nas_*, sentinel_probe_*) + the range query, both in `gather` |
| `api/platform.py` | 6 instant + 4 pings, one after another | 1 `instant_by_name` for the `sentinel_job_*`, `poller_breaker_open` and `backup_ok` metrics + `up`. Pings go through `gather` and are cached for 30 s |
| `api/databases.py` | 7 | `instant_by_name` + `gather` for the detail page's range queries |
| `api/apps.py` `get_app` | one range per golden signal | all ranges in `gather` |
| `api/apps.py` `get_app_key_signals` | 2 per signal + 1 per node group + 5,000 log lines | see A4 |
| `api/kubernetes.py` | 2 to 3 per page | `gather` |
| `api/checks.py`, `api/capacity.py`, `api/fleet.py`, `api/estate.py` | 2 to 3 | `gather` |

**Tests:**
- One test per endpoint that counts calls with a fake metrics client, asserts the new count, and asserts that the JSON keys are unchanged.
- `test_fanout_keeps_env`: `current_env` is visible inside a gathered call.
- `test_fanout_timeout_isolated`: one slow call gives `StoreUnavailable` for its key only.

### A3. Aggregate in VictoriaMetrics, not in Python, and fix the extra_filters join

**1. `api/hosts.py` `list_hosts`.** Replace the four raw queries with:

```
max by (host_name) (up)
100 * (1 - avg by (host_name) (rate({__name__=~"system_cpu_time(_seconds_total)?",state="idle"}[5m])))
max by (host_name) ({__name__=~"system_memory_utilization(_ratio)?",state="used"})
max by (host_name) ({__name__=~"system_filesystem_utilization(_ratio)?"})
```

- Keep `_pct` for the ratio-vs-percent rule.
- **Verify the CPU expression against real collector output first.** Run `sentinel capture-fixtures` on a staging host. If only `system_cpu_utilization` exists, use `100 * (1 - avg by (host_name) ({__name__=~"system_cpu_utilization(_ratio)?",state="idle"}))`.
- Keep the label fallback `host` → `host_name`: use `max by (host_name, host)` and read either label.
- Keep the `not_in_inventory` logic.

**2. `api/checks.py`.** Compute success % with one instant query instead of a 24 h range of every component's status:

```
avg_over_time((sentinel_component_status == bool 0)[24h:5m]) * 100
```

**3. `api/kubernetes.py`:** use `sum by (cluster, namespace, phase) (kube_pod_status_phase)`, plus the same with an extra `pod` label only on the workload page.

**4. `envscope.series_filter` and `MetricsClient`.**
- `series_filter` returns the list as today.
- `MetricsClient._get` joins a list of selectors into **one** `extra_filters[]` value: `{a} or {b}` becomes `{<a's matchers> or <b's matchers>}`. That is VictoriaMetrics' `or` filter syntax inside one selector.
- Add `combine_selectors(selectors: list[str]) -> str` in `envscope.py`, with a unit test on a known input and output.
- **Check on the staging VictoriaMetrics version** with:

  ```
  curl -s "$VM/api/v1/query" -d 'query=up' -d 'extra_filters[]={host_name="a" or host_name="b"}'
  ```

  It must return both hosts. Write the result in `docs/go-live-checklist.md`.

**Tests:**
- Update `tests/api/test_hosts.py` and `tests/api/test_host_metric_units.py` for the new queries: same output rows for the same input data.
- `test_hosts_query_count == 4` and no query without `by (`.
- `test_series_filter_single_arg`.

### A4. App key signals: fewer queries, and log pattern counts done in ClickHouse

**Files:** `api/apps.py` `get_app_key_signals`, `stores/logs.py`

1. **Signals.** Run every signal's instant query and 24 h range query together with `gather`.
2. **Node groups.** One query, `sentinel_group_members{sentinel_app="<app>"}`, grouped by the `group` label in Python. Today it is one query per group. Apply the same change to `get_app_group`, which then needs no change of shape.
3. **Log patterns.** Add a `pattern_counts` method to the `LogStore` protocol and to `ClickHouseLogStore`:

   ```python
   def pattern_counts(self, q: LogQuery, patterns: dict[str, str], since_short: datetime) -> dict[str, PatternCount]:
       """count_15m, count_24h, first_seen and last_seen for each regex, in one query."""
   ```

   The SQL uses one `countIf(match(Body, {p_i:String}))`, `countIf(match(Body, {p_i:String}) AND Timestamp >= {short:DateTime64})`, `minIf(...)` and `maxIf(...)` per pattern, over `build_where(q)`.
   - Patterns come from the inventory YAML. Pass them as **query parameters**, never string-formatted into the SQL.
   - ClickHouse `match` uses RE2. In the inventory loader, validate that each `log_patterns[].match` compiles with Python `re`. Python allows lookarounds that RE2 rejects, so also reject patterns that contain `(?=`, `(?!`, `(?<=`, `(?<!` or back-references, with a clear error in `inventory check`.
4. **Remove** the 5,000-line pull and the Python regex loop.

**Tests:**
- `pattern_counts` SQL test using `client_factory` (SQL shape and parameters).
- `test_key_signals_query_count`.
- `test_inventory_rejects_lookaround_pattern`.
- Existing `tests/api/test_apps.py` keeps passing.

### A5. A short server-side cache for read APIs, with one computation per key

**New file `sentinel/api/cache.py`:**

```python
def cached_view(ttl_s: float, max_entries: int = 256):
    """Decorator for read-only GET endpoints. The key is (env, path, sorted query string,
    user's role). It holds the response for ttl_s seconds; when many requests ask for the
    same key at once, only the first computes it and the rest wait for that result.
    The cache is cleared when the inventory reloads or a switch is saved."""
```

- Use an `OrderedDict` LRU with a lock and one `threading.Event` per key that is being computed.
- Add `invalidate_view_cache()`. Call it from `invalidate_switch_cache()` and from `InventoryStore.reload()`.
- **Do not cache a degraded result** (`degraded: True`). Otherwise a store that has just come back still shows as down.
- Replace the ad-hoc caches with it: `_HOSTS_CACHE` (`api/hosts.py`; today it is unbounded and keyed by `id()`) and `_states_cache` (`api/topology.py`). Keep the 5 s cache for component states.

**Apply with these TTLs:**

| TTL | Endpoints |
|---|---|
| 15 s | `/api/health`, `/api/estate`, `/api/topology`, `/api/apps`, `/api/hosts`, `/api/databases`, `/api/kubernetes`, `/api/avi-nas`, `/api/checks`, `/api/platform`, `/api/fleet` |
| 60 s | `/api/capacity`, `/api/management`, `/api/slos`, `/api/licences`, `/api/versions`, `/api/security`, `/api/inventory/map`, `/api/metrics/names` |

**Do not cache:**
- `/api/auth/me` (per user), `/api/approvals` (a request just approved must show at once) and `/api/audit`;
- writes;
- `/api/logs*`, because people expect fresh lines;
- `/api/inbox`, because acks must show at once.

**Tests:**
- Key includes env: PROD and STG never share an entry.
- Expiry after the TTL.
- Single computation under 10 concurrent requests.
- Cleared on switch save and on inventory reload.
- A degraded result is not stored.

### A6. Compression, static caching and lighter middleware

**Files:** `main.py`, `http_security.py`, `logging_setup.py`

- Add `GZipMiddleware(minimum_size=1024)` from `starlette.middleware.gzip`. Add it **after** `EnvScopeMiddleware` in code, so it sits outermost.
- Static files:
  - `/assets/*` gets `Cache-Control: public, max-age=31536000, immutable`. File names are hashed by Vite, so this is safe.
  - `index.html` (`spa_fallback`) gets `Cache-Control: no-cache`.
  - `/api/*` responses get `Cache-Control: no-store`, so proxies never keep data from one environment.
- Rewrite `SecurityHeadersMiddleware` and `RequestObservabilityMiddleware` as pure ASGI middleware, in the same style as `EnvScopeMiddleware`: wrap `send` and add headers on `http.response.start`. Behaviour stays identical.
- Add a `Server-Timing` header with the total time, and the time and call count spent in VictoriaMetrics and ClickHouse:
  - collect these through a `ContextVar` that `MetricsClient._get` and `ClickHouseLogStore._query` add to;
  - log a warning line for requests slower than `SENTINEL_SLOW_REQUEST_MS` (default 1000), with the route and those numbers.

  This is how we will see where the time goes on the real VMs.

**Tests:**
- gzip on a large response, none on a small one.
- The headers above.
- `Server-Timing` is present.
- The existing security-header tests pass unchanged.

### A7. Small database and payload fixes

1. **Migration `0021_pack_facts_kind_index.py`:** `ix_pack_facts_kind` on `pack_facts(kind)`. Also add `index=True` to the `kind` column in `packs/facts.py`, so SQLite `create_all` matches.
2. **`/api/problems`:**
   - Add `limit: int = Query(200, ge=1, le=1000)` and `cursor` (offset), and return `next_cursor`.
   - Open problems always come first.
   - Callers that need everything (`ImpactView`, `IncidentsView`) page through it. Default behaviour for 200 rows or fewer is unchanged.
3. **`InventoryStore.current`:** build the cache key from `(self._version, env)` only. Add `InventoryStore.touch()`, which bumps `_version`, for the tests and admin tools that edit the dicts in place. Search the tests for in-place edits (`inv.apps[` assignments, `.components[` assignments) and call `touch()` after them.
4. **`Scope.of(inv)`:** cache it per inventory object (`weakref.WeakKeyDictionary`). `series_filter(scope)` gets the same per-scope cache. Today both are rebuilt for every request, and on 1,950 hosts the regex strings are about 40 KB.

**Tests:** migration up and down on PostgreSQL in CI where available (SQLite create_all otherwise); problems paging; `touch()`; Scope cache hit.

### A8. Small endpoints the UI shell needs at once

Add `GET /api/bootstrap`. It returns in one call what the shell fetches separately today:

```json
{"user": {...}, "environments": ["prod","staging","stg_demo"], "ui_max_phase": 3,
 "views_off": [...], "views_off_detail": {...}}
```

- Reuse the code of `/api/auth/me`, `/api/ping` and `/api/ui-config`, and keep those three endpoints for existing callers and tests.
- `environments` is computed **live** from `allowed_environments(settings)` intersected with the user's allowed list. Today the list is frozen in the session cookie at login, so a new environment only shows after the user signs in again.

**Test:** `tests/api/test_bootstrap.py`.

---

## Part B: Front end

### B1. One query cache for the whole UI

**Files:** `package.json`, `src/main.tsx`, `src/api/queryClient.ts` (new), `src/shared/useApi.ts`

- Add `@tanstack/react-query`. Create the client with these defaults:

  ```ts
  new QueryClient({ defaultOptions: { queries: {
    staleTime: 15_000,          // matches the server cache
    gcTime: 10 * 60_000,
    refetchOnWindowFocus: true,
    retry: 1,
  } } })
  ```

- Wrap `<App/>` in `<QueryClientProvider>` in `main.tsx`.
- `queryFn` for a path: `apiFetch(path, { signal })`, then the same `readApiError` handling as today. Pass the `AbortSignal` through `apiFetch`, which already spreads `init`.
- **The query key always includes the environment:** `["api", getEnv(), path]`. Export a helper `apiKey(path)`.
- **Rewrite `useApi` on top of `useQuery` and keep its return type**, so the ~30 views that use it need no change:

  ```ts
  { data, error, loading /* true only while there is no data yet */, fetching, degraded, reload }
  ```

  - `loading` means "nothing to show yet" (`isPending`).
  - `fetching` is a background refresh.
  - Previous data stays on screen during a refetch (`placeholderData: keepPreviousData` for paths that change with filters, such as Logs).
  - `deps` is no longer needed: the path is the key. Keep the parameter for compatibility, mark it `@deprecated`, and remove its uses in B4.
- After a successful write (POST, PUT, PATCH or DELETE), call `queryClient.invalidateQueries({ queryKey: ["api", getEnv(), "/api/<area>"] })`. The `reload()` calls in views keep working.

**Tests:**
- Update `useApi.test.tsx` with a `QueryClientProvider` wrapper in `src/test/setup.ts`, or a `renderWithClient` helper.
- Add tests: cache hit on remount (one fetch for two mounts); env in key (switching env fetches again); an error keeps the last good data and shows the error.

### B2. Layout first, tiles fill in

**Files:** `src/shared/ViewFrame.tsx`, `src/shared/Skeleton.tsx` (new), `src/shared/Tile.tsx` (new), `src/shared/StatTile.tsx`, `src/index.css`

**`ViewFrame`** always renders its title, actions and children:
- remove the `loading ? "Loading…" : children` branch;
- keep the `loading` prop so callers compile, but have it only show a thin progress bar under the title;
- the error and degraded banners stay.

**`Skeleton`:**
- `<Skeleton width height radius />`, a grey block with a CSS shimmer (`@keyframes` in `index.css`, using `var(--line)` and `var(--panel)`);
- turned off when `prefers-reduced-motion: reduce` is set;
- `aria-hidden`, plus `role="status"` text "Loading" for screen readers on the tile container.

**`Tile`:**

```tsx
<Tile title="Open problems" state={q} minHeight={120} empty="No open problems">
  {(data) => <ProblemsTable rows={data.problems} />}
</Tile>
```

- `state` is a `useApi` result.
- While `loading`, it renders the title and a skeleton of `minHeight`.
- On error, it renders the title and an inline error with a **Retry** button (`reload`).
- When data is empty (the caller's `isEmpty(data)` returns true), it renders `EmptyState`.
- Otherwise it calls `children(data)`.
- `minHeight` stops the page from jumping when data arrives.

**`StatTile`:**
- Gets `loading?: boolean`. When it is true, the value is a `Skeleton` (width 60, height 24), not "No data".
- "No data" only shows when loading has finished and the value is null.

**`DataTable`:**
- Gets `loading?: boolean` and `skeletonRows = 5`, which render grey rows with the real column headers.
- Gets `pageSize?: number` (default none). When set, it shows that many rows with Prev and Next buttons and a "1–100 of 1,950" label. Use `pageSize={100}` on Hosts.

**Tests:** for each new component, the loading, error with retry, empty and data states. `StatTile` shows a skeleton, not "No data", while loading.

### B3. No full-page waits on route change or env switch

1. **`App.tsx`:**
   - Replace the Suspense fallback text with a `RouteSkeleton`: a title bar skeleton plus a 4-tile skeleton grid inside `main`. The header and menu are outside Suspense and never blank.
   - Remove the separate `/api/ui-config` fetch in `ViewRouter`. Use the shared `useBootstrap()` from B5.
2. **`Layout.tsx`:**
   - Remove `key={env}` from `<main>`. The env is in every query key (B1), so a switch shows the cached data of that environment at once, or skeletons, and then the fresh data.
   - Views that keep env-dependent local state, such as selected rows, must reset it from a `useEffect` on `env`. Search for `useState` that holds an id from the data (AppPage `selectedGroup`, IncidentsView `selectedId`, LogsView filters) and reset those.
   - Export `useEnv()` from a small `EnvContext` so views can read the current env.
3. **Show the PROD/STG/DEMO colour** as a 3 px top border on `main`, so the colour of the environment is always visible.

**Tests:** `Layout` no longer remounts its children on env switch (a child's mount counter stays 1); `RouteSkeleton` is shown for a lazy route.

### B4. Move every hand-written fetch to `useApi`, one tile per query

Convert each of these from `useState` + `useEffect` + `apiFetch` to `useApi` + `Tile` / `StatTile` / `DataTable loading`. The rule for every view:

- **The page frame and every tile render on the first paint.**
- **Each tile waits only for its own query.**
- No component returns a page-wide "Loading…" any more.

| File | Today | Change |
|---|---|---|
| `views/home/HomeView.tsx` | waits for `/api/health` or `/api/estate` | Totals row = 5 `StatTile`s from estate. App grid = estate, with health as the fallback while estate loads (keep the existing normalisation). Topology tile separate. Filters render at once. |
| `views/home/useHealth.ts` | `setInterval` 15 s | `useApi("/api/health")` with `refetchInterval: 15_000`; polling pauses when the tab is hidden (React Query default) |
| `views/home/Topology.tsx` | own fetch | `useApi("/api/topology")` in a `Tile` with `minHeight` |
| `views/apps/AppsList.tsx` | own fetch, empty table while loading | `useApi("/api/apps")`, `DataTable loading` |
| `views/apps/AppPage.tsx` | waits for `/api/apps/{app}` before anything | Header: the name from the cached `/api/apps` list (`queryClient.getQueryData`), else the `app` id. Status pill skeleton. Tabs render at once. Key signals, golden signals, components, logs and changes are separate tiles with their own queries. `/api/excel-dashboards` and `/api/actions/catalogue` move to `useApi` (shared cache with their own views). |
| `views/apps/JenkinsOps.tsx` | own fetch | `useApi` + `Tile` |
| `views/hosts/HostsList.tsx` | own fetch | `useApi("/api/hosts")`, `DataTable loading pageSize={100}` |
| `views/hosts/HostPage.tsx` | waits | header from route param; tiles per section |
| `views/databases/DatabasesView.tsx`, `views/problems/ProblemsView.tsx`, `views/security/SecurityView.tsx`, `views/slos/SlosView.tsx`, `views/status/StatusView.tsx`, `views/management/ManagementView.tsx`, `views/changes/ChangesView.tsx`, `views/collectors/CollectorsView.tsx`, `views/settings/SettingsView.tsx`, `views/approvals/ApprovalsView.tsx`, `views/settings/FeaturesView.tsx` | own fetch or "Loading…" | `useApi` + `Tile` / `DataTable loading`. Writes call `reload()` or invalidate. |
| `shared/ScopedLogs.tsx`, `shared/ScopedChanges.tsx` | own fetch | `useApi`, skeleton rows |
| `views/logs/LogsView.tsx` | 3 queries already, but one `ViewFrame loading` | Volume chart, facets and lines each in their own tile; filters render at once; `keepPreviousData` while filters change |
| Views that already use `useApi` + `ViewFrame loading` (AlertsView, FixActionsView, MetricsView, PlatformHealthView, DashboardPage, WorkloadPage, etc.) | the whole page waits for the first query | Remove `loading=` from `ViewFrame`. Wrap each query's section in a `Tile`. |

- Leave POST-only actions (AiPanel, AskView, useFixRun, FixRequestButton, login) on `apiFetch`.
- `AccessAuditView` "load more" keeps `apiFetch` for the next page but stores rows through `useInfiniteQuery`.

**Tests:**
- Update the existing view tests. Each must still find the same text once data arrives.
- Add one test per converted view: a header and at least one skeleton are present **before** the fetch promise resolves.
- `test_screens_*` and Playwright specs must pass.

### B5. Shell config fetched once

New `src/shell/useBootstrap.ts`:
- `useApi("/api/bootstrap")` with `staleTime: 60_000`.
- On `sentinel:switches-updated`, invalidate it.
- `useNavConfig` reads `maxPhase` and `viewsOff` from it. Keep the props override for tests.
- `ViewRouter` reads `views_off_detail` from it.

`AuthGate` / `useSession`:
- Seed the query cache with `/api/auth/me` data, so views that ask for `me` (AlertsView, FixActionsView, DashboardPage, AccessAuditView) get it from cache with no extra request.
- Or better, have those views call `useSession`-provided user context. Pick **one** of these; recommended: a `UserContext` from `AuthGate`, and remove the 4 `useApi("/api/auth/me")` calls.

**Test:** on start, `/api/ui-config` and `/api/ping` are not fetched; `/api/bootstrap` is fetched once.

### B6. Prefetch the next page

New `src/shell/prefetch.ts`:

```ts
// Route id -> the lazy import and the API paths its first screen needs.
export const VIEW_PREFETCH: Record<string, { chunk: () => Promise<unknown>; paths: string[] }> = {
  home: { chunk: () => import("../views/home/HomeView"), paths: ["/api/estate", "/api/health", "/api/topology"] },
  apps: { chunk: () => import("../views/apps/AppsList"), paths: ["/api/apps"] },
  hosts: { chunk: () => import("../views/hosts/HostsList"), paths: ["/api/hosts"] },
  // ... one entry for each nav id. Paths must equal what the view calls (a test checks this).
};
export function prefetchView(id: string, qc: QueryClient): void  // import the chunk + qc.prefetchQuery each path
```

- `Sidebar` and `QuickSearch` call `prefetchView` on `onMouseEnter` and `onFocus` of each link, debounced 80 ms.
- After sign-in, when the browser is idle (`requestIdleCallback`, with a `setTimeout` 2 s fallback), import **all view chunks**. They total about 250 KB before gzip.
- Prefetch **data** only for Home, Applications and Problems.
- Move the lazy imports in `App.tsx` to use the same `chunk` functions, so there is one list.

**Tests:**
- `prefetch.test.ts`: every `NAV` id has an entry.
- For three views, the prefetched paths match the paths the view requests: render the view with a fetch spy and compare.

### B7. Charts and big lists

- `TimeSeries` (uPlot):
  - create the plot once per mount and call `setData` on updates instead of re-creating it (check the current code: if it re-creates on every data change, change it);
  - memoise the series arrays with `useMemo`.
- `DataTable`: memoise the sort with `useMemo([rows, sortKey, sortDir])`.

### B8. What "fast" means: budgets checked by Playwright

New `e2e/perf.spec.ts`, run against the API with the stg_demo data (Part C):
- For each nav id (36 once the old Demo view is removed in C8):
  - navigate from Home by clicking the menu link;
  - assert the view's `h2` is visible within **300 ms** of the click;
  - assert no element with `data-skeleton` remains after **3 s**.
- Then navigate back to the previous view and assert its data is visible within **300 ms**, served from cache.
- Record the timings in a JSON file under `test-results/perf.json`, so runs can be compared.

---

## Part C: stg_demo, sample data for end-to-end checks

### C0. Design in one paragraph

stg_demo is a **third environment** next to PROD and STG. It shows in the header toggle as **DEMO** (purple) only when `SENTINEL_DEMO_ENV=true`.

Its apps, components, servers, node groups, shared items, fix actions, Avi, NAS and Kubernetes entries come from a separate folder, `inventory-demo/`, whose items all have `env: stg_demo` and ids starting with `demo-`. Because of that, the PROD/STG filtering that already exists (`filter_inventory`, `Scope`, `series_filter`) keeps demo data out of PROD and STG with no endpoint changes.

The data itself comes from three places:

- **Metrics:** a worker job, `demo_feed`, writes realistic series for every demo item into VictoriaMetrics every 60 s, with 30 days of back-fill on first run. All of them carry `sentinel_env="stg_demo"`.
- **Logs:** an in-process `DemoLogStore` generates log lines on request. ClickHouse does not run on the Windows laptop, and log data must not be invented inside the real store.
- **Database rows:** `sentinel demo seed` writes rows (problems, alerts, changes, approvals, maintenance, facts, runs, audit and so on), all tied to demo components or marked `demo-`.

Turning it off is `SENTINEL_DEMO_ENV=false` plus `sentinel demo purge`.

**Safety:** the worker never loads `inventory-demo/`. Its VictoriaMetrics client excludes `sentinel_env="stg_demo"` series. So no probe, SSH, WinRM, ServiceNow incident, email, page or fix action can ever target a demo item.

### C1. Settings and environment names

1. **`config.py`:**
   - `environment` stays `Literal["prod","staging"]`.
   - `environments: list[Literal["prod","staging","stg_demo"]]`.
   - Add `demo_env: bool = False`, `demo_inventory_dir: Path = Path("../inventory-demo")`, `demo_backfill_days: int = 30` and `demo_feed_interval_s: int = 60`.
2. **`envscope.py`:**
   - `ENV_NAMES = ("prod", "staging", "stg_demo")`.
   - Add `DEMO_ENV = "stg_demo"`.
   - `allowed_environments` adds `stg_demo` at the end **only** when `settings.demo_env` is true, and drops it otherwise, even if it is listed in `environments`.
3. **`inventory/models.py`:** `EnvName = Literal["prod", "staging", "stg_demo"]`.
4. **`main.check_startup`:** when `environment == "prod"` and `demo_env` is true, add the problem `"demo_env must be false in prod"`. It blocks start in prod.
5. **`setup_check.py`** lists `SENTINEL_DEMO_ENV` with its current value.
6. **`sentinel.dev.env`** gets `SENTINEL_DEMO_ENV=true`. `config/sentinel.env.example` gets `SENTINEL_DEMO_ENV=false`, with a comment saying turn it on for validation on STG only.

**Tests:** allowed list with the flag on and off; prod start refused; `stg_demo` sent in the header is ignored when the flag is off (falls back like any unknown env).

### C2. The demo inventory and how it is loaded

**New folder `inventory-demo/`** (next to `inventory-example/`), with the same layout: `apps/*.yaml`, `hosts/*.ini`, `shared.yaml` and `correlation.yaml` (copied). Its contents:

- **One demo app per real app pack**, so every pack-specific tab and signal shows: `demo-jenkins` (`pack: jenkins`, with Operations Center + 3 controllers + agent groups), `demo-bitbucket`, `demo-artifactory`, `demo-teamcity`, `demo-fortify`, `demo-sonarqube`, `demo-github`, `demo-nexusiq`.
- **One app with no pack** (`demo-imagebuilder`), for the generic signals.
- **Every component kind** the models allow (server, url, database, avi_vs, nas_share, k8s workload, custom check and so on). Read `inventory/models.py` for the list and use each at least once.
- **Statuses across the range:**
  - at least one component per status (healthy, warning, critical, no_data, maintenance, disabled);
  - one app switched off with `enabled: false`;
  - one node group below its warn threshold and one below crit.
- **Shared items** (LDAP, NAS, a k8s cluster) used by 2 or more demo apps, so the dependency map, shared-suspect and drift panels have content. Add one `mounted_by` entry.
- **Fix actions** on 3 components (`fix_actions` as in the real YAML), pointing at Jenkins job names starting with `DEMO-`. The demo guard in C6 stops them from running.
- **About 120 demo hosts in `hosts/*.ini`**, with `ansible_host=` IPs from 198.51.100.0/24 (TEST-NET-2, never routable). Include `os` values for Windows and RHEL, so the OS columns show.
- Every item gets `env: stg_demo`. App-level `env: stg_demo` is enough because children inherit it.

**Loading (API only):**
- `InventoryStore` gets `extra_dirs: list[Path] = []`. `reload()` loads each directory with the existing code and merges the results.
- A duplicate app id across directories is a load error, the same as a duplicate within one directory.
- `main.create_app` passes `[settings.demo_inventory_dir]` only when `demo_env` is true.
- `worker.py`, `cli.py`, `launch.py` and `setup_check.py` do **not** pass it. Add a comment at each of those calls saying why.
- `sentinel inventory check --dir inventory-demo` must pass. Add it to `tests/inventory/test_demo_inventory.py`.

### C3. Demo metrics: the `demo_feed` job

**New package `sentinel/demo/`.** Replace today's `demo/data.py`; see C8.

**`sentinel/demo/catalog.py`** has one entry for every metric name that any API, pack signal, golden signal, alert rule or Excel dashboard reads.
- Each entry is a generator: `(item, t) -> list[Sample]`, with value shapes that make sense (daily sine plus noise for CPU and latency, steps for counts, monotonic counters for `*_total`, 0/1 for `up`).
- Values are deterministic: seed a `random.Random` with `hash((metric, item_id, minute))`, so repeated runs give the same picture.
- Per-component "story" settings in a small table at the top of the file decide which components are warning or critical:
  - `demo-artifactory/db` disk at 91 %, with a forecast of full in 6 days;
  - `demo-jenkins` controller-2 offline;
  - an Avi VS with 1 of 3 pool members down;
  - a NAS share at 87 % with high latency;
  - one certificate expiring in 9 days and one licence in 25 days;
  - one host with CPU at 95 %;
  - one URL check failing with reason `timeout`.

**`sentinel/demo/feed.py`:**

```python
def demo_feed(ctx: JobContext) -> None:
    """Write one minute of demo series for every item in inventory-demo/. On the first run
    (no sentinel_demo_feed_last_run series yet) back-fill demo_backfill_days at 5-minute steps,
    in batches of 50k samples, so charts, capacity forecasts and SLOs have history."""
```

- It loads its own `InventoryStore(settings.demo_inventory_dir)` and caches it per run.
- Every sample gets the labels the real collectors use (`sentinel_component`, `sentinel_app`, `host_name`, `group`, `state` and so on) **plus** `sentinel_env="stg_demo"`.
- It also writes `sentinel_component_status` and `sentinel_group_members` itself. The worker's `evaluate_status` and `groups` jobs never see demo items (C2), so nothing else would write them.
- **Register it** in `jobs/registry.py default_jobs()` as `Job("demo_feed", settings.demo_feed_interval_s, demo_feed)`, but only when `settings.demo_env` is true. `default_jobs` needs the settings: pass them or filter in `worker.py`. Use the same approach as other optional jobs; check how `ui_max_phase` or the collector switches are handled and match it.
- **Coverage test** `tests/demo/test_catalog_coverage.py`: grep `sentinel/api/**/*.py`, `sentinel/packs/**/*.py`, `sentinel/health/default_rules.py` and `sentinel/exceldash/**/*.py` for metric names (the same regex as in this review: quoted identifiers used in `instant(`, `range(`, `scoped_*` and `promql=`). Assert each one is in the catalog. This stops new views from silently showing "No data" in stg_demo.

### C4. Keeping demo series away from real work

1. **`MetricsClient`** gets `exclude_env: str | None = None`.
   - When set, every query also carries the matcher `sentinel_env!="<value>"`.
   - With no other extra filters, it goes as `extra_filters[]={sentinel_env!="stg_demo"}`.
   - With scope filters (A3), add the matcher to **each** `or` branch of the one combined selector: `{a1, sentinel_env!="stg_demo" or b1, sentinel_env!="stg_demo"}`. Implement it as an optional argument of `combine_selectors`. VictoriaMetrics has no brackets inside a selector, so the matcher must be repeated per branch.
2. **`worker.py`** builds its `MetricsClient` with `exclude_env="stg_demo"`. Alert rules, correlation, predictions, fleet and capacity jobs then never see demo series.
3. **API:**
   - **When the request env is `stg_demo`:** `series_filter(scope)` returns the demo scope's selectors (demo components, hosts and apps), each with `sentinel_env="stg_demo"` added.
   - **When the request env is prod or staging:** each selector gets `sentinel_env!="stg_demo"`.
   - Endpoints that call `metrics.instant(...)` **without** scope filters (health, estate, hosts, topology, platform and others; find them all with `grep -n "metrics.instant(\|metrics.range(" sentinel/api`): wrap `app.state.metrics` in `EnvGuardedMetrics`. This small proxy class lives in `sentinel/demo/guard.py` and has the same methods as `MetricsClient`. It adds the env matcher from `current_env` to every call that has no `extra_filters`, so no endpoint can leak.
4. **Tests** (`tests/demo/test_isolation.py`):
   - With demo data loaded in a fake VictoriaMetrics, PROD and STG responses of every GET in `VIEW_APIS` (Appendix A) contain no id starting with `demo-` and no `198.51.100.` IP.
   - A stg_demo response contains no non-demo id.
   - The worker `MetricsClient` sends the exclude matcher.

### C5. Demo logs

**`sentinel/demo/logs.py`, class `DemoLogStore`**, implements the `LogStore` protocol plus `pattern_counts` (A4):

- It generates lines on demand for demo components and hosts. Each line is deterministic from `(component, minute, n)`, at 20 to 200 lines per component per hour.
- Levels are mixed (mostly INFO, some WARN, few ERROR). Messages match each demo app's `log_patterns`, so pattern counts are not zero.
- It honours every `LogQuery` field (start, end, app, component, host, min_level, text, limit, components).
- `volume` and `facets` are computed from the same generator, so the numbers agree with the lines.
- `main.py` wraps `app.state.log_store` in `EnvRoutedLogStore(real, demo)`, which picks the demo store when `current_env.get() == "stg_demo"` and the real one otherwise.
- The worker is not changed: AI log analysis and drain3 jobs never read demo logs.

**Tests:** filters respected; volume total equals the search count for the same query with a big limit; the PROD request never reaches `DemoLogStore`.

### C6. Demo database rows: `sentinel demo seed` and `sentinel demo purge`

**Add to `cli.py`:** `sentinel demo seed [--env-file sentinel.dev.env] [--reset]` and `sentinel demo purge`. The code goes in `sentinel/demo/seed.py`.

**Rules for every seeded row:**
- Its primary key or name starts with `demo-`. This is what `purge` uses.
- It points at demo components, CIs (`DEMO-CI-...`) or apps, so the existing scope filters hide it from PROD and STG.
- Timestamps are relative to "now" at seed time.
- `--reset` purges first, so dates are fresh.
- Seed through the same model classes the app uses. Never write raw SQL.
- **Seeding refuses to run** when `settings.environment == "prod"` or `demo_env` is false.

**What to seed** (read each model for its fields; fill **every** column the UI shows):

| Table / source | Rows | Shows on |
|---|---|---|
| `problems` | 6: 2 open (one P1 across 2 apps through a shared NAS, one P2), 4 closed with verdicts (`confirmed`, `wrong_root`), candidates, `likely_change` set on one, folded alerts | Home, Problems, Impact map, Incidents, Similar incidents |
| `alerts` | 15: open and ended, all severities, 2 acknowledged, 1 escalated | Alerts & on-call, Home |
| `oncall_shifts` | 14 days for region `DEMO` | Alerts & on-call. Set `SENTINEL_ONCALL_REGION` in the dev env only if it is not already set; otherwise seed rows for the configured region with names `demo-...` |
| `changes` | 10: past and upcoming, CIs on demo components, one inside a problem's window | Changes & maintenance, App changes tab, correlation evidence |
| `maintenance_windows` | 3: past, active now, upcoming | Maintenance windows, statuses |
| `requests` (approvals) | 4: pending operator, pending manager, approved, rejected; one emergency override | Approvals, Fix actions |
| `action_runs` | 3: success, failed, running | Fix actions |
| `pack_facts` | versions (with one host on an old version), licences, certs (9 and 25 days), counts (repositories, projects, controllers) | Versions & drift, Certificates & licences, Applications size column, Home next expiry |
| `cve_findings` | 5 across severities on demo hosts | Security & EOL |
| `host_changes` | 4 | Host page, correlation |
| `discovered_links` | 6 Avi pool members and NAS mounts | Inventory map, drift |
| `agents` | about 120, with 3 stale and 2 on old versions | Collectors & agents |
| `baselines`, `log_patterns` | as the predict jobs would write them for demo components | Capacity, Logs patterns |
| `audit_events` | 20 with actor `demo-seed` | Access & audit |
| `dashboards` | 2, ids and names `demo-...` | Dashboards, Metrics explorer |
| `alert_rules` | 3 custom rules scoped to demo components | Alert rules |
| report schedules | 2 named `demo-...` | Scheduled reports |
| Excel dashboards | one `<app>.xlsx` for `demo-jenkins` and `demo-artifactory` in `excel-dashboards-demo/`. Generate them with `backend/scripts/make_excel_example.py` adapted, and load that folder only when `demo_env` is true | App dashboards |

**Tables that are not scoped by environment today:** `dashboards`, `alert_rules` with global scope, report schedules, `audit_events` and `oncall_shifts`.
- Add one helper, `sentinel/demo/guard.py`, with `hide_demo(rows, key)`: it drops rows whose key starts with `demo-` unless `current_env.get() == "stg_demo"`, and in stg_demo keeps only those.
- Apply it in those five list endpoints only.
- Test it in `test_isolation.py`.

**Settings rows:** do not seed. Settings are shared and real.

**ServiceNow, email and fix actions:**
- In `actions/runner.py` and the ITSM client entry points, refuse anything whose component id or CI starts with `demo-` / `DEMO-`.
- Raise a clear `DemoActionBlocked` and show "Demo item: not run" in the UI.
- Test it.

### C6b. Sample data for correlation, the dependency map, drift and the new Correlation view

Added 2026-12-05. A separate thread is building a new Correlation view. It shows the layered app → component → server/VIP/NAS → shared chain, root-cause candidates with scores, a timeline with changes, and the blast radius. The view is built (view id `correlation`, `frontend/src/views/correlation/CorrelationView.tsx`). It reads `/api/problems` for the list and `GET /api/correlation/{problem_id}` for one problem (`backend/sentinel/api/correlation.py`), which builds the chain from the dependency map and reads the problem's alerts, changes and host changes. The Inventory page reads `/api/inventory/map` and `/api/inventory/drift`. The demo data must fill every part of them. Seed through `sentinel/demo/seed.py`, like the rest of C6.

**1. Problems with ranked candidates.** Write the rows in the shape the correlate engine writes (`correlate/engine.py`: `Candidate(component_id, score, reasons)` stored as dicts in `ProblemRow.candidates`). Build the candidates by running the real engine over seeded alerts where you can, so scores and reasons are real; only hand-write a field when the engine cannot produce it. Cover each case:

| Demo problem | root / layer | Candidates (score order) | Must show |
|---|---|---|---|
| `demo-prb-nas` (open, P1) | `shared/demo-nas-filer` / storage | the shared NAS (reason `shared_suspect`), then `demo-artifactory/db`, then `demo-jenkins/controllers` | `affected_apps` = 2 apps, `at_risk_apps` = 1 more app that mounts the same share (blast radius) |
| `demo-prb-change` (open, P2) | `demo-bitbucket/app` / app | the component with reasons `started_first` and `servicenow_change` | `likely_change` = a seeded change whose `actual_start` is 6 minutes before `started_at` |
| `demo-prb-vip` (closed, verdict `confirmed`) | the `avi:` VS / edge | VS first (reason `vip_vs_local`), pool member host second | timeline entries before and after |
| `demo-prb-host` (closed, verdict `wrong_root`) | a host / host | host first, reason `host_file_change` | linked `host_changes` row |
| `demo-prb-ldap` (closed) | `shared/demo-ldap` / network | shared LDAP | 3 apps affected, alerts folded (`folded_alerts` 7) |

`alerts` on each problem lists real seeded alert ids. Each alert's `started_at` is spread over 2 to 10 minutes, so the timeline has an order.

**2. Changes on the timeline.** At least one seeded change is inside each open problem's window. One is outside it (so the view's window filter can be checked), and one is upcoming. Their CIs are the demo components' `snow_ci`.

**3. Dependency map (`/api/inventory/map`).** `inventory-demo/` must give the map every node kind that `inventory/depmap.py` builds:
- `app:`, `<app>/<comp>`, `group:<app>/<grp>`, `host:`, `avi:`, `nas:` and `shared/`;
- a NAS share with `mounted_by`, and one without it, so the probe `nas_paths` rule is used;
- an Avi VS fronting a component in two apps;
- a host listed under two apps;
- a node used by 2 or more apps but not in `shared.yaml`, so `auto_shared` shows.

**4. Discovered links (`discovered_links`).** The table's id is `source|src|dst|kind`, not `demo-…`. So `purge` deletes rows whose `src` or `dst` contains `demo-`, or whose host is a `198.51.100.` IP. Seed:
- Avi `routes_to` links from each demo VS to its pool members, with `last_seen` now;
- one member that is in no hosts file → `avi_member_not_in_inventory`;
- one member listed only under another app → `avi_member_other_app`;
- one demo VS with no `routes_to` links → `avi_vs_no_members`;
- one link with `last_seen` older than `correlation.yaml` `link_max_age_days` → `stale_link`.

**5. Drift (`/api/inventory/drift`).** Besides the links above, seed `agents` rows for demo hosts with state `silent` (2) and `never_reported` (1).

`agent_unknown_host` only shows in the install's default environment (`inventory.is_default_env`), so it cannot appear in stg_demo. List it in `docs/demo-field-checklist.md` as "not shown in stg_demo, by design" instead of seeding around the rule.

**6. Tests.** Extend `tests/demo/test_every_view_has_data.py`:
- `/api/inventory/map` has at least one node of each kind in item 3;
- `/api/inventory/drift` has at least one finding of each kind in items 4 and 5;
- every open demo problem has 2 or more candidates with descending scores, a non-empty `at_risk_apps` (P1) or `likely_change` (P2), and alert ids that exist;
- `GET /api/correlation/demo-prb-nas` has nodes in all four layers (`chain.layers`), a node with role `root`, 2 or more `candidates`, a `timeline` with at least one `alert` and one `change`, and a non-empty `blast_radius`.

The view is already in `VIEW_PREFETCH` and the menu (Overview, after Impact map). Add its route (`/correlation`) to `e2e/demo.spec.ts`, and `"/api/correlation"` to Appendix A.

**Status (2026-12-05, done by Claude).** Implemented in `sentinel/demo/correlation_seed.py`, called from `seed_demo`; tests in `tests/demo/test_correlation_demo.py`. Differences from the table above: the shared ids are the demo inventory's own (`shared/demo-nas-emea`, `shared/demo-corp-ldap`); closed problems use status `resolved`, like the engine; `demo-prb-nas` comes from the shared NAS rule, so its lower candidates are the alerting components. `demo-prob-1` and `demo-prob-2` were replaced by these; `demo-prob-3..6` stay as history. The inventory got VS names on the `avi_vs` components, a quality VS shared by SonarQube and Nexus IQ, a VM listed under both, and probe `nas_paths` on Artifactory. The worker's alert, escalation and correlate jobs now skip `demo-*` alerts and problems.

### C7. Header, banner and switch

- **`EnvSwitch`:**
  - label `DEMO` and title "Sample data for validation (stg_demo)";
  - active background `var(--demo)`. Add `--demo: #7c3aed` to light and dark in `index.css`, and check that the contrast of white on it is at least 4.5:1.
  - It shows only when `/api/bootstrap` lists `stg_demo`.
- **`Layout`:** when env is `stg_demo`, show a slim banner at the top of `main`: "Sample data (stg_demo). Nothing here is real, and actions are not run."
- **Features page:** no extra switch. The on/off is `SENTINEL_DEMO_ENV` because it changes what the worker runs, and the Features page cannot change worker jobs safely. Say this in `docs/RUNBOOK.md`.

### C8. Replace the old demo view

The old `Demo mode` view (`views/demo/DemoView.tsx`, `api/demo.py`, `demo/data.py`, `tests/test_demo.py`, the `demo` nav item and its `view_gate` entry) serves a few fixed JSON blocks. stg_demo replaces it with the real screens.

- Copy the 4 files to `/mnt/project-files/sentinel/removed-2026-12-05/` first. On the laptop that is `C:\Users\sspra\OneDrive\Desktop\iosph2\_removed\2026-12-05\`.
- Then delete them, and remove `demo` from `nav.ts`, `ALL_NAV_IDS`, `App.tsx`, `API_VIEWS` and any switch defaults.
- **Ask Praveen before deleting** if this plan is run without his go-ahead on this point.

### C9. End-to-end validation with stg_demo

1. `tests/demo/test_every_view_has_data.py`:
   - seed into SQLite;
   - use a fake VictoriaMetrics that answers from a dict built by running `demo_feed` once with its samples captured;
   - use the `DemoLogStore`;
   - call every GET in `VIEW_APIS` (Appendix A) with `X-Sentinel-Env: stg_demo`;
   - assert that no top-level list is empty, no `status` is `no_data` except the one component meant to be `no_data`, and no `degraded: true`.

   The fake VictoriaMetrics only needs exact-name lookups plus the `{__name__=~"a|b"}` form. **Do not** write a PromQL engine. For aggregated queries (A3), make the fake return pre-aggregated values keyed by the exact query string, built from the catalog's own aggregation helper.
2. `e2e/demo.spec.ts` (Playwright, with the real dev stack: `sentinel-launch --env sentinel.dev.env all`, `sentinel demo seed --reset`, and VictoriaMetrics running):
   - switch to DEMO;
   - visit all 36 views and the detail pages (one app per pack, one host, one database, one k8s cluster, namespace and workload, one dashboard);
   - assert no "No data", no empty state and no skeleton after 5 s;
   - save a full-page screenshot per view to `test-results/demo/`.
3. **Field checklist:** `docs/demo-field-checklist.md` lists every view with its tiles and fields, and a column for "seen with demo value". Praveen ticks it off while looking at the screenshots. Generate the first version from the views' column definitions and tile titles.

### C10. Turning it off after validation

1. Set `SENTINEL_DEMO_ENV=false` and restart the API and worker. The DEMO button, `demo_feed` and the demo inventory disappear.
2. Run `sentinel demo purge`. It deletes all `demo-` rows and the demo Excel folder entries.
3. For the series in VictoriaMetrics, call `/api/v1/admin/tsdb/delete_series?match[]={sentinel_env="stg_demo"}` on each node. `purge` does this when `--metrics` is given, and prints what it deleted.
4. Write these steps in `docs/RUNBOOK.md` under "Demo data".

**Test:** `purge` leaves no row with a `demo-` key in any table; running `purge` twice is harmless.

---

## 2. Order of work and checkpoints

| # | Steps | Checkpoint |
|---|---|---|
| 1 | A1, A6 (Server-Timing first), dev env 127.0.0.1 | Laptop: every page answers in under 2 s even with VictoriaMetrics stopped. Send Praveen the Server-Timing numbers of Home, App page, Hosts and Logs. |
| 2 | A2, A3, A4, A5, A7, A8 | Back-end suite green; call counts as in A2; `/api/hosts` gzip size under 80 KB at 2,000 hosts |
| 3 | B1, B2, B3, B5 | Every view shows its frame on first paint; env switch does not blank the page |
| 4 | B4, B6, B7 | No "Loading…" text left: `grep -rn "Loading" src --include=*.tsx` only in `Skeleton` / `RouteSkeleton` aria text |
| 5 | C1, C2, C3, C4 | `test_isolation.py` green; `inventory check` green on `inventory-demo/` |
| 6 | C5, C6, C7, C8 | `test_every_view_has_data.py` green |
| 7 | B8, C9 | Playwright perf and demo specs green; screenshots + checklist to Praveen |

After each checkpoint: run all suites, and update `Details.md` with `make_details.py`.

## 3. Do not do

- Do not add Redis, a CDN, a service worker or another state library. The cache in A5 and React Query are enough at this scale (one API per site, about 50 admin users).
- Do not make endpoints `async def` while they call sync clients. That would block the event loop. The threadpool plus A2's fan-out is the right model here.
- Do not cache per-user or write endpoints (A5 list).
- Do not let any demo code path reach the worker's collectors, ServiceNow, SMTP or Jenkins.
- Do not change response shapes. Add fields only.


## Appendix A. `VIEW_APIS`: the GET paths the views call

Put this list in `backend/tests/demo/view_apis.py` as `VIEW_APIS`. Fill `{app}` and `{host}` with one demo id each. HealthChecksView calls `/api/journeys/{app}` (the bare `/api/journeys` is a 404), so use `/api/journeys/{app}` with a demo app that has a journey.

- `/api/auth/me`
- `/api/ui-config`
- `/api/ping`
- `/api/health`
- `/api/estate`
- `/api/topology`
- `/api/apps`
- `/api/apps/{app}`
- `/api/apps/{app}/key`
- `/api/hosts`
- `/api/hosts/{host}`
- `/api/databases`
- `/api/checks`
- `/api/journeys/{app}`
- `/api/logs`
- `/api/logs/facets`
- `/api/logs/volume`
- `/api/alerts/rules`
- `/api/inbox`
- `/api/oncall/current`
- `/api/maintenance`
- `/api/platform`
- `/api/collectors`
- `/api/inventory/files`
- `/api/inventory/drift`
- `/api/inventory/map`
- `/api/changes`
- `/api/approvals`
- `/api/problems`
- `/api/history`
- `/api/versions`
- `/api/licences`
- `/api/kubernetes`
- `/api/avi-nas`
- `/api/actions/catalogue`
- `/api/audit`
- `/api/metrics/names`
- `/api/dashboards`
- `/api/excel-dashboards`
- `/api/capacity?horizon_days=30`
- `/api/management?days=30`
- `/api/slos`
- `/api/reports`
- `/api/status`
- `/api/switches`
- `/api/security`
- `/api/fleet`
- `/api/settings`
- `/api/search?q=demo`
- `/api/apps/{app}/ops (jenkins pack)`

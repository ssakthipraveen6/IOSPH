# Code-Level & UI Design Comparison: `sentinel-webdesign` vs `SENTINEL-Personal`

Comparison based on direct inspection of `sentinel-webdesign` and `SENTINEL-Personal`.

---

## 1. Color Palette & Theme System

| Token / Area | `sentinel-webdesign` | `SENTINEL-Personal` |
|---|---|---|
| **Theme mechanism** | Class-based `.light-mode` / `.dark-mode` in `frontend/src/tokens.css` + `frontend/src/App.css` (glassmorphism tokens) | Attribute-based `:root` / `[data-theme="dark"]` in `frontend/src/theme/tokens.css` |
| **Brand primary** | Teal `#0d9488` (light) / `#14b8a6` (dark) | Forest/Emerald Green `#15803d` (light) / `#22c55e` (dark) |
| **Canvas background** | `#f8fafc` / `#e2e8f0` (light), `#070b14` (dark) | `#f4f6f4` (light), `#111613` (dark) |
| **Panel / Surface** | Translucent glass (`rgba(255,255,255,0.9)` / `rgba(15,23,42,0.65)` + `backdrop-filter` blur `16px`) | Solid flat panels (`#ffffff` light / `#19201c` dark) |
| **Borders** | `#e2e8f0` / `rgba(255,255,255,0.08–0.25)` | `#dce2dc` (light) / `#2a342e` (dark) |
| **Healthy (`ok`)** | `#059669` (light) / `#10b981` (dark) | `#5e8c6a` (light) / `#6b9a78` (dark) |
| **Warning (`warn`)** | `#d97706` (light) / `#f59e0b` (dark) | `#b45309` (light) / `#f59e0b` (dark) |
| **Critical (`crit`)** | `#dc2626` (light) / `#ef4444` (dark) | `#b91c1c` (light) / `#ef4444` (dark) |
| **Unavailable / No data** | `#64748b` (`--sev-unavailable`) | `#6b7280` (`--nodata` light) / `#9ca3af` (dark) |
| **Maintenance** | Maintenance banner notice | `#4b5563` (`--maint` light) / `#6b7280` (dark) |
| **Typography** | `"Segoe UI", system-ui, -apple-system, Arial, sans-serif`; `Consolas` / `Cascadia Mono` for code | `-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` |

**Design takeaway:** `sentinel-webdesign` uses a high-contrast dark-first glassmorphic NOC aesthetic (teal + deep slate `#070b14` + mesh gradients + glows). `SENTINEL-Personal` uses a clean, flat, light-first operational palette (green `#15803d` + warm grey `#f4f6f4` + crisp 1px `#dce2dc` borders) tuned for fast scanning and low visual noise.

---

## 2. Shell, Navigation & View Layouts

| Aspect | `sentinel-webdesign` | `SENTINEL-Personal` |
|---|---|---|
| **Routing** | Custom URL router (`src/router/useUrlRouter.js`) + `activeTab` state inside `App.jsx` (1,311 lines, eager imports) | `react-router-dom` v7 (`BrowserRouter`, `Routes`, `Route`) in `src/App.tsx` (244 lines) with **`React.lazy()` + `Suspense`** per-view code splitting |
| **Top Header Bar** | Dense multi-line bar: Framework title + `LIVE NOC ENGINE`/`OFFLINE` WebSocket pill + Command Palette (`⌘K`) + `GlobalEntitySearch` + `TimePicker` + Theme toggle + User RBAC identity card with popover dropdown + `PROD`/`STAG` switcher + 4 timezone clocks + **sub-header environment banner** | Compact single-row `52px` (`minHeight: 52`) bar (`Header.tsx`): Logo + `SENTINEL` + `Clocks` | `QuickSearch` + `FindAsset` | `TimeRange` + `EnvSwitch` + `Dark`/`Light` button + `display_name` + `Sign out` |
| **Sidebar Navigation** | 7 groups (`Overview`, `Respond`, `Observe`, `Explore`, `Govern`, `Console`, `Demo`), 30+ items with SVG icons; brand header inside sidebar | 8 groups (`Overview`, `Respond`, `Observe`, `Investigate`, `Plan & prevent`, `Report`, `Administer`, `Demo`), 37 views in `src/shell/nav.ts`; phase-gated (`phase: 1 | 2 | 3`) and feature-switchable (`useNavConfig`) |
| **Page Frame Pattern** | Each view builds its own header/cards/error banners with per-view CSS files (`HomeScorecardView.css`, `DatabaseView.css`, etc.) | Standardized `ViewFrame` (`src/shared/ViewFrame.tsx`): `title` (`h2`), right-aligned `actions` slot, `role="alert"` error banner, `role="status"` degraded store banner, and `Loading…` state |
| **Home View Layout** | `HomeScorecardView`: `StatTile` summary + `DataTable` of product scorecards + active problems list | `HomeView`: 4-card KPI strip (`Applications`, `Servers`, `Agents online`, `Open problems`) + region/category `<select>` filters + sorted severity-first app grid |
| **Charting** | Custom `ReactiveCanvasChart`, `DonutChart`, `TimeSeriesPanel` | `uplot` (`TimeSeries`) + lightweight SVG `BarChart` |

---

## 3. Button & Control Layouts

| Control | `sentinel-webdesign` | `SENTINEL-Personal` |
|---|---|---|
| **Environment Toggle** | `.env-chip-group` (`PROD`, `STAG`) with `active-prod` / `active-stg` classes; changes per-session JWT/query environment | `EnvSwitch`: segmented `role="group"` pill (`STG` in amber `--warn`, `PROD` in red `--crit`, active `#ffffff` text), triggers `setApiEnv(next)` and remounts `<main key={env}>` |
| **Header Action Buttons** | Icon-heavy (`☀️`/`🌙`, `⌘K` kbd badge, avatar card with dropdown menu for RBAC & Sign out) | Text/minimal 1px bordered controls (`4px 10px` padding, `12px` font, `borderRadius: 4`, `transparent` background) |
| **Page-Level Actions** | Inline toolbars / `.dropdown-btn` / `ReadOnlyActionButton` | Passed into `ViewFrame`'s `actions` prop (`justifyContent: "space-between"`, `gap: 8`, `flexWrap: "wrap"`), keeping all page actions top-right |
| **Status Indicators** | `StatusBadge`, `StatusDot`, `SeverityPill` | Unified `StatusPill` (`data-status`, `borderRadius: 999`, white text over `--ok`/`--warn`/`--crit`/`--nodata`/`--maint`/`--muted`) |
| **Table Controls** | `DataTable` with column sort | `DataTable` (`src/shared/DataTable.tsx`) storing `sort` and `dir` in **URL query params** (`useSearchParams`) so sorted views are shareable/bookmarkable |

---

## 4. Code-Level Architecture & Quality Comparison

| Dimension | `sentinel-webdesign` | `SENTINEL-Personal` |
|---|---|---|
| **Language & Type Safety** | Plain JavaScript (`.js` / `.jsx`) across both Node backend and React 19 frontend; `oxlint` + custom `lint:random` / `lint:samples` | **TypeScript (`~5.6.2`, `tsc -b`)** on React 18 frontend + **Python 3.12 with type hints & Pydantic v2** on FastAPI backend |
| **CSS Architecture** | ~30+ component CSS files + a **3,032-line `App.css`** with glassmorphism effects and occasional inline styles | Minimal CSS (`tokens.css` 43 lines + `index.css` 68 lines + `App.css`) + co-located inline `style` objects using CSS variables (`var(--panel)`, `var(--line)`, etc.) and shared `inputStyle` (`src/shared/styles.ts`) |
| **Data Fetching & State** | `apiFetch` + manual `useEffect` / `fetch()` per view + WebSocket live updates (`wsConnected`) | `apiFetch` (`src/api/client.ts`) + `useApi` hook (`src/shared/useApi.tsx`) + URL-driven state (`useTimeRange`, `useSearchParams` in `DataTable`) |
| **Backend Pattern** | Express routes + `@sentinel/*` workspace symlinks; dual `real`/`simulation` trees (`metrics_collection/`, `logs_collection/`, `remediation/`) | FastAPI routers (`sentinel/api/*.py`) + SQLAlchemy 2.0 + Alembic migrations + isolated `demo` route/view |
| **Testing Stack** | Node `assert` test runner (`97` test files) + `oxlint` + custom validation scripts | **Backend:** `pytest` (490+ tests across API, collectors, correlation, jobs, CLI) <br>**Frontend:** `vitest` + React Testing Library (`37` files / `77` tests) + `eslint` + Playwright E2E (`e2e/*.spec.ts`) |

---

## 5. Summary Assessment

- **`sentinel-webdesign`** looks and behaves like a **rich NOC wallboard**: dark-mode glassmorphism, WebSocket live pill, command palette (`⌘K`), RBAC user popover, and many specialized visual widgets — at the cost of a large `App.jsx` (1,311 lines), a 3,032-line `App.css`, plain JS without compile-time type checking, and manual `real`/`simulation` dual trees.
- **`SENTINEL-Personal`** is engineered for **maintainability, speed, and operational clarity**: strict TypeScript + Python/Pydantic types, lazy-loaded routes (`244`-line `App.tsx`), uniform `ViewFrame` + `StatusPill` + URL-persisted `DataTable`, smaller bundle chunks, and comprehensive automated unit + E2E tests.

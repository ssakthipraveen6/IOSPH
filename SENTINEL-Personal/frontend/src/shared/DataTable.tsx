import { useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useLocation, useSearchParams } from "react-router-dom";
import { UserContext } from "../auth/UserContext";
import { orderedKeys, readColumnPrefs, visibleKeys, writeColumnPrefs, type ColumnPrefs } from "./columnPrefs";
import { Skeleton } from "./Skeleton";

export interface Column<T> {
  key: string;
  label: string;
  render?: (row: T) => ReactNode;
  sort?: (a: T, b: T) => number;
}

export interface SortSpec {
  key: string;
  dir: "asc" | "desc";
}

export function DataTable<T extends Record<string, unknown>>({
  rows,
  columns: allColumns,
  defaultSort,
  onRowClick,
  loading = false,
  skeletonRows = 5,
  pageSize,
  tableId,
  columnChooser = true,
}: {
  rows: T[];
  /** Columns as the code lists them; the user may hide and reorder them (saved per user). */
  columns: Column<T>[];
  defaultSort?: SortSpec;
  onRowClick?: (row: T) => void;
  loading?: boolean;
  skeletonRows?: number;
  pageSize?: number;
  /** Where the column choice is saved; default: page path + the table's column keys. */
  tableId?: string;
  /** false hides the "Columns" button (small fixed tables). */
  columnChooser?: boolean;
}) {
  const location = useLocation();
  const user = useContext(UserContext);
  const username = user?.username ?? "";
  const storeId = tableId ?? `${location.pathname}|${allColumns.map((c) => c.key).join(",")}`;
  const [prefs, setPrefsState] = useState<ColumnPrefs | null>(() => readColumnPrefs(username, storeId));
  const [chooserOpen, setChooserOpen] = useState(false);
  useEffect(() => {
    setPrefsState(readColumnPrefs(username, storeId));
  }, [username, storeId]);
  function savePrefs(next: ColumnPrefs | null) {
    setPrefsState(next);
    writeColumnPrefs(username, storeId, next);
  }
  const allKeys = allColumns.map((c) => c.key);
  const byKey = new Map(allColumns.map((c) => [c.key, c]));
  const shownKeys = visibleKeys(allKeys, prefs);
  const columns = shownKeys.map((k) => byKey.get(k)).filter((c): c is Column<T> => c !== undefined);
  const chooserOrder = orderedKeys(allKeys, prefs);
  const hiddenSet = new Set(prefs?.hidden ?? []);
  const customised = prefs !== null && (prefs.hidden.length > 0 || prefs.order.join(",") !== allKeys.join(","));

  function toggleHidden(key: string) {
    const hidden = hiddenSet.has(key) ? [...hiddenSet].filter((k) => k !== key) : [...hiddenSet, key];
    if (hidden.length >= allKeys.length) return; // keep at least one column
    savePrefs({ order: chooserOrder, hidden });
  }
  function move(key: string, delta: number) {
    const order = [...chooserOrder];
    const i = order.indexOf(key);
    const j = i + delta;
    if (i < 0 || j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    savePrefs({ order, hidden: [...hiddenSet] });
  }

  const [params, setParams] = useSearchParams();
  const sortKey = params.get("sort") ?? defaultSort?.key ?? columns[0]?.key ?? "";
  const sortDir = (params.get("dir") as "asc" | "desc" | null) ?? defaultSort?.dir ?? "asc";
  const [page, setPage] = useState(0);

  const sorted = useMemo(() => {
    const activeCol = columns.find((c) => c.key === sortKey);
    return [...rows].sort((a, b) => {
      let cmp = 0;
      if (activeCol?.sort) {
        cmp = activeCol.sort(a, b);
      } else {
        const va = a[sortKey];
        const vb = b[sortKey];
        if (typeof va === "number" && typeof vb === "number") {
          cmp = va - vb;
        } else {
          cmp = String(va ?? "").localeCompare(String(vb ?? ""));
        }
      }
      return sortDir === "desc" ? -cmp : cmp;
    });
  }, [rows, columns, sortKey, sortDir]);

  useEffect(() => {
    setPage(0);
  }, [rows.length, sortKey, sortDir, pageSize]);

  const total = sorted.length;
  const effectiveSize = pageSize && pageSize > 0 ? pageSize : null;
  const pageCount = effectiveSize ? Math.max(1, Math.ceil(total / effectiveSize)) : 1;
  const safePage = Math.min(page, pageCount - 1);
  const startIdx = effectiveSize ? safePage * effectiveSize : 0;
  const visible = effectiveSize ? sorted.slice(startIdx, startIdx + effectiveSize) : sorted;

  function toggleSort(key: string) {
    const nextDir = sortKey === key && sortDir === "asc" ? "desc" : "asc";
    const next = new URLSearchParams(params);
    next.set("sort", key);
    next.set("dir", nextDir);
    setParams(next, { replace: true });
  }

  const smallBtn = {
    padding: "1px 6px",
    borderRadius: 4,
    border: "1px solid var(--line)",
    background: "var(--panel)",
    color: "var(--text)",
    cursor: "pointer",
    fontSize: 11,
  } as const;

  return (
    <div>
      {columnChooser && allColumns.length > 1 && (
        <div style={{ display: "flex", justifyContent: "flex-end", position: "relative" }}>
          <button
            type="button"
            aria-label="Choose columns"
            aria-expanded={chooserOpen}
            onClick={() => setChooserOpen((v) => !v)}
            style={{ ...smallBtn, border: "none", background: "transparent", color: "var(--muted)" }}
          >
            Columns{customised ? " (custom)" : ""}
          </button>
          {chooserOpen && (
            <div
              role="dialog"
              aria-label="Columns"
              style={{
                position: "absolute",
                top: "100%",
                right: 0,
                zIndex: 20,
                minWidth: 240,
                padding: 10,
                background: "var(--panel)",
                border: "1px solid var(--line)",
                borderRadius: 6,
                boxShadow: "0 6px 18px rgba(0,0,0,0.18)",
                fontSize: 12,
              }}
            >
              <div style={{ color: "var(--muted)", marginBottom: 6 }}>Show, hide and reorder. Saved for you on this browser.</div>
              <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 4 }}>
                {chooserOrder.map((k, idx) => {
                  const col = byKey.get(k);
                  if (!col) return null;
                  const label = col.label || k;
                  return (
                    <li key={k} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <label style={{ flex: 1, display: "flex", gap: 6, alignItems: "center", cursor: "pointer" }}>
                        <input type="checkbox" checked={!hiddenSet.has(k)} onChange={() => toggleHidden(k)} />
                        {label}
                      </label>
                      <button type="button" aria-label={`Move ${label} up`} disabled={idx === 0} onClick={() => move(k, -1)} style={smallBtn}>
                        ↑
                      </button>
                      <button
                        type="button"
                        aria-label={`Move ${label} down`}
                        disabled={idx === chooserOrder.length - 1}
                        onClick={() => move(k, 1)}
                        style={smallBtn}
                      >
                        ↓
                      </button>
                    </li>
                  );
                })}
              </ul>
              <div style={{ display: "flex", justifyContent: "space-between", marginTop: 8 }}>
                <button type="button" onClick={() => savePrefs(null)} style={smallBtn} disabled={!customised}>
                  Reset to default
                </button>
                <button type="button" onClick={() => setChooserOpen(false)} style={smallBtn}>
                  Done
                </button>
              </div>
            </div>
          )}
        </div>
      )}
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
        <thead>
          <tr>
            {columns.map((c) => (
              <th
                key={c.key}
                style={{ textAlign: "left", padding: "8px 10px", borderBottom: "1px solid var(--line)" }}
              >
                <button
                  type="button"
                  onClick={() => toggleSort(c.key)}
                  style={{
                    background: "transparent",
                    border: "none",
                    color: "var(--muted)",
                    fontWeight: 700,
                    cursor: "pointer",
                    padding: 0,
                  }}
                >
                  {c.label}
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {loading && rows.length === 0
            ? Array.from({ length: skeletonRows }, (_, rIdx) => (
                <tr key={`sk-${rIdx}`} style={{ borderBottom: "1px solid var(--line)" }}>
                  {columns.map((c) => (
                    <td key={c.key} style={{ padding: "8px 10px" }}>
                      <Skeleton width="70%" height={14} />
                    </td>
                  ))}
                </tr>
              ))
            : visible.map((row, i) => (
                <tr
                  key={startIdx + i}
                  onClick={onRowClick ? () => onRowClick(row) : undefined}
                  style={{ borderBottom: "1px solid var(--line)", cursor: onRowClick ? "pointer" : undefined }}
                >
                  {columns.map((c) => (
                    <td key={c.key} style={{ padding: "8px 10px" }}>
                      {c.render ? c.render(row) : String(row[c.key] ?? "")}
                    </td>
                  ))}
                </tr>
              ))}
        </tbody>
      </table>

      {effectiveSize && total > effectiveSize && (
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            padding: "8px 4px 0",
            fontSize: 12,
            color: "var(--muted)",
          }}
        >
          <span>
            {(startIdx + 1).toLocaleString()}–{Math.min(startIdx + effectiveSize, total).toLocaleString()} of{" "}
            {total.toLocaleString()}
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button
              type="button"
              disabled={safePage === 0}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
            >
              Prev
            </button>
            <button
              type="button"
              disabled={safePage >= pageCount - 1}
              onClick={() => setPage((p) => Math.min(pageCount - 1, p + 1))}
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

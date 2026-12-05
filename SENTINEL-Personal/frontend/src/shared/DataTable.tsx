import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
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
  columns,
  defaultSort,
  onRowClick,
  loading = false,
  skeletonRows = 5,
  pageSize,
}: {
  rows: T[];
  columns: Column<T>[];
  defaultSort?: SortSpec;
  onRowClick?: (row: T) => void;
  loading?: boolean;
  skeletonRows?: number;
  pageSize?: number;
}) {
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

  return (
    <div>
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

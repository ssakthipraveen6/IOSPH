import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useBootstrap } from "../../shell/useBootstrap";
import { EmptyState } from "../../shared/EmptyState";
import { ViewFrame } from "../../shared/ViewFrame";
import { useFavorites } from "../../shell/favorites";
import { NAV } from "../../shell/nav";

export function FavoritesView() {
  const boot = useBootstrap();
  const username = boot.data?.user?.username ?? "";
  const userRole = boot.data?.user?.role ?? "viewer";
  const maxPhase = boot.data?.ui_max_phase ?? 3;
  const viewsOff = useMemo(() => new Set(boot.data?.views_off ?? []), [boot.data?.views_off]);
  const { favorites, isFavorite, toggle } = useFavorites(username);
  const [search, setSearch] = useState("");

  const availableGroups = useMemo(
    () =>
      NAV.map((g) => ({
        group: g.group,
        items: g.items.filter(
          (i) =>
            i.id !== "favorites" &&
            i.phase <= maxPhase &&
            !viewsOff.has(i.id) &&
            (!i.minRole || i.minRole === userRole)
        ),
      })).filter((g) => g.items.length > 0),
    [maxPhase, userRole, viewsOff]
  );

  const itemById = useMemo(() => {
    const map = new Map<string, { id: string; label: string; group: string }>();
    for (const g of availableGroups) {
      for (const item of g.items) {
        map.set(item.id, { id: item.id, label: item.label, group: g.group });
      }
    }
    return map;
  }, [availableGroups]);

  const starredItems = useMemo(
    () => favorites.map((id) => itemById.get(id)).filter((x): x is { id: string; label: string; group: string } => Boolean(x)),
    [favorites, itemById]
  );

  const q = search.trim().toLowerCase();

  return (
    <ViewFrame
      title={username ? `Favorites — ${username}` : "Favorites"}
      actions={
        <input
          type="search"
          placeholder="Filter views..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          style={{
            width: 240,
            padding: "6px 10px",
            border: "1px solid var(--line)",
            borderRadius: 4,
            background: "var(--panel)",
            color: "var(--text)",
            fontSize: 13,
          }}
        />
      }
    >
      <section style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <h3 style={{ margin: 0, fontSize: 14, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
          Pinned to top ({starredItems.length})
        </h3>
        {starredItems.length === 0 ? (
          <EmptyState message="No favorite views yet. Click ☆ next to any view below or in the sidebar to pin it to the top." />
        ) : (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))", gap: 10 }}>
            {starredItems.map((item) => (
              <div
                key={item.id}
                style={{
                  padding: "12px 14px",
                  border: "1px solid var(--line)",
                  borderRadius: 8,
                  background: "var(--panel)",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 8,
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <Link to={`/${item.id}`} style={{ fontWeight: 600, fontSize: 14, color: "var(--brand)", textDecoration: "none" }}>
                    {item.label}
                  </Link>
                  <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 2 }}>{item.group}</div>
                </div>
                <button
                  type="button"
                  onClick={() => toggle(item.id)}
                  aria-label={`Remove ${item.label} from favorites`}
                  title="Remove from favorites"
                  style={{
                    border: "none",
                    background: "transparent",
                    color: "var(--warn)",
                    fontSize: 18,
                    cursor: "pointer",
                    lineHeight: 1,
                    padding: 4,
                  }}
                >
                  ★
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      <section style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <h3 style={{ margin: 0, fontSize: 14, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
          All views
        </h3>
        {availableGroups.map((g) => {
          const items = g.items.filter(
            (i) => !q || i.label.toLowerCase().includes(q) || i.id.toLowerCase().includes(q)
          );
          if (items.length === 0) return null;
          return (
            <div key={g.group} style={{ border: "1px solid var(--line)", borderRadius: 6, background: "var(--panel)" }}>
              <div style={{ padding: "8px 12px", borderBottom: "1px solid var(--line)", fontWeight: 700, fontSize: 13 }}>
                {g.group}
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))", gap: 6, padding: 10 }}>
                {items.map((item) => {
                  const starred = isFavorite(item.id);
                  return (
                    <div
                      key={item.id}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        padding: "6px 10px",
                        border: "1px solid var(--line)",
                        borderRadius: 4,
                        background: "var(--bg)",
                        gap: 8,
                      }}
                    >
                      <Link to={`/${item.id}`} style={{ fontSize: 13, color: "var(--text)", textDecoration: "none", fontWeight: 500 }}>
                        {item.label}
                      </Link>
                      <button
                        type="button"
                        onClick={() => toggle(item.id)}
                        aria-label={starred ? `Remove ${item.label} from favorites` : `Add ${item.label} to favorites`}
                        title={starred ? "Remove from favorites" : "Add to favorites"}
                        style={{
                          border: "none",
                          background: "transparent",
                          color: starred ? "var(--warn)" : "var(--muted)",
                          fontSize: 16,
                          cursor: "pointer",
                          lineHeight: 1,
                          padding: 2,
                        }}
                      >
                        {starred ? "★" : "☆"}
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </section>
    </ViewFrame>
  );
}

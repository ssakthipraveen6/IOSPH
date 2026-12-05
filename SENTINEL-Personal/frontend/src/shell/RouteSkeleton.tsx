import { Skeleton } from "../shared/Skeleton";

export function RouteSkeleton() {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }} aria-label="Loading view">
      <Skeleton width={220} height={24} radius={6} />
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 12 }}>
        <Skeleton width="100%" height={140} radius={8} />
        <Skeleton width="100%" height={140} radius={8} />
        <Skeleton width="100%" height={140} radius={8} />
        <Skeleton width="100%" height={140} radius={8} />
      </div>
    </div>
  );
}

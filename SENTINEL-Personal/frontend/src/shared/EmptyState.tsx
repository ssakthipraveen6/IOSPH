import { Link, useInRouterContext, useLocation } from "react-router-dom";
import { STATE_LABEL, useCachedReadiness, viewIdOf, whyEmpty } from "./readiness";

const boxStyle = {
  padding: 20,
  textAlign: "center" as const,
  color: "var(--muted)",
  border: "1px dashed var(--line)",
  borderRadius: 6,
  fontSize: 13,
};

/**
 * Placeholder for a tile without data. Inside the app it also says why, from the data
 * readiness check: the first data source this tile (or else this view) needs that is not
 * flowing, with a link to the Data readiness page.
 */
export function EmptyState({ message = "No data", sources }: { message?: string; sources?: string[] }) {
  if (!useInRouterContext()) {
    return (
      <div data-testid="empty-state" style={boxStyle}>
        {message}
      </div>
    );
  }
  return <RoutedEmptyState message={message} sources={sources} />;
}

function RoutedEmptyState({ message, sources }: { message: string; sources?: string[] }) {
  const location = useLocation();
  const readiness = useCachedReadiness();
  const why = whyEmpty(readiness, viewIdOf(location.pathname), sources);
  return (
    <div data-testid="empty-state" style={boxStyle}>
      {message}
      {why && (
        <div data-testid="empty-reason" style={{ marginTop: 6, fontSize: 12 }}>
          {STATE_LABEL[why.state]}: {why.label}
          {why.app ? ` (${why.app})` : ""}. {why.reason}.{" "}
          <Link to={`/readiness?source=${encodeURIComponent(why.source)}`}>Why and how to fix</Link>
        </div>
      )}
    </div>
  );
}

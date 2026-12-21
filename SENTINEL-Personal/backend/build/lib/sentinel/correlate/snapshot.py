"""Chart image attached to the ServiceNow incident that SENTINEL raises."""
import io
import logging
from datetime import datetime, timedelta

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

logger = logging.getLogger(__name__)


def render_chart_png(title: str, points: list[tuple[float, float]]) -> bytes:
    """Render a compact PNG chart snapshot using matplotlib Agg."""
    fig, ax = plt.subplots(figsize=(5, 2.2), dpi=100)
    if points:
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        ax.plot(xs, ys, color="#15803d", linewidth=1.8)
        ax.set_xlabel("minutes before sending", fontsize=8)
        ax.set_ylim(-0.2, 4.2)
    ax.set_title(title, fontsize=10)
    ax.grid(True, alpha=0.3)
    buf = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def incident_chart(metrics, component_id: str, end: datetime, minutes: int = 60) -> bytes | None:
    """The root component's status over the last hour, as a PNG for the ServiceNow incident.

    Returns None when there is no data or VictoriaMetrics cannot be reached, so a
    missing chart never stops the incident from being sent.
    """
    if metrics is None or not component_id:
        return None
    start = end - timedelta(minutes=minutes)
    safe = component_id.replace("\\", "\\\\").replace('"', '\\"')
    try:
        series = metrics.range(
            f'max(sentinel_component_status{{sentinel_component="{safe}"}})', start, end, 60
        )
    except Exception as exc:  # noqa: BLE001 - the chart is optional
        logger.warning("Incident chart for %s not drawn: %s", component_id, exc)
        return None
    points = [((at - end).total_seconds() / 60.0, value) for s in series for at, value in s.points]
    if not points:
        return None
    return render_chart_png(
        f"{component_id}: status, last {minutes} min (0 ok, 1 warning, 2 critical)", sorted(points)
    )

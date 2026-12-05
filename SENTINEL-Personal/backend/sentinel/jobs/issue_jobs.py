"""Worker jobs that read outside lists: open Jira/GitHub issues, the on-call rota and Dynatrace problems."""
import logging

from sentinel.jobs.common import _ctx_switches, _mark_not_configured
from sentinel.secrets import get_secret
from sentinel.stores.metrics import Sample
from sentinel.worker import JobContext

logger = logging.getLogger(__name__)


def _sync_issues(ctx: JobContext) -> None:
    from sqlalchemy.orm import Session

    from sentinel.issues.sync import sync_issues, wanted

    inv = ctx.inventory_store.current
    if not wanted(inv, ctx.settings):
        _mark_not_configured(ctx, "sync_issues")
        return
    if ctx.engine is None:
        return
    sw = _ctx_switches(ctx)
    with Session(ctx.engine) as s:
        results = sync_issues(s, inv, ctx.settings, ctx.now, get_secret, lambda src: sw.is_on("collector", src))
    samples: list[Sample] = []
    for r in results:
        if r.ok:
            labels = {"sentinel_app": r.app, "source": r.source}
            samples.append(Sample(labels=dict(labels), value=1.0, at=ctx.now, name=f"sentinel_issues_sync_{r.source}"))
            samples.append(Sample(labels=dict(labels), value=float(r.count), at=ctx.now, name="sentinel_issues_open"))
        else:
            logger.warning("Open issues of %s from %s not read: %s", r.app, r.source, r.error)
    if samples:
        ctx.writer.write(samples)


def _sync_rota(ctx: JobContext) -> None:
    from sqlalchemy.orm import Session

    from sentinel.oncall.sync import sync_rota

    if not ctx.settings.rota_url:
        _mark_not_configured(ctx, "sync_rota")
        return
    if ctx.engine is None:
        return
    with Session(ctx.engine) as s:
        status = sync_rota(ctx.settings, s, ctx.now, get_secret)
    if status["ok"]:
        ctx.writer.write([Sample(labels={}, value=float(status["saved"]), at=ctx.now, name="sentinel_rota_sync")])
    else:
        logger.warning("On-call rota not read from the wiki: %s", status["error"])


def _sync_dynatrace(ctx: JobContext) -> None:
    """Optional Dynatrace feed: open problems for the Alerts view (read only)."""
    from sqlalchemy.orm import Session

    from sentinel.connectors.dynatrace_sync import sync_dynatrace

    if not ctx.settings.dynatrace_url:
        _mark_not_configured(ctx, "sync_dynatrace")
        return
    if ctx.engine is None or not _ctx_switches(ctx).is_on("collector", "dynatrace"):
        return
    with Session(ctx.engine) as s, ctx.make_http() as http:
        status = sync_dynatrace(s, ctx.inventory_store.current, ctx.settings, ctx.now, get_secret, http)
    if status["ok"]:
        ctx.writer.write([Sample(labels={}, value=float(status["count"]), at=ctx.now, name="sentinel_dynatrace_open_problems")])
    else:
        logger.warning("%s", status["error"])

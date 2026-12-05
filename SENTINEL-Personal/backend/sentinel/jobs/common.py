"""Helpers shared by the worker job modules."""
import logging

from sentinel.stores.metrics import Sample
from sentinel.worker import JobContext

logger = logging.getLogger(__name__)


def _ctx_switches(ctx: JobContext):
    sw = ctx.state.get("switches")
    if sw is not None:
        return sw
    from sentinel.switches import Switches

    return Switches({}, {}, ctx.inventory_store.current, ctx.now)

def _tag_comp(samples: list[Sample], cid: str) -> list[Sample]:
    app_id = cid.split("/", 1)[0]
    for s in samples:
        s.labels["sentinel_component"] = cid
        s.labels.setdefault("sentinel_app", app_id)
    return samples

def _mark_not_configured(ctx: JobContext, job_name: str) -> None:
    ctx.writer.write(
        [
            Sample(
                labels={"job": job_name, "state": "not_configured"},
                value=1.0,
                at=ctx.now,
                name="sentinel_job_state",
            )
        ]
    )

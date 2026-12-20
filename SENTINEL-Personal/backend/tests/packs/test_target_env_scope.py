"""A staging url component's samples must carry its component id so env scoping keeps them apart."""
from __future__ import annotations

from datetime import datetime, timezone

from sentinel.inventory.models import AppFile, Component
from sentinel.packs.base import resolve_targets, safe_poll
from sentinel.stores.metrics import Sample


def _app() -> AppFile:
    return AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="g",
        snow_ci="CI-JNK",
        components=[
            Component(id="url", kind="url", name="UI", owner_group="g", hosts=["https://jenkins.corp.local"]),
            Component(id="stg-url", kind="url", name="STG UI", owner_group="g", env="staging", hosts=["https://jenkins-stg.corp.local"]),
        ],
    )


def test_staging_target_samples_get_component_label_prod_ones_do_not() -> None:
    app = _app()
    targets = {t.id: t for t in resolve_targets(app, lambda _n: "")}
    now = datetime.now(timezone.utc)
    prod = safe_poll(app, targets["url"].url, lambda: [Sample({"sentinel_app": "jenkins"}, 1.0, now, "x")], target=targets["url"])
    stg = safe_poll(app, targets["stg-url"].url, lambda: [Sample({"sentinel_app": "jenkins"}, 1.0, now, "x")], target=targets["stg-url"])
    assert "sentinel_component" not in prod[0].labels
    assert stg[0].labels["sentinel_component"] == "jenkins/stg-url"


def test_error_samples_of_staging_target_are_scoped_too() -> None:
    app = _app()
    t = next(t for t in resolve_targets(app, lambda _n: "") if t.id == "stg-url")

    def boom() -> list[Sample]:
        import httpx

        raise httpx.ConnectError("down")

    out = safe_poll(app, t.url, boom, target=t)
    assert out and all(s.labels.get("sentinel_component") == "jenkins/stg-url" for s in out)

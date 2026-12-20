from datetime import datetime, timezone

import pytest

from sentinel.inventory.appmap import build_app_map
from sentinel.inventory.depmap import build_dependency_map
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component, NodeGroup
from sentinel.inventory.shared import SharedItem
from sentinel.packs.base import Target, resolve_targets, safe_poll
from sentinel.stores.metrics import Sample


def _make_app(components, node_groups=None, shared=None) -> AppFile:
    return AppFile(
        app="demo-app",
        name="Demo App",
        owner_group="devops",
        snow_ci="CI-DEMO",
        pack="jenkins",
        components=components,
        node_groups=node_groups or [],
        shared=shared or [],
    )


def test_resolve_targets_one_many_fill_and_role_filter():
    app = _make_app(
        [
            Component(
                id="oc-01-url",
                kind="url",
                name="OC 01",
                owner_group="devops",
                role="operations_center",
                instance="oc-01",
                region="emea",
                labels={"oc": "oc-01", "tier": "aps"},
                hosts=["https://oc01.corp.local/"],
                secret="tok-basic",
            ),
            Component(
                id="oc-02-url",
                kind="url",
                name="OC 02",
                owner_group="devops",
                role="operations_center",
                region="apac",
                hosts=["https://oc02-a.corp.local", "https://oc02-b.corp.local"],
                secret="tok-bearer",
            ),
            Component(
                id="oc-fill-url",
                kind="url",
                name="OC Fill",
                owner_group="devops",
                role="operations_center",
                hosts=["https://FILL-oc.corp.local"],
            ),
            Component(
                id="other-url",
                kind="url",
                name="Other",
                owner_group="devops",
                role="mirror",
                hosts=["https://mirror.corp.local"],
            ),
            Component(
                id="srv",
                kind="server",
                name="Server",
                owner_group="devops",
                hosts=["srv-01"],
            ),
        ]
    )

    secrets = {"tok-basic": "reader:pw123", "tok-bearer": "jwt-xyz"}
    targets = resolve_targets(app, lambda k: secrets.get(k, ""))
    assert len(targets) == 4
    assert all(isinstance(t, Target) for t in targets)
    assert [t.url for t in targets] == [
        "https://oc01.corp.local",
        "https://oc02-a.corp.local",
        "https://oc02-b.corp.local",
        "https://mirror.corp.local",
    ]
    assert targets[0].auth == ("reader", "pw123")
    assert targets[0].instance == "oc-01"
    assert targets[0].region == "emea"
    assert targets[0].labels == {"oc": "oc-01", "tier": "aps"}
    assert targets[1].headers == {"Authorization": "Bearer jwt-xyz"}
    assert targets[1].instance == "oc-02-url"

    ocs = resolve_targets(app, lambda k: secrets.get(k, ""), role="operations_center")
    assert [t.url for t in ocs] == [
        "https://oc01.corp.local",
        "https://oc02-a.corp.local",
        "https://oc02-b.corp.local",
    ]

    # Env filtering via app.components already filtered by envscope, or target.env preserved
    assert targets[0].env is None


def test_safe_poll_with_target_labels_and_breaker():
    app = _make_app([])
    t = Target(
        id="oc-01-url",
        url="https://oc01.corp.local",
        headers={},
        auth=None,
        region="emea",
        role="operations_center",
        instance="oc-01",
        env="prod",
        labels={"oc": "oc-01"},
    )
    now = datetime.now(timezone.utc)
    samples = safe_poll(
        app,
        t.url,
        lambda: [Sample({"sentinel_app": app.app}, 1.0, now, "pack_up")],
        target=t,
    )
    assert len(samples) == 1
    assert samples[0].labels["instance"] == "oc-01"
    assert samples[0].labels["region"] == "emea"
    assert samples[0].labels["oc"] == "oc-01"


def test_node_group_parent_and_depends_on_in_depmap_and_appmap():
    app = _make_app(
        components=[
            Component(
                id="oc-01-url",
                kind="url",
                name="OC 01",
                owner_group="devops",
                hosts=["https://oc01.corp.local"],
            )
        ],
        node_groups=[
            NodeGroup(
                id="oc-01-win",
                name="OC 01 Windows",
                role="agent",
                os="windows",
                expected_count=40,
                parent="oc-01-url",
                depends_on=["shared/ci-build"],
                labels={"oc": "oc-01", "pool": "windows"},
            )
        ],
        shared=["ci-build"],
    )
    inv = Inventory(
        apps={"demo-app": app},
        shared={
            "ci-build": SharedItem(id="ci-build", name="CI Build K8s", kind="k8s_cluster", owner_group="platform", snow_ci="CI-K8S")
        },
        components={"demo-app/oc-01-url": app.components[0]},
    )
    dep_map = build_dependency_map(inv)
    link_pairs = {(lk.src, lk.dst, lk.kind, lk.source) for lk in dep_map.links}
    assert ("group:demo-app/oc-01-win", "demo-app/oc-01-url", "parent", "yaml") in link_pairs
    assert ("group:demo-app/oc-01-win", "shared/ci-build", "depends_on", "yaml") in link_pairs

    amap = build_app_map(inv, dep_map, "demo-app", {}, datetime.now(timezone.utc))
    edge_pairs = {(e["src"], e["dst"], e["kind"]) for e in amap["links"]}
    assert ("group:demo-app/oc-01-win", "demo-app/oc-01-url", "parent") in edge_pairs
    assert ("group:demo-app/oc-01-win", "shared/ci-build", "depends_on") in edge_pairs


def test_appfile_rejects_bad_parent_and_bad_label_keys():
    with pytest.raises(ValueError, match="parent"):
        _make_app(
            components=[],
            node_groups=[
                NodeGroup(
                    id="oc-01-win",
                    name="OC 01 Windows",
                    role="agent",
                    parent="nonexistent-comp",
                )
            ],
        )

    with pytest.raises(ValueError, match="label"):
        Component(
            id="oc-01-url",
            kind="url",
            name="OC 01",
            owner_group="devops",
            labels={"Bad-Key!": "x"},
        )

    with pytest.raises(ValueError, match="label"):
        NodeGroup(
            id="oc-01-win",
            name="OC 01 Windows",
            role="agent",
            labels={"123bad": "x"},
        )

"""Kubernetes node/pod group member discovery."""
from sentinel.inventory.models import NodeGroup
from sentinel.packs.base import Member
from sentinel.stores.metrics import MetricsClient, StoreUnavailable


def k8s_group_members(group: NodeGroup, metrics: MetricsClient | None) -> list[Member] | None:
    """Discover ready nodes or pods for a NodeGroup with discovery='k8s'."""
    if metrics is None:
        return None
    try:
        samples = metrics.instant(f'kube_node_status_condition{{condition="Ready",node_group="{group.id}"}}')
        if not samples:
            samples = metrics.instant(f'kube_pod_status_phase{{phase="Running",app="{group.id}"}}')
    except StoreUnavailable:
        return None
    if not samples:
        return None
    return [
        Member(
            name=s.labels.get("node") or s.labels.get("pod") or f"k8s-{i}",
            state="online" if s.value >= 1.0 else "offline",
            labels=dict(s.labels),
            last_seen=s.at,
        )
        for i, s in enumerate(samples)
    ]

from pathlib import Path
import socket
import sys

_PROBE_DIR = Path(__file__).parents[3] / "probe"
if str(_PROBE_DIR) not in sys.path:
    sys.path.insert(0, str(_PROBE_DIR))

from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component, NodeGroup
from sentinel.inventory.paths import derive_paths
from sentinel_probe.checks.paths import check_path


def test_derive_paths_and_manual_overrides():
    jnk = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="devops",
        snow_ci="CI-JNK",
        depends_on_apps=["artifactory"],
        components=[
            Component(id="url", kind="url", name="Web", owner_group="devops", hosts=["https://jenkins.corp.local"]),
            Component(id="db", kind="database", name="DB", owner_group="dba", engine="postgresql", hosts=["pg.corp.local"]),
            Component(id="nas", kind="nas_share", name="NAS", owner_group="storage", hosts=["/exports/jenkins"]),
        ],
        node_groups=[
            NodeGroup(id="win-build", name="Windows", role="agent", os="windows", expected_count=10),
        ],
    )
    art = AppFile(
        app="artifactory",
        name="Artifactory",
        owner_group="devops",
        snow_ci="CI-ART",
        components=[
            Component(id="url", kind="url", name="Art URL", owner_group="devops", hosts=["https://art.corp.local:8443"]),
        ],
    )
    inv = Inventory(
        apps={"jenkins": jnk, "artifactory": art},
        shared={},
        components={
            "jenkins/url": jnk.components[0],
            "jenkins/db": jnk.components[1],
            "jenkins/nas": jnk.components[2],
            "artifactory/url": art.components[0],
        },
    )

    derived = derive_paths(inv)
    ids = {p.id for p in derived}
    assert "auto:jenkins/win-build->jenkins/url:443" in ids
    assert "auto:jenkins/win-build->jenkins/db:5432" in ids
    assert "auto:jenkins/win-build->jenkins/nas:2049" in ids
    assert "auto:app:jenkins->artifactory/url:8443" in ids

    with_manual = derive_paths(
        inv,
        manual_paths=[
            {"id": "auto:jenkins/win-build->jenkins/nas:2049", "disable": True},
            {"id": "blocked-db", "from": "jenkins/win-build", "to": "prod-db.corp.local:5432", "expect": "blocked"},
        ],
    )
    m_ids = {p.id for p in with_manual}
    assert "auto:jenkins/win-build->jenkins/nas:2049" not in m_ids
    blocked = next(p for p in with_manual if p.id == "blocked-db")
    assert blocked.expect == "blocked"
    assert blocked.checks == ["tcp"]
    assert blocked.source == "manual"


def test_probe_check_path_local_server():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(4)
        port = srv.getsockname()[1]
        res_open = check_path("127.0.0.1", port, expect="open", timeout_s=1.0)
        assert res_open["reachable"] is True
        assert res_open["ok"] is True

        res_should_block = check_path("127.0.0.1", port, expect="blocked", timeout_s=1.0)
        assert res_should_block["reachable"] is True
        assert res_should_block["ok"] is False

    res_closed = check_path("127.0.0.1", port, expect="blocked", timeout_s=0.5)
    assert res_closed["reachable"] is False
    assert res_closed["ok"] is True

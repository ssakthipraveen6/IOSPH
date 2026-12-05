from pathlib import Path
import pytest

from sentinel.inventory.loader import InventoryStore


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_v1_file_still_loads_unchanged(tmp_path):
    _write(
        tmp_path / "apps/jenkins.yaml",
        """
app: jenkins
name: Jenkins
owner_group: devops
snow_ci: CI-JNK
components:
  - id: url
    kind: url
    name: UI
    owner_group: devops
    hosts: ["https://jenkins.local"]
""",
    )
    store = InventoryStore(tmp_path)
    res = store.reload()
    assert res.errors == []
    app = res.inventory.apps["jenkins"]
    assert app.schema_ == 1
    assert app.enabled is True


def test_v2_file_with_groups_overrides_and_shared_refs_loads(tmp_path):
    _write(
        tmp_path / "shared.yaml",
        """
items:
  - id: avi-emea
    kind: avi_controller
    name: Avi EMEA
    owner_group: netops
    snow_ci: CI-AVI-EMEA
    region: emea
""",
    )
    _write(
        tmp_path / "apps/bitbucket-ext.yaml",
        """
schema: 2
app: bitbucket-ext
name: Bitbucket External
owner_group: devops
snow_ci: CI-BB-EXT
category: scm
tier: tier1
regions: [emea, apac]
pack: bitbucket
enabled: true
shared: [avi-emea]
components:
  - id: web
    kind: avi_vs
    name: Bitbucket VIP
    owner_group: netops
    region: emea
    site: dc1
    depends_on: ["shared/avi-emea"]
node_groups:
  - id: cluster-emea
    name: Cluster EMEA
    role: app_node
    os: linux
    region: emea
    expected_count: 15
    discovery: pack
    owner_group: devops
signals:
  queue_length:
    warn: 15
    crit: 30
    pinned: true
log_patterns:
  db_pool:
    enabled: false
    reason: noisy in staging
""",
    )
    store = InventoryStore(tmp_path)
    res = store.reload()
    assert res.errors == []
    assert "avi-emea" in res.inventory.shared
    app = res.inventory.apps["bitbucket-ext"]
    assert app.schema_ == 2
    assert app.pack == "bitbucket"
    assert app.node_groups[0].expected_count == 15
    assert app.signals["queue_length"].pinned is True
    assert app.log_patterns["db_pool"].enabled is False


def test_duplicate_group_id_is_error(tmp_path):
    _write(
        tmp_path / "apps/jenkins.yaml",
        """
schema: 2
app: jenkins
name: Jenkins
owner_group: devops
snow_ci: CI-JNK
components: []
node_groups:
  - id: win-build
    name: Win 1
    role: build_agent
    expected_count: 10
    owner_group: devops
  - id: win-build
    name: Win 2
    role: build_agent
    expected_count: 20
    owner_group: devops
""",
    )
    store = InventoryStore(tmp_path)
    res = store.reload()
    assert len(res.errors) == 1
    assert "win-build" in res.errors[0].message


def test_unknown_shared_ref_keeps_last_good_version(tmp_path):
    _write(
        tmp_path / "apps/jenkins.yaml",
        """
schema: 2
app: jenkins
name: Jenkins Good
owner_group: devops
snow_ci: CI-JNK
components: []
""",
    )
    store = InventoryStore(tmp_path)
    assert store.reload().errors == []

    _write(
        tmp_path / "apps/jenkins.yaml",
        """
schema: 2
app: jenkins
name: Jenkins Bad
owner_group: devops
snow_ci: CI-JNK
components:
  - id: web
    kind: url
    name: Web
    owner_group: devops
    depends_on: ["shared/missing"]
""",
    )
    res = store.reload()
    assert len(res.errors) == 1
    assert "shared/missing" in res.errors[0].message
    assert store.current.apps["jenkins"].name == "Jenkins Good"


def test_negative_expected_count_rejected(tmp_path):
    _write(
        tmp_path / "apps/jenkins.yaml",
        """
schema: 2
app: jenkins
name: Jenkins
owner_group: devops
snow_ci: CI-JNK
components: []
node_groups:
  - id: win-build
    name: Win
    role: build_agent
    expected_count: -1
    owner_group: devops
""",
    )
    store = InventoryStore(tmp_path)
    res = store.reload()
    assert len(res.errors) == 1

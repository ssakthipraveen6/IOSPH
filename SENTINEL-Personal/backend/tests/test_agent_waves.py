"""Tests for Plan 9 Task 5: Agent rollout wave splitting."""
import math

from sentinel.cli import main
from sentinel.deploy_waves import split_waves
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component, NodeGroup, ProbeConfig


def test_waves_put_canaries_first_and_cap_group_at_20_percent():
    grp_hosts = [f"srv-{i:02d}.example.internal" for i in range(10)]
    app = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="devops",
        snow_ci="CI-JNK",
        components=[
            Component(
                id="canary-ctl",
                kind="server",
                name="Canary",
                owner_group="devops",
                hosts=["canary-01.example.internal"],
                probe=ProbeConfig(canary=True),
            )
        ],
        node_groups=[
            NodeGroup(
                id="pool",
                name="Pool",
                role="build_agent",
                expected_count=10,
                discovery="hosts",
                hosts=grp_hosts,
                owner_group="devops",
            )
        ],
    )
    inv = Inventory(apps={"jenkins": app})
    # Ask for 50% size -> must be capped at 20% of the 10-host group = 2 hosts per wave
    waves = split_waves(inv, "jenkins", size_pct=50)
    assert waves[0] == ["canary-01.example.internal"]
    for w in waves[1:]:
        assert len(w) <= math.ceil(10 * 0.20)
    all_hosts = [h for w in waves for h in w]
    assert len(all_hosts) == 11


def test_cli_agents_waves(tmp_path, capsys):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir()
    (apps_dir / "jenkins.yaml").write_text(
        """
schema: 2
app: jenkins
name: Jenkins
owner_group: devops
snow_ci: CI-JNK
components:
  - id: ctl
    kind: server
    name: Ctl
    owner_group: devops
    hosts: ["jnk-01", "jnk-02", "jnk-03", "jnk-04", "jnk-05"]
""",
        encoding="utf-8",
    )
    rc = main(["agents", "waves", "--app", "jenkins", "--size", "20%", "--inventory", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "Wave 1" in out
    assert "jnk-01" in out

"""Tests for Plan 8 Task 8: 17-app estate inventory, CLI check, and load performance."""
from pathlib import Path
import time

from sentinel.cli import main
from sentinel.inventory.loader import InventoryStore


def test_inventory_check_passes_on_example_folder(capsys):
    example_dir = Path(__file__).resolve().parents[3] / "fixtures/inventory-example"
    rc = main(["inventory", "check", str(example_dir)])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "jenkins" in out
    assert "bitbucket-ext" in out
    assert "auto-remediation" in out


def test_17_app_1200_host_inventory_loads_under_2s(tmp_path):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True)
    # 17 apps, ~71 hosts each = 1,207 hosts
    for i in range(17):
        hosts = "\n".join(f'      - "host-{i:02d}-{j:03d}.example.internal"' for j in range(71))
        (apps_dir / f"app-{i:02d}.yaml").write_text(
            f"""
schema: 2
app: app-{i:02d}
name: App {i:02d}
owner_group: devops
snow_ci: CI-APP-{i:02d}
regions: [emea, apac]
components:
  - id: servers
    kind: server
    name: Servers
    owner_group: devops
    hosts:
{hosts}
""",
            encoding="utf-8",
        )
    store = InventoryStore(tmp_path)
    t0 = time.perf_counter()
    res = store.reload()
    elapsed = time.perf_counter() - t0
    assert res.errors == []
    assert len(res.inventory.apps) == 17
    assert elapsed < 2.0, f"Reload took {elapsed:.2f}s (limit 2.0s)"

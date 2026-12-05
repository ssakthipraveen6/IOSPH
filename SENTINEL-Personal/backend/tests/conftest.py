"""Shared test helpers. The example app YAML takes its servers from inventory-example/hosts/<app>.ini."""
import shutil
from pathlib import Path

EXAMPLE_HOSTS = Path(__file__).parents[2] / "inventory-example" / "hosts"


def copy_example_hosts(apps_dir) -> None:
    """Copy the example hosts files into the hosts folder next to ``apps_dir``."""
    dst = Path(apps_dir).parent / "hosts"
    dst.mkdir(parents=True, exist_ok=True)
    for f in EXAMPLE_HOSTS.glob("*.ini"):
        if not f.name.startswith("_"):
            shutil.copyfile(f, dst / f.name)

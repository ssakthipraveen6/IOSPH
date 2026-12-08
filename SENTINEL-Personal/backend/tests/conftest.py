"""Shared test helpers. The example app YAML takes its servers from fixtures/inventory-example/hosts/<app>.ini."""
import os
import shutil
from pathlib import Path

# The example inventory uses *.example.internal URLs and the tests answer them with mock
# transports. A real install skips such placeholder endpoints (no polls, no "down" alerts);
# tests/jobs/test_e2e_fixes_1206.py checks that with the setting off.
os.environ.setdefault("SENTINEL_ALERT_ON_PLACEHOLDER_ENDPOINTS", "true")

EXAMPLE_HOSTS = Path(__file__).parents[2] / "fixtures/inventory-example" / "hosts"


def copy_example_hosts(apps_dir) -> None:
    """Copy the example hosts files into the hosts folder next to ``apps_dir``."""
    dst = Path(apps_dir).parent / "hosts"
    dst.mkdir(parents=True, exist_ok=True)
    for f in EXAMPLE_HOSTS.glob("*.ini"):
        if not f.name.startswith("_"):
            shutil.copyfile(f, dst / f.name)

"""Agents get a CA path that exists on their own host (go-live fixes, step 8).

Before: probe.json carried SENTINEL_CA_BUNDLE, the SENTINEL VM's own path
(C:\\sentinel\\certs\\corp-ca.pem). On an app host that file does not exist, so
ssl.create_default_context(cafile=...) raised FileNotFoundError when the launcher read the
ingest token from CyberArk, and the collector never started.
"""
import json
from pathlib import Path

from sentinel.collect.agent_config import render_probe_config
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore

ROOT = Path(__file__).parents[3]
VM_CA = r"C:\sentinel\certs\corp-ca.pem"


def _probe(settings: Settings, os_family: str) -> dict:
    store = InventoryStore(ROOT / "fixtures/inventory-example")
    store.reload()
    host = next(h for c in store.current.apps["jenkins"].components for h in c.hosts)
    return json.loads(render_probe_config(host, store.current, settings, os_family=os_family))


def _ccp(**kw) -> Settings:
    return Settings(_env_file=None, environment="staging", ccp_url="https://ccp.bank.local", agent_ccp_app_id="SENT",
                    agent_ccp_safe="S", ca_bundle=VM_CA, **kw)


def test_agents_never_get_the_sentinel_vm_ca_path():
    for os_family in ("linux", "windows"):
        # None: the host's own trust store, as the probe already uses for SENTINEL's URL.
        assert _probe(_ccp(), os_family)["ca_bundle"] is None


def test_agent_ca_file_is_chosen_per_operating_system():
    s = _ccp(agent_ca_bundle_linux="/etc/sentinel-agent/corp-ca.pem",
             agent_ca_bundle_windows=r"C:\ProgramData\SENTINEL\agent\corp-ca.pem")
    assert _probe(s, "linux")["ca_bundle"] == "/etc/sentinel-agent/corp-ca.pem"
    assert _probe(s, "windows")["ca_bundle"] == r"C:\ProgramData\SENTINEL\agent\corp-ca.pem"


def test_probe_json_carries_jenkins_agent_files_from_the_node_group():
    """probe.jenkins_agent_files in the app YAML reached no host before (20 Dec round 6)."""
    from sentinel.inventory.loader import Inventory
    from sentinel.inventory.models import AppFile

    app = AppFile.model_validate({
        "app": "jenkins", "name": "Jenkins", "owner_group": "devops", "snow_ci": "CI-J",
        "node_groups": [{
            "id": "win-build", "name": "Windows agents", "role": "build_agent", "os": "windows",
            "owner_group": "devops", "hosts": ["jnk-win-001"],
            "probe": {"jenkins_agent_files": [r"C:\jenkins\agent.bat", r"FILL-C:\jenkins\agent.bat"]},
        }],
    })
    inv = Inventory(apps={"jenkins": app}, components={})
    out = json.loads(render_probe_config("jnk-win-001", inv, Settings(_env_file=None, environment="staging")))
    assert out["jenkins_agent_files"] == [r"C:\jenkins\agent.bat"]  # FILL example path left out

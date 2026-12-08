import os
from pathlib import Path
import shutil
import subprocess
import pytest
import yaml

from sentinel.collect.agent_config import render_agent_config
from sentinel.collect.gateway_config import render_gateway_config
from sentinel.collect.k8s_values import render_k8s_values
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.inventory.models import Component
from tests.conftest import copy_example_hosts


def _linux_checkable(win_yaml: str) -> str:
    """Swap Windows-only receivers for a stand-in so the Linux binary can check the rest.

    The real Windows receivers are checked by the Windows step in CI; everything
    else in the Windows agent config (processors, exporters, pipelines) is checked here.
    """
    doc = yaml.safe_load(win_yaml)
    renames = {}
    for name in list(doc.get("receivers", {})):
        if name.startswith(("windowsperfcounters", "windowseventlog")):
            new = "filelog/winstandin_" + name.replace("/", "_")
            doc["receivers"][new] = {"include": ["C:/does-not-matter.log"]}
            del doc["receivers"][name]
            renames[name] = new
    for pipe in doc.get("service", {}).get("pipelines", {}).values():
        pipe["receivers"] = [renames.get(r, r) for r in pipe.get("receivers", [])]
    if renames:
        # filelog stand-ins emit logs; move them out of metrics pipelines.
        for pname, pipe in doc["service"]["pipelines"].items():
            if pname.startswith("metrics"):
                pipe["receivers"] = [r for r in pipe["receivers"] if not r.startswith("filelog/winstandin_")] or ["hostmetrics"]
    return yaml.safe_dump(doc)


def test_otelcol_validate(tmp_path):
    bin_path = os.environ.get("OTELCOL_BIN") or shutil.which("otelcol-contrib")
    if not bin_path:
        pytest.skip("otelcol-contrib binary not available")

    example_dir = Path(__file__).parents[3] / "fixtures/inventory-example"
    (tmp_path / "shared.yaml").write_text((example_dir / "shared.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True, exist_ok=True)
    (apps_dir / "jenkins.yaml").write_text((example_dir / "apps/jenkins.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    copy_example_hosts(apps_dir)
    (apps_dir / "dbmix.yaml").write_text(
        """
app: dbmix
name: DB engines
owner_group: dba-team
snow_ci: CI-DBMIX
components:
  - {id: ora, kind: database, name: Oracle, owner_group: dba-team, engine: oracle, service_name: ORCLPDB1, hosts: [ora-01]}
  - {id: mssql, kind: database, name: SQL Server, owner_group: dba-team, engine: sqlserver, hosts: [sql-01]}
  - {id: vip, kind: avi_vs, name: VIP, owner_group: net}
log_rules:
  - {source: avi, min_level: WARN, sample_percent: 5}
""",
        encoding="utf-8",
    )
    store = InventoryStore(tmp_path)
    result = store.reload()
    assert not result.errors, result.errors
    assert {"jenkins", "dbmix"} <= set(store.current.apps)
    settings = Settings(environment="staging", inventory_dir=tmp_path)

    win_cfg = tmp_path / "agent-win.yaml"
    win_cfg.write_text(_linux_checkable(render_agent_config("jnk-ctl-01", store.current, settings, os_family="windows")), encoding="utf-8")
    lin_cfg = tmp_path / "agent-lin.yaml"
    lin_cfg.write_text(render_agent_config("jnk-ctl-01", store.current, settings, os_family="linux"), encoding="utf-8")
    gw_cfg = tmp_path / "gateway.yaml"
    gw_cfg.write_text(render_gateway_config(store.current, settings), encoding="utf-8")

    ds_yaml, cl_yaml = render_k8s_values(Component(id="k8s", kind="k8s_cluster", name="K8s", owner_group="ops"), store.current, settings)
    k8s_cfg = tmp_path / "k8s-ds.yaml"
    k8s_cl_cfg = tmp_path / "k8s-cluster.yaml"
    for values, target in ((ds_yaml, k8s_cfg), (cl_yaml, k8s_cl_cfg)):
        values_doc = yaml.safe_load(values)
        assert values_doc["extraEnvs"][0]["name"] == "SENTINEL_INGEST_TOKEN"
        doc = values_doc["config"]
        # In-cluster service-account files do not exist on a build agent: check the
        # rest of the config with auth switched off (validation only).
        for rname, rcfg in doc.get("receivers", {}).items():
            if rname.startswith(("kubeletstats", "k8s_cluster", "k8sobjects")) and isinstance(rcfg, dict):
                rcfg["auth_type"] = "none"
        target.write_text(yaml.safe_dump(doc), encoding="utf-8")

    # Gateway with its HTTPS listener (self-signed pair, validation only).
    from datetime import datetime, timedelta, timezone

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "gw.test")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + timedelta(days=1)).sign(key, hashes.SHA256()))
    (tmp_path / "gw.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (tmp_path / "gw.key").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                         serialization.NoEncryption()))
    tls_settings = settings.model_copy(update={"gateway_tls_certfile": str(tmp_path / "gw.pem"),
                                               "gateway_tls_keyfile": str(tmp_path / "gw.key")})
    gw_tls_cfg = tmp_path / "gateway-tls.yaml"
    gw_tls_cfg.write_text(render_gateway_config(store.current, tls_settings), encoding="utf-8")
    assert "cert_file:" in gw_tls_cfg.read_text(encoding="utf-8")

    gw_text = gw_cfg.read_text(encoding="utf-8")
    for needle in ("oracledb/dbmix-ora:", "sqlserver/dbmix-mssql:", "sqlquery/dbmix-ora:", "sqlquery/dbmix-mssql:", "sqlquery/jenkins-db:", "logs/avi_", "resource_to_telemetry_conversion"):
        assert needle in gw_text, needle

    import re

    env = dict(os.environ)
    for cfg in (win_cfg, lin_cfg, gw_cfg, gw_tls_cfg, k8s_cfg, k8s_cl_cfg):
        for name in re.findall(r"\$\{env:([A-Za-z0-9_]+)\}", cfg.read_text(encoding="utf-8")):
            env.setdefault(name, "validate-only")
    for cfg in (win_cfg, lin_cfg, gw_cfg, gw_tls_cfg, k8s_cfg, k8s_cl_cfg):
        proc = subprocess.run([bin_path, "validate", f"--config={cfg}"], env=env, capture_output=True, text=True)
        assert proc.returncode == 0, f"{cfg.name}: {proc.stderr[-2000:]}"

from pathlib import Path
from sentinel.config import Settings
from sentinel.doctor import Check, run as run_doctor
from sentinel.cli import main as cli_main
from sentinel.inventory.loader import InventoryStore
from sentinel.secrets import SecretRef, configure_secrets, reset_secrets
from tests.conftest import copy_example_hosts


def _inv(tmp_path: Path):
    example_dir = Path(__file__).parents[2] / "fixtures/inventory-example"
    (tmp_path / "shared.yaml").write_text((example_dir / "shared.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    apps = tmp_path / "apps"
    apps.mkdir(parents=True, exist_ok=True)
    (apps / "jenkins.yaml").write_text(
        (example_dir / "apps/jenkins.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    copy_example_hosts(apps)
    store = InventoryStore(tmp_path)
    assert store.reload().errors == []
    return store.current


def test_doctor_reports_closed_port_by_flow_name(tmp_path):
    inv = _inv(tmp_path)
    settings = Settings(
        environment="staging",
        inventory_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'doc.db'}",
        clickhouse_nodes=["https://ch1:8443", "https://ch2:8443"],
        victoria_nodes=["http://vm1:8428"],
    )

    def fake_connect(addr, timeout=5):
        host, port = addr
        if host == "ch2" and port == 8443:
            raise ConnectionRefusedError("Connection refused")
        class DummySock:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def close(self): pass
        return DummySock()

    checks = run_doctor(settings, inv, connect=fake_connect)
    ch2 = next(c for c in checks if c.flow == "gateway→clickhouse_2")
    assert ch2.ok is False
    assert ch2.state == "unreachable"
    assert "ch2:8443" in ch2.detail


def test_doctor_never_prints_secret_values(tmp_path, capsys):
    inv = _inv(tmp_path)

    class SecretProv:
        def fetch(self, ref: SecretRef) -> str:
            return "s3cr3t"

    sec_file = tmp_path / "secrets.yaml"
    sec_file.write_text("avi-ro:\n  app_id: A\n  safe: S\n  object: O\n", encoding="utf-8")
    settings = Settings(
        environment="staging",
        inventory_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'doc2.db'}",
        secrets_file=sec_file,
    )
    configure_secrets(settings, provider=SecretProv())
    try:
        checks = run_doctor(settings, inv, connect=lambda addr, timeout=5: type("S", (), {"__enter__": lambda s: s, "__exit__": lambda *a: None, "close": lambda s: None})())
        for c in checks:
            assert "s3cr3t" not in c.detail
            assert "s3cr3t" not in c.flow
    finally:
        reset_secrets()


def test_unset_optional_integration_is_not_configured(tmp_path):
    inv = _inv(tmp_path)
    settings = Settings(
        environment="staging",
        inventory_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'doc3.db'}",
        smtp_host="",
        manager_emails=[],
        ai_base_url="",
        nas_rest_url="",
    )
    checks = run_doctor(
        settings,
        inv,
        connect=lambda addr, timeout=5: type("S", (), {"__enter__": lambda s: s, "__exit__": lambda *a: None, "close": lambda s: None})(),
    )
    smtp = next(c for c in checks if c.flow == "smtp")
    assert smtp.ok is True
    assert smtp.state == "not_configured"


def test_every_configured_secret_is_listed():
    import yaml

    secrets_yaml = yaml.safe_load((Path(__file__).parents[2] / "config" / "secrets.yaml").read_text(encoding="utf-8")) or {}
    s = Settings(environment="prod")
    for field_name in type(s).model_fields:
        if field_name.endswith("_secret"):
            val = getattr(s, field_name)
            if isinstance(val, str) and val and field_name != "session_secret":
                assert val in secrets_yaml, f"{field_name}={val} missing from config/secrets.yaml"

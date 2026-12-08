from pathlib import Path

from sentinel import setup_check
from sentinel.config import Settings

ROOT = Path(__file__).parents[2]


def test_template_placeholders_are_all_listed(tmp_path, monkeypatch):
    env = tmp_path / "sentinel.env"
    env.write_text((ROOT / "config" / "sentinel.env.example").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("SENTINEL_CONFIG_FILE", str(env))
    s = Settings(_env_file=None, environment="prod", inventory_dir=ROOT / "fixtures/inventory-example",
                 secrets_file=ROOT / "config" / "secrets.yaml", secret_provider="ccp", directory="ldap")
    gaps = setup_check.run(s)
    fills = [g for g in gaps if g.area == "settings" and "placeholder" in g.what]
    template_fills = sum(1 for line in env.read_text().splitlines() if "FILL" in line and not line.startswith("#"))
    assert len(fills) == template_fills
    # The example inventory uses example.internal hosts, which must be reported.
    assert any(g.area == "inventory" and "placeholder" in g.what for g in gaps)
    assert setup_check.blocking(gaps)
    text = setup_check.render(gaps)
    assert "item(s) to fill in" in text


def test_every_needed_secret_has_a_cyberark_entry():
    """The shipped secrets.yaml covers every secret the settings and gateway need."""
    from sentinel.inventory.loader import Inventory

    s = Settings(_env_file=None, environment="prod", secrets_file=ROOT / "config" / "secrets.yaml",
                 secret_provider="ccp", servicenow_url="https://sn", avi_url="https://avi", ai_base_url="https://ai")
    inv = Inventory(apps={}, components={}, shared={})
    gaps = setup_check._secret_gaps(s, inv, fetch=None)
    assert gaps == [], [g.what for g in gaps]


def test_secret_that_cannot_be_read_is_reported(tmp_path):
    from sentinel.inventory.loader import Inventory

    s = Settings(_env_file=None, secrets_file=ROOT / "config" / "secrets.yaml", secret_provider="ccp")
    inv = Inventory(apps={}, components={}, shared={})

    def fetch(name):
        if name == "clickhouse-password":
            raise KeyError(name)
        return "x"

    gaps = setup_check._secret_gaps(s, inv, fetch=fetch)
    assert [g.what for g in gaps if "clickhouse-password" in g.what]
    assert all("could not be read" in g.what for g in gaps)


def test_postgres_password_comes_from_the_secret_store(monkeypatch):
    from sentinel.db import make_engine
    import sentinel.secrets as sec

    monkeypatch.setattr(sec, "get_secret", lambda n: "pg-pw" if n == "postgres-password" else "")
    engine = make_engine("postgresql+psycopg://sentinel@db.invalid:5432/sentinel", "postgres-password")
    captured = {}
    from sqlalchemy import event

    @event.listens_for(engine, "do_connect")
    def _grab(dialect, conn_rec, cargs, cparams):
        captured.update(cparams)
        raise RuntimeError("stop before network")

    try:
        engine.connect()
    except Exception:
        pass
    assert captured.get("password") == "pg-pw"
    assert "pg-pw" not in str(engine.url)


def test_secret_without_yaml_entry_uses_the_default_safe():
    from sentinel.secrets import SecretCache, SecretRef

    seen = []

    class P:
        def fetch(self, ref: SecretRef) -> str:
            seen.append(ref)
            return "v"

    SecretCache(P(), {}, default_app_id="SENT", default_safe="SAFE1").get("jenkins-token")
    assert seen == [SecretRef(app_id="SENT", safe="SAFE1", object="jenkins-token")]

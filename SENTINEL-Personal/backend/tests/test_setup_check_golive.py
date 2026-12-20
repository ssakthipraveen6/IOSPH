"""setup-check findings from the 8 Dec go-live review (go-live fixes, step 3)."""
import shutil
from pathlib import Path

from sentinel import setup_check
from sentinel.config import Settings
from sentinel.inventory.loader import Inventory, InventoryStore
from sentinel.inventory.shared import SharedItem

ROOT = Path(__file__).parents[2]


def _inventory(tmp_path: Path, off_apps: tuple[str, ...] = ()) -> Inventory:
    inv = tmp_path / "inventory"
    shutil.copytree(ROOT / "fixtures" / "inventory-example", inv)
    for app in off_apps:
        p = inv / "apps" / f"{app}.yaml"
        text = p.read_text(encoding="utf-8")
        assert "\nenabled: true\n" in text
        p.write_text(text.replace("\nenabled: true\n", "\nenabled: false\n", 1), encoding="utf-8")
    store = InventoryStore(inv)
    assert store.reload().errors == []
    return store.current


def test_secrets_of_switched_off_apps_are_not_needed(tmp_path):
    inv = _inventory(tmp_path, off_apps=("aquasec",))
    needed = setup_check.needed_secrets(Settings(_env_file=None), inv)
    assert "aquasec-token" not in needed
    assert "aquasec-db-readonly" not in needed
    assert "sonarqube-token" in needed


def test_laptop_admin_names_are_a_gap_with_real_sign_in():
    s = Settings(_env_file=None, directory="ldap", admin_users=["dev", "admin"])
    gaps = [g for g in setup_check._settings_gaps(s) if g.where == "SENTINEL_ADMIN_USERS"]
    assert len(gaps) == 1 and "dev" in gaps[0].what and "admin" in gaps[0].what
    assert gaps[0] in setup_check.blocking(gaps)


def test_real_admin_names_and_the_fake_directory_are_fine():
    named = Settings(_env_file=None, directory="ldap", admin_users=["praveen"])
    fake = Settings(_env_file=None, environment="staging", directory="fake", admin_users=["dev"])
    for s in (named, fake):
        assert not [g for g in setup_check._settings_gaps(s) if g.where == "SENTINEL_ADMIN_USERS"]


def test_example_directory_names_in_shared_yaml_are_reported():
    item = SharedItem(id="corp-ldap", kind="ldap", name="AD", owner_group="iam", snow_ci="CI-AD", host="ad.bank.local",
                      bind_dn="CN=svc-sentinel-mon,OU=Service,DC=corp,DC=example", base_dn="DC=corp,DC=example")
    gaps = setup_check._inventory_gaps(Inventory(apps={}, components={}, shared={"corp-ldap": item}), [])
    assert sum(1 for g in gaps if "DC=example" in g.what) == 2


def test_real_directory_names_are_not_reported():
    item = SharedItem(id="corp-ldap", kind="ldap", name="AD", owner_group="iam", snow_ci="CI-AD", host="ad.bank.local",
                      bind_dn="CN=svc-sentinel-mon,OU=Service,DC=bank,DC=local", base_dn="DC=bank,DC=local")
    gaps = setup_check._inventory_gaps(Inventory(apps={}, components={}, shared={"corp-ldap": item}), [])
    assert not [g for g in gaps if "corp-ldap" in g.what]

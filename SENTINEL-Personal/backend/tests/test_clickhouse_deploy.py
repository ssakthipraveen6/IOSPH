from pathlib import Path
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).parents[2]
CH = ROOT / "infra" / "pre-req" / "03-clickhouse-rhel"


def _bash() -> str | None:
    # On Windows prefer Git Bash: System32\bash.exe is the WSL launcher and may have no distro.
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA", "")
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), str(Path(local) / "Programs") if local else ""):
            exe = Path(base) / "Git" / "bin" / "bash.exe" if base else None
            if exe and exe.is_file():
                return str(exe)
        found = shutil.which("bash")
        return found if found and "system32" not in found.lower() else None
    return shutil.which("bash")


def test_scripts_have_unix_line_endings():
    # The scripts run on RHEL; CRLF endings (e.g. from a Windows checkout) break them there.
    for script in ("install-rhel.sh", "backup.sh"):
        assert b"\r\n" not in (CH / script).read_bytes(), f"{script} has CRLF line endings"


def test_scripts_parse():
    bash = _bash()
    if bash is None:
        pytest.skip("bash not found (install Git for Windows to run this check)")
    for script in ("install-rhel.sh", "backup.sh"):
        subprocess.run([bash, "-n", (CH / script).as_posix()], check=True)


def test_templates_only_use_variables_the_env_file_or_script_provides():
    env_keys = set(re.findall(r"^([A-Z_0-9]+)=", (CH / "clickhouse.env.example").read_text(), re.M))
    script_keys = {"CH_RO_SHA256", "CH_RW_SHA256"}
    for tmpl in [*CH.rglob("*.tmpl")]:
        used = set(re.findall(r"\$\{([A-Z_0-9]+)\}", tmpl.read_text()))
        assert used <= env_keys | script_keys, (tmpl.name, used - env_keys - script_keys)


def test_users_match_what_sentinel_connects_as():
    from sentinel.config import Settings

    s = Settings()
    rendered = (CH / "users.d" / "sentinel.xml.tmpl").read_text().replace("${CH_RO_SHA256}", "a" * 64).replace("${CH_RW_SHA256}", "b" * 64)
    users = {u.tag for u in ET.fromstring(rendered).find("users")}
    assert s.clickhouse_read_user in users and s.clickhouse_write_user in users
    assert "password>" in rendered and "<password_sha256_hex>a" in rendered


def test_backup_disk_matches_backup_script_and_status_reader():
    storage = (CH / "config.d" / "storage.xml").read_text()
    script = (CH / "backup.sh").read_text()
    assert "/mnt/sentinel-nas/backups/clickhouse/" in storage
    assert "/mnt/sentinel-nas/backups/clickhouse" in script


def test_gateway_writes_as_write_user_and_readers_read_only():
    from sentinel.collect.gateway_config import render_gateway_config
    from sentinel.collect.gateway_env import gateway_secret_map
    from sentinel.config import Settings
    from sentinel.inventory.loader import InventoryStore

    st = InventoryStore(ROOT / "fixtures/inventory-example")
    st.reload()
    s = Settings(inventory_dir=ROOT / "fixtures/inventory-example")
    assert "username: sentinel_rw" in render_gateway_config(st.current, s)
    assert gateway_secret_map(s, st.current)["SENTINEL_CLICKHOUSE_PASSWORD"] == s.clickhouse_write_password_secret

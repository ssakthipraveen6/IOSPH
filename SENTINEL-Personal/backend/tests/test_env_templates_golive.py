"""Shipped server settings templates and installer (go-live fixes, step 6).

Before: the templates gave admin to the user names "dev" and "admin" even with AD sign-in,
pointed SENTINEL_SECRETS_FILE into C:\\sentinel\\current (replaced on every upgrade) and named
no CA for the database certificate (sslmode=verify-full then looks in the service
account's profile).
"""
from pathlib import Path
import re

import pytest

from sentinel import setup_check
from sentinel.config import Settings

ROOT = Path(__file__).parents[2]
TEMPLATES = ("config/sentinel.env", "config/sentinel.env.example")


def _values(rel: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in (ROOT / rel).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, val = line.split("=", 1)
            out[key.strip()] = val.strip()
    return out


def _install() -> str:
    return (ROOT / "infra/pre-req/01-windows-services/install.ps1").read_text(encoding="utf-8")


@pytest.mark.parametrize("rel", TEMPLATES)
def test_template_gives_roles_only_through_ad_groups(rel):
    s = Settings(_env_file=ROOT / rel)
    assert s.directory == "ldap"
    assert s.admin_users == [] and s.viewer_users == []
    assert "sentinel-admins" in s.group_roles
    assert not [g for g in setup_check._settings_gaps(s) if g.where == "SENTINEL_ADMIN_USERS"]


@pytest.mark.parametrize("rel", TEMPLATES + ("backend/sentinel.env",))
def test_template_keeps_secrets_yaml_outside_the_release_folder(rel):
    assert _values(rel)["SENTINEL_SECRETS_FILE"] == r"C:\sentinel\config\secrets.yaml"


def test_installer_puts_secrets_yaml_in_the_config_folder_once():
    text = _install()
    m = re.search(r'\$SecretsFile = Join-Path \$Dirs\.Config "secrets\.yaml"\s*\n'
                  r'if \(-not \(Test-Path \$SecretsFile\)\) \{\n(.*?)\n\}', text, re.S)
    assert m, "install.ps1 must copy secrets.yaml only when C:\\sentinel\\config has none"
    assert 'Copy-Item (Join-Path $BundleRoot "config\\secrets.yaml") $SecretsFile' in m.group(1)
    # Before the first-run stop, so both files are waiting to be filled in.
    assert text.index("$SecretsFile = ") < text.index("exit 2")


@pytest.mark.parametrize("rel", TEMPLATES)
def test_template_names_the_ca_for_the_database_certificate(rel):
    v = _values(rel)
    url = v["SENTINEL_DATABASE_URL"]
    assert "sslmode=verify-full" in url
    m = re.search(r"[?&]sslrootcert=([^&]+)", url)
    assert m and m.group(1) == v["SENTINEL_CA_BUNDLE"].replace("\\", "/")


@pytest.mark.parametrize("rel", TEMPLATES)
def test_template_edits_kept_every_line_number(rel):
    # docs/rollout/production-readiness-map.md and docs/archive/go-live-tasks-simple.md cite these lines.
    lines = (ROOT / rel).read_text(encoding="utf-8").splitlines()
    shift = 2 if rel == "config/sentinel.env" else 0
    assert lines[32 + shift].startswith("SENTINEL_SECRETS_FILE=")
    assert lines[54 + shift].startswith("SENTINEL_DATABASE_URL=")
    assert lines[112 + shift].startswith("SENTINEL_ADMIN_USERS=")
    assert lines[113 + shift].startswith("SENTINEL_VIEWER_USERS=")


def test_excel_limits_present_once():
    lines = (ROOT / "config/sentinel.env.example").read_text(encoding="utf-8").splitlines()
    for key in (
        "SENTINEL_EXCEL_MAX_UPLOAD_MB",
        "SENTINEL_EXCEL_MAX_ROWS",
        "SENTINEL_EXCEL_MAX_SHEETS",
        "SENTINEL_EXCEL_MAX_CHARTS",
    ):
        hits = [ln for ln in lines if ln.startswith(f"{key}=")]
        assert len(hits) == 1, f"{key} should appear once uncommented, found {len(hits)}"


def test_doc_line_refs_match_env_example():
    env_lines = (ROOT / "config/sentinel.env.example").read_text(encoding="utf-8").splitlines()
    pattern = re.compile(r"sentinel\.env\.example`?\s*\(?(?:lines?\s*)?(\d+)(?:\s*[-–]\s*(\d+))?")
    for md in (ROOT / "docs").rglob("*.md"):
        text = md.read_text(encoding="utf-8", errors="ignore")
        if "sentinel.env.example" not in text:
            continue
        for line in text.splitlines():
            m = pattern.search(line)
            if not m:
                continue
            start, end = int(m.group(1)), int(m.group(2) or m.group(1))
            keys = re.findall(r"\b(SENTINEL_[A-Z0-9_]+)\b", line)
            for key in keys:
                if any(
                    1 <= ln <= len(env_lines) and env_lines[ln - 1].startswith(f"{key}=")
                    for ln in range(start, end + 1)
                ):
                    continue
                if any(1 <= ln <= len(env_lines) and env_lines[ln - 1].startswith("SENTINEL_") for ln in range(start, end + 1)):
                    raise AssertionError(f"{md.name}: {key} not found at sentinel.env.example:{start}-{end}")

"""Contract tests keeping config.py, config/sentinel.env.example and config/secrets.yaml in sync."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from sentinel.config import Settings

ROOT = Path(__file__).resolve().parents[2]
ENV_EXAMPLE = ROOT / "config" / "sentinel.env.example"
SECRETS_YAML = ROOT / "config" / "secrets.yaml"


def test_env_example_matches_settings_fields():
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    found = set(re.findall(r"^\s*#?\s*SENTINEL_([A-Z0-9_]+)\s*=", text, re.M))
    fields = {k.upper() for k in Settings.model_fields}
    missing = sorted(fields - found)
    extra = sorted(found - fields)
    assert not missing, f"Settings fields missing from config/sentinel.env.example: {missing}"
    assert not extra, f"Unknown SENTINEL_* keys in config/sentinel.env.example: {extra}"


def test_secrets_yaml_no_duplicate_keys_and_covers_settings():
    raw = SECRETS_YAML.read_text(encoding="utf-8")
    top_keys: list[str] = []
    for line in raw.splitlines():
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(?:#.*)?$", line)
        if m:
            top_keys.append(m.group(1))
    seen: set[str] = set()
    dups: list[str] = []
    for k in top_keys:
        if k in seen:
            dups.append(k)
        seen.add(k)
    assert not dups, f"Duplicate top-level keys in config/secrets.yaml: {dups}"

    data = yaml.safe_load(raw) or {}
    assert isinstance(data, dict)
    defaults = Settings()
    missing_secrets: list[str] = []
    for field_name in Settings.model_fields:
        if field_name.endswith("_secret") and field_name != "session_secret":
            val = getattr(defaults, field_name)
            if isinstance(val, str) and val and val not in data:
                missing_secrets.append(f"{field_name}={val}")
    assert not missing_secrets, f"Setting *_secret defaults missing from config/secrets.yaml: {missing_secrets}"

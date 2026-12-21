"""Secrets the gateway and VictoriaMetrics need, handed to the child process only.

Nothing is written to disk or to machine/user environment variables: the launcher
fetches each value from CyberArk (or Conjur) at start and passes it in the child's
environment, which only that process can read.
"""
from __future__ import annotations

from typing import Callable


def db_secret_name(app_id: str, comp_id: str, comp_secret: str | None) -> str:
    return comp_secret or f"{app_id}-{comp_id}-db-readonly"


def db_env_key(app_id: str, comp_id: str) -> str:
    return f"SENTINEL_DB_{app_id.upper().replace('-', '_')}_{comp_id.upper().replace('-', '_')}_PASSWORD"


def gateway_secret_map(settings, inventory) -> dict[str, str]:
    """Environment variable name -> secret name, for every ${env:...} in gateway.yaml."""
    wanted: dict[str, str] = {}
    for name in settings.ingest_tokens or ["SENTINEL_INGEST_TOKEN"]:
        wanted[name] = name
    wanted["SENTINEL_CLICKHOUSE_PASSWORD"] = settings.clickhouse_write_password_secret
    if settings.victoria_password_secret:
        wanted["SENTINEL_VICTORIA_PASSWORD"] = settings.victoria_password_secret
    for cid, comp in sorted(inventory.components.items()):
        if comp.kind != "database":
            continue
        app_id, comp_id = cid.split("/", 1)
        app = inventory.apps.get(app_id)
        # Same rule as render_gateway_config: a database switched off in YAML (itself or its
        # app) gets no receiver, so its password is not needed. In prod a missing secret
        # stops the gateway, so asking for these would block one-app-at-a-time rollouts.
        if not comp.enabled or (app is not None and not app.enabled):
            continue
        wanted[db_env_key(app_id, comp_id)] = db_secret_name(app_id, comp_id, comp.secret)
    return wanted


def resolve_env(wanted: dict[str, str], get_secret: Callable[[str], str]) -> tuple[dict[str, str], list[str]]:
    """Fetch each secret. Returns (env, missing secret names)."""
    env: dict[str, str] = {}
    missing: list[str] = []
    for env_name, secret_name in wanted.items():
        try:
            env[env_name] = get_secret(secret_name)
        except Exception:
            missing.append(secret_name)
    return env, sorted(set(missing))

"""Lists everything still to fill in before SENTINEL can collect data.

Used by ``sentinel setup-check``, by ``install.ps1`` (stops on blanks) and by
``sentinel doctor``. It only reads files and settings; ``--fetch`` also tries each
secret in the secret store.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
from typing import Callable

import yaml

from sentinel.config import Settings

PLACEHOLDER = re.compile(r"FILL|example\.(internal|com)|\bchangeme\b", re.IGNORECASE)
# The shipped shared.yaml directory entries use DC=example; PLACEHOLDER does not match that.
EXAMPLE_DN = re.compile(r"\bDC=example\b", re.IGNORECASE)


def is_placeholder(value: str | None) -> bool:
    """True for a value still holding the shipped example text (FILL, example.internal, changeme)."""
    return bool(value) and bool(PLACEHOLDER.search(str(value)))


def is_unfilled(value: str | None) -> bool:
    """True for a FILL-... value: never a real address, so never polled, even on a test rig that
    sets alert_on_placeholder_endpoints to answer on example.internal hosts."""
    return bool(value) and "FILL" in str(value).upper()


def all_placeholders(values) -> bool:
    """True when there is at least one value and every one is still an example value."""
    values = [v for v in (values or []) if v]
    return bool(values) and all(is_placeholder(v) for v in values)


def app_not_set_up(app, settings=None) -> bool:
    """An app whose API URL components are all example values: not filled in yet.

    Such apps are not polled and raise no outage alerts (Data readiness says why), unless
    ``alert_on_placeholder_endpoints`` is set (test rigs that answer on example hosts).
    """
    if getattr(settings, "alert_on_placeholder_endpoints", False):
        return False
    return all_placeholders([h for c in app.components if c.kind == "url" for h in (c.hosts or [])])


@dataclass
class Gap:
    area: str  # settings | inventory | secrets | files
    where: str
    what: str


def _env_file_gaps(path: Path) -> list[Gap]:
    gaps: list[Gap] = []
    if not path.is_file():
        return [Gap("settings", str(path), "sentinel.env not found (install.ps1 creates it from the template)")]
    for n, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = (p.strip() for p in line.split("=", 1))
        if PLACEHOLDER.search(val):
            gaps.append(Gap("settings", f"{path.name}:{n}", f"{key} still has a placeholder ({val})"))
    return gaps


def _settings_gaps(s: Settings) -> list[Gap]:
    from sentinel.main import check_startup

    gaps = [Gap("settings", "startup check", p) for p in check_startup(s)] if s.environment == "prod" else []
    required = {
        "database_url": s.database_url.startswith("postgresql"),
        "victoria_nodes": bool(s.victoria_nodes),
        "clickhouse_nodes": bool(s.clickhouse_nodes),
        "ingest_vip": bool(s.ingest_vip),
        "ldap_url": bool(s.ldap_url),
        "public_url": bool(s.public_url) and "localhost" not in s.public_url,
    }
    if s.secret_provider == "ccp":
        required.update(ccp_url=bool(s.ccp_url), ccp_client_cert=bool(s.ccp_client_cert), ccp_client_key=bool(s.ccp_client_key))
    if s.secret_provider == "conjur":
        required.update(conjur_url=bool(s.conjur_url), conjur_account=bool(s.conjur_account))
    if s.environment == "prod":
        required.update(tls_certfile=bool(s.tls_certfile), tls_keyfile=bool(s.tls_keyfile),
                        agent_ccp_app_id=bool(s.agent_ccp_app_id), agent_ccp_safe=bool(s.agent_ccp_safe))
    for name, ok in required.items():
        if not ok:
            gaps.append(Gap("settings", f"SENTINEL_{name.upper()}", "not set"))
    if s.directory != "fake":
        laptop_names = sorted({"dev", "admin"} & {u.strip().lower() for u in s.admin_users})
        if laptop_names:
            gaps.append(Gap("settings", "SENTINEL_ADMIN_USERS",
                            f"still lists the laptop user name(s) {', '.join(laptop_names)}: an AD account with "
                            "that name would get admin. Set it to [] and give roles with SENTINEL_GROUP_ROLES"))
    optional = {"servicenow_url": "ServiceNow incidents and changes", "avi_url": "Avi virtual services",
                "ai_base_url": "AI log analysis", "smtp_host": "e-mail alerts and reports",
                "ntp_server": "NTP offset on Windows hosts", "ldap_bind_dn": "default LDAP monitor account",
                "jira_url": "open Jira issues", "github_api_url": "open GitHub issues",
                "rota_url": "on-call rota sync from the wiki (upload still works)",
                "dynatrace_url": "Dynatrace problems on the Alerts page"}
    for name, feature in optional.items():
        if not getattr(s, name):
            gaps.append(Gap("optional", f"SENTINEL_{name.upper()}", f"not set: {feature} stays off"))
    if s.sso_enabled:
        from sentinel.auth.sso import sso_config_problem

        problem = sso_config_problem(s)
        if problem:
            gaps.append(Gap("settings", "SSO", problem))
    for name in ("tls_certfile", "tls_keyfile", "ca_bundle", "ccp_client_cert", "ccp_client_key", "ssh_known_hosts"):
        val = getattr(s, name, "")
        if val and not Path(val).is_file():
            gaps.append(Gap("files", f"SENTINEL_{name.upper()}", f"file not found: {val}"))
    return gaps


def needed_secrets(s: Settings, inventory) -> dict[str, str]:
    """Secret name -> what uses it."""
    from sentinel.collect.gateway_env import gateway_secret_map

    out: dict[str, str] = {}
    for field in type(s).model_fields:
        if field.endswith("_secret") and field != "session_secret":
            val = getattr(s, field)
            if isinstance(val, str) and val:
                optional_feature = {"ai_key_secret": s.ai_base_url, "servicenow_user_secret": s.servicenow_url,
                                    "servicenow_password_secret": s.servicenow_url, "avi_user_secret": s.avi_url,
                                    "avi_password_secret": s.avi_url,
                                    "sso_client_secret_secret": s.sso_enabled,
                                    "rota_token_secret": s.rota_url and s.rota_auth == "bearer",
                                    "rota_user_secret": s.rota_url and s.rota_auth == "basic",
                                    "rota_password_secret": s.rota_url and s.rota_auth == "basic",
                                    "jira_token_secret": s.jira_url,
                                    "jira_user_secret": s.jira_url and s.jira_auth == "basic",
                                    "github_token_secret": s.github_api_url,
                                    "dynatrace_token_secret": s.dynatrace_url}
                if field in optional_feature and not optional_feature[field]:
                    continue
                out[val] = f"setting {field}"
    for secret in gateway_secret_map(s, inventory).values():
        out.setdefault(secret, "gateway")
    for app_id, app in inventory.apps.items():
        if not app.enabled:
            continue  # switched off in YAML: nothing of it is polled, so none of its secrets are read
        for c in app.components:
            if c.secret and c.enabled:
                out.setdefault(c.secret, f"{app_id}/{c.id}")
        for j in app.journeys:
            if not j.enabled:
                continue
            for step in j.steps:
                extra = step.model_extra or {}
                names = [extra.get("secret")] + [
                    (a.get("fill_from_secret") or {}).get("secret")
                    for a in extra.get("actions") or [] if isinstance(a, dict)
                ]
                for name in names:
                    if isinstance(name, str) and name:
                        out.setdefault(name, f"{app_id} journey {j.name}")
    for sid, item in inventory.shared.items():
        if not item.enabled:
            continue
        if item.secret:
            out.setdefault(item.secret, f"shared/{sid}")
        if item.kind == "sso" and item.oidc_token_url and not item.secret:
            out.setdefault(f"{sid}-oidc-client-secret", f"shared/{sid}")
    return out


def _inventory_gaps(inventory, errors) -> list[Gap]:
    gaps = [Gap("inventory", e.file, e.message) for e in errors]
    if not inventory.apps:
        gaps.append(Gap("inventory", "SENTINEL_INVENTORY_DIR", "no app YAML files found"))
    for app_id, app in sorted(inventory.apps.items()):
        if not app.enabled:
            continue
        for c in app.components:
            for h in c.hosts:
                if PLACEHOLDER.search(h):
                    gaps.append(Gap("inventory", f"{app_id}.yaml", f"component {c.id}: host is a placeholder ({h})"))
            if c.kind in ("url", "database", "server") and c.enabled and not c.hosts:
                gaps.append(Gap("inventory", f"{app_id}.yaml", f"component {c.id}: no hosts"))
        for g in app.node_groups:
            if g.enabled and g.expected_count == 0 and g.discovery != "none":
                gaps.append(Gap("inventory", f"{app_id}.yaml", f"node group {g.id}: expected_count is 0"))
            if not g.enabled:
                continue
            if g.discovery == "hosts" and not g.hosts:
                gaps.append(Gap("inventory", f"{app_id}.yaml", f"node group {g.id}: discovery is hosts but it has no hosts"))
            ph = [h for h in g.hosts if PLACEHOLDER.search(h)]
            if ph:
                gaps.append(Gap("inventory", f"hosts/{app_id}.ini", f"node group {g.id}: {len(ph)} placeholder host(s), e.g. {ph[0]}"))
            elif g.discovery == "hosts" and g.expected_count and len(g.hosts) != g.expected_count:
                gaps.append(Gap("inventory", f"{app_id}.yaml", f"node group {g.id}: expected_count {g.expected_count} but {len(g.hosts)} host(s) listed"))
    for sid, item in sorted(inventory.shared.items()):
        if not item.enabled:
            continue
        if item.kind == "ldap" and not item.host:
            gaps.append(Gap("inventory", "shared.yaml", f"{sid}: host not set (LDAP check off)"))
        if item.kind == "sso" and not item.metadata_url:
            gaps.append(Gap("inventory", "shared.yaml", f"{sid}: metadata_url not set (SAML certificate check off)"))
        for val in (item.host, item.metadata_url, item.oidc_token_url):
            if val and PLACEHOLDER.search(val):
                gaps.append(Gap("inventory", "shared.yaml", f"{sid}: placeholder value ({val})"))
        for val in (item.bind_dn, item.base_dn):
            if val and (PLACEHOLDER.search(val) or EXAMPLE_DN.search(val)):
                gaps.append(Gap("inventory", "shared.yaml", f"{sid}: placeholder value ({val})"))
    return gaps


def _secret_gaps(s: Settings, inventory, fetch: Callable[[str], str] | None) -> list[Gap]:
    refs = {}
    if s.secrets_file.is_file():
        refs = yaml.safe_load(s.secrets_file.read_text(encoding="utf-8")) or {}
    else:
        return [Gap("secrets", str(s.secrets_file), "secrets.yaml not found")]
    gaps: list[Gap] = []
    for name, used_by in sorted(needed_secrets(s, inventory).items()):
        has_default = bool(s.ccp_default_app_id and s.ccp_default_safe) or s.secret_provider == "conjur"
        if s.secret_provider == "ccp" and name not in refs and not has_default:
            gaps.append(Gap("secrets", "secrets.yaml", f"'{name}' (used by {used_by}) has no CyberArk entry"))
            continue
        if fetch is not None:
            try:
                fetch(name)
            except Exception as exc:
                gaps.append(Gap("secrets", "secret store", f"'{name}' (used by {used_by}) could not be read: {type(exc).__name__}"))
    return gaps


def run(settings: Settings | None = None, fetch: Callable[[str], str] | None = None) -> list[Gap]:
    from sentinel.inventory.loader import InventoryStore

    s = settings or Settings()
    gaps: list[Gap] = []
    env_file = os.environ.get("SENTINEL_CONFIG_FILE")
    if env_file:
        gaps += _env_file_gaps(Path(env_file))
    gaps += _settings_gaps(s)
    # Never load demo_inventory_dir in setup_check (real install validation only).
    store = InventoryStore(s.inventory_dir)
    result = store.reload()
    gaps += _inventory_gaps(store.current, list(getattr(result, "errors", []) or []))
    gaps += _template_gaps(store.current, Path(s.inventory_dir) / "action-templates.yaml")
    gaps += _credential_gaps(store.current, s)
    gaps += _secret_separation_gaps(store.current, s)
    gaps += _secret_gaps(s, store.current, fetch)
    gaps += check_action_secret_separation(s, store.current)
    return gaps


# Secrets that can CHANGE things (fix actions run Jenkins jobs, WinRM and SSH commands).
_ACTION_SECRET_FIELDS = (
    "jenkins_user_secret", "jenkins_token_secret",
    "winrm_user_secret", "winrm_password_secret",
    "ssh_user_secret", "ssh_password_secret",
)


def _secret_separation_gaps(inventory, s: Settings) -> list[Gap]:
    """Final plan E2: a fix-action secret must never also be a monitoring (read-only) secret.

    Monitoring polls every minute with the component's ``secret``; if that is the account that
    can run jobs, a leak of the polling config gives write access to production."""
    read: dict[str, str] = {}
    for app_id, app in sorted(inventory.apps.items()):
        for comp in app.components:
            if comp.secret:
                read.setdefault(comp.secret, f"{app_id}/{comp.id}")
    gaps: list[Gap] = []
    for field_name in _ACTION_SECRET_FIELDS:
        name = str(getattr(s, field_name, "") or "")
        if name and name in read:
            gaps.append(Gap("settings", "sentinel.env",
                            f"SENTINEL_{field_name.upper()}={name} is also the read secret of {read[name]}: "
                            "use a separate read-only account for monitoring"))
    return gaps


def _template_gaps(inventory, templates_path: Path) -> list[Gap]:
    """Fix actions that reference action-templates.yaml but cannot be expanded (unknown id, bad params)."""
    from sentinel.inventory.action_templates import load_action_templates, resolve_fix_action

    templates = load_action_templates(templates_path)
    gaps: list[Gap] = []
    for app_id, app in sorted(inventory.apps.items()):
        for fa in app.fix_actions:
            if not fa.template:
                continue
            try:
                resolve_fix_action(fa, templates)
            except ValueError as exc:
                gaps.append(Gap("inventory", f"{app_id}.yaml", f"fix action {fa.id}: {exc}"))
    return gaps


def _credential_gaps(inventory, settings: Settings) -> list[Gap]:
    """credentials: / endpoints.licence blocks that cannot give an expiry date yet.

    The worker skips these quietly (the screen shows "unknown"), so the install check names them."""
    gaps: list[Gap] = []
    pvwa_needed = False
    for app_id, app in sorted(inventory.apps.items()):
        if not getattr(app, "enabled", True):
            continue
        where = f"{app_id}.yaml"
        for cred in getattr(app, "credentials", None) or []:
            src = cred.expires_from
            if cred.paired_with:
                continue  # takes the paired certificate's date
            if src == "manual" and cred.expires_at is None:
                gaps.append(Gap("inventory", where, f"credential {cred.id}: expires_from manual needs expires_at"))
            elif src == "tls" and not [e for e in cred.tls_endpoints if e and not is_placeholder(e)]:
                gaps.append(Gap("inventory", where, f"credential {cred.id}: expires_from tls needs tls_endpoints (host:port)"))
            elif src in ("cyberark", "cyberark_file"):
                if is_placeholder(cred.object) or not cred.object:
                    gaps.append(Gap("inventory", where, f"credential {cred.id}: fill object (CyberArk account name)"))
                if src == "cyberark_file" and cred.safe and is_placeholder(cred.safe):
                    gaps.append(Gap("inventory", where, f"credential {cred.id}: fill safe"))
                if src == "cyberark":
                    pvwa_needed = True
                    prop = cred.expiry_property or getattr(settings, "cyberark_expiry_property", "")
                    if not prop or is_placeholder(prop):
                        gaps.append(Gap("inventory", where, f"credential {cred.id}: PVWA expiry property unknown "
                                         "(set SENTINEL_CYBERARK_EXPIRY_PROPERTY or expiry_property)"))
        lic = getattr(getattr(app, "endpoints", None), "licence", None)
        if lic is not None and not lic.path and lic.expires_at is None:
            gaps.append(Gap("inventory", where, "endpoints.licence: set path + expires_field, or a manual expires_at"))
    pvwa_url = str(getattr(settings, "cyberark_pvwa_url", "") or "")
    if pvwa_needed and (not pvwa_url or is_placeholder(pvwa_url)):
        gaps.append(Gap("settings", "sentinel.env", "SENTINEL_CYBERARK_PVWA_URL: needed by credentials with expires_from cyberark"))
    return gaps


def check_action_secret_separation(s: Settings, inventory) -> list[Gap]:
    """Ensure fix-action secret references do not overlap any pack's read-only secret references (E2.2)."""
    ro_secrets: set[str] = set()
    for app in inventory.apps.values():
        if not app.enabled:
            continue
        for c in app.components:
            if c.kind == "url" and c.enabled and c.secret:
                ro_secrets.add(c.secret)
    action_secrets = {
        name: getattr(s, name)
        for name in ("winrm_user_secret", "winrm_password_secret", "ssh_user_secret", "ssh_password_secret", "jenkins_token_secret")
        if getattr(s, name, "")
    }
    gaps: list[Gap] = []
    for field_name, ref in action_secrets.items():
        if ref in ro_secrets:
            gaps.append(
                Gap(
                    "secrets",
                    f"SENTINEL_{field_name.upper()}",
                    f"fix-action secret '{ref}' matches a pack read-only secret reference; use separate credentials",
                )
            )
    return gaps


def blocking(gaps: list[Gap]) -> list[Gap]:
    return [g for g in gaps if g.area != "optional"]


def render(gaps: list[Gap], settings: Settings | None = None) -> str:
    demo_line = f"SENTINEL_DEMO_ENV={str(settings.demo_env).lower()}" if settings is not None else ""
    if not gaps:
        base = "Setup check: nothing left to fill in."
        return f"{base}\n{demo_line}" if demo_line else base
    lines: list[str] = []
    if demo_line:
        lines.append(demo_line)
    for area, title in (("settings", "Settings (sentinel.env)"), ("files", "Files"), ("inventory", "Inventory YAML"),
                        ("secrets", "Secrets"), ("optional", "Optional (features stay off)")):
        items = [g for g in gaps if g.area == area]
        if items:
            lines.append(f"{title}: {len(items)}")
            lines += [f"  - {g.where}: {g.what}" for g in items]
    lines.append(f"{len(blocking(gaps))} item(s) to fill in before data can flow.")
    return "\n".join(lines)

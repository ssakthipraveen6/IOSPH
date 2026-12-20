import os
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_SESSION_SECRET = "dev-session-secret-change-in-production-0000"


class Settings(BaseSettings):
    """Application settings loaded from SENTINEL_* environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="SENTINEL_",
        env_file=os.environ.get("SENTINEL_CONFIG_FILE", r"C:\sentinel\config\sentinel.env"),
        extra="ignore",
    )

    environment: Literal["prod", "staging"] = "staging"
    # Environments people can switch between with the PROD/STAG toggle. Empty means:
    # a prod install shows prod and staging, a staging install shows staging only.
    environments: list[Literal["prod", "staging", "stg_demo"]] = []
    # Environment of inventory items whose YAML gives no env. Empty = same as `environment`.
    inventory_default_env: Literal["prod", "staging"] | None = None
    # Sample-data validation environment (stg_demo). Never enable in prod.
    demo_env: bool = False
    demo_inventory_dir: Path = Path("../fixtures/inventory-demo")
    demo_backfill_days: int = 30
    demo_feed_interval_s: int = 60
    site: Literal["site1", "site2"] = "site1"
    public_url: str = "https://localhost:8443"
    # Site NTP server the Windows probe compares against (Linux uses chrony's own servers).
    ntp_server: str = ""
    # CyberArk CCP object holding the ingest token for host agents. Each host
    # authenticates to CCP with its own client certificate (paths on the host).
    agent_ccp_app_id: str = ""
    agent_ccp_safe: str = ""
    agent_ccp_object: str = "SENTINEL-INGEST-TOKEN"
    agent_ccp_client_cert_linux: str = "/etc/sentinel-agent/ccp-client.pem"
    agent_ccp_client_key_linux: str = "/etc/sentinel-agent/ccp-client.key"
    agent_ccp_client_cert_windows: str = "C:\\ProgramData\\SENTINEL\\agent\\ccp-client.pem"
    agent_ccp_client_key_windows: str = "C:\\ProgramData\\SENTINEL\\agent\\ccp-client.key"
    # CA file on agent hosts for that CyberArk call. Empty = the host's own trust store (the
    # probe uses it for SENTINEL's URL too). Never ca_bundle: that path is on the SENTINEL VMs.
    agent_ca_bundle_linux: str = ""
    agent_ca_bundle_windows: str = ""
    ca_bundle: str = ""
    tls_certfile: str = ""
    tls_keyfile: str = ""
    forwarded_allow_ips: list[str] = []
    ui_dist_dir: Path = Path("../frontend/dist")
    log_dir: Path = Path("C:/sentinel/logs")
    inventory_dir: Path = Path("../fixtures/inventory-example")
    excel_dashboards_dir: Path = Path("../fixtures/excel-dashboards-example")
    excel_max_upload_mb: int = 500
    excel_max_rows: int = 5_000_000
    excel_max_sheets: int = 20
    excel_max_charts: int = 50
    data_dir: Path = Path("data")
    database_url: str = "sqlite:///./sentinel_dev.db"
    # CyberArk name of the PostgreSQL password; empty = password in the URL or cert login.
    database_password_secret: str = ""
    # PostgreSQL connection pool per process (API and worker each have one).
    # The API serves up to 40 requests at once, so the defaults allow 10 + 20 connections.
    db_pool_size: int = 10
    db_max_overflow: int = 20
    # Seconds to wait for a free connection before the request fails.
    db_pool_timeout_s: int = 30
    # Reconnect connections older than this, before a firewall or PostgreSQL drops them.
    db_pool_recycle_s: int = 1800
    victoria_url: str = "http://localhost:8428"
    victoria_nodes: list[str] = ["http://localhost:8428", "http://localhost:8429"]
    # VictoriaMetrics single-node supports one basic-auth user for reads and writes
    # (-httpAuth.username / -httpAuth.password). Empty password secret = no auth (dev).
    victoria_user: str = "sentinel"
    # The API writes its own request counts and timings (sentinel_api_*) to VictoriaMetrics every minute.
    api_metrics_push: bool = True
    victoria_password_secret: str = "victoria-password"
    store_connect_timeout_s: float = 1.5   # a node that does not accept a connection in this time is skipped
    store_read_timeout_s: float = 15.0     # long range queries still get time to answer
    store_node_retry_s: float = 30.0       # how long a failed node is skipped before it is tried again
    slow_request_ms: float = 1000.0        # log a warning when a request takes at least this long
    clickhouse_url: str = "http://localhost:8123"
    clickhouse_nodes: list[str] = ["http://localhost:8123", "http://localhost:8124"]
    clickhouse_cluster: str = "sentinel"
    # API and worker read logs as clickhouse_read_user (SELECT only); the gateway writes
    # as clickhouse_write_user. Both users are created by pre-req/03-clickhouse-rhel/install-rhel.sh.
    clickhouse_user: str = "sentinel_ro"  # kept for older env files; same as clickhouse_read_user
    clickhouse_read_user: str = "sentinel_ro"
    clickhouse_password_secret: str = "clickhouse-password"
    clickhouse_write_user: str = "sentinel_rw"
    clickhouse_write_password_secret: str = "clickhouse-write-password"
    # Gateway OTLP/HTTPS listener; empty = use tls_certfile / tls_keyfile.
    gateway_tls_certfile: str = ""
    gateway_tls_keyfile: str = ""
    ingest_vip: str = "https://ingest.local:4318"
    ingest_fallbacks: list[str] = ["https://vm1.local:4318", "https://vm2.local:4318"]
    # Names of the ingest tokens. Each name is both the CyberArk secret name and the
    # environment variable the gateway receives at start (child process only).
    ingest_tokens: list[str] = ["SENTINEL_INGEST_TOKEN"]

    # Gateway config on this VM. The worker re-renders it when the inventory or
    # the admin switches change, then runs gateway_restart_command.
    gateway_config_path: Path = Path("C:/sentinel/config/gateway.yaml")
    gateway_restart_command: list[str] = [
        "powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "Restart-Service -Name otelcol-gateway",
    ]
    otelcol_bin: str = "C:/sentinel/bin/otelcol-contrib.exe"
    victoria_bin: str = "C:/sentinel/bin/victoria-metrics-prod.exe"
    victoria_data_dir: Path = Path("C:/sentinel/data/victoriametrics")
    victoria_listen: str = ":8428"
    victoria_retention: str = "90d"
    vmbackup_bin: str = "C:/sentinel/bin/vmbackup-prod.exe"
    # PostgreSQL client tools on the VM that runs `sentinel backup postgres` (site1).
    # Kubernetes collectors (Helm chart open-telemetry/opentelemetry-collector).
    k8s_collector_image: str = "otel/opentelemetry-collector-contrib"
    k8s_ingest_token_secret_name: str = "sentinel-ingest-token"
    pg_dump_bin: str = "C:/Program Files/PostgreSQL/16/bin/pg_dump.exe"

    ldap_url: str = "ldaps://localhost:636"
    # Service account used by the directory health check (bind + base search).
    ldap_bind_dn: str = ""
    ldap_bind_password_secret: str = "ldap-monitor-password"
    ldap_base_dn: str = "dc=example,dc=com"
    ldap_upn_suffix: str = "corp.local"
    directory: Literal["ldap", "fake", "local"] = "ldap"
    local_users_file: Path = Path("config/local-users.yaml")
    session_secret: str = DEFAULT_SESSION_SECRET
    # CyberArk name of the cookie-signing key (same value on both VMs, >= 32 chars).
    # When set, it replaces session_secret at start, so no key sits in sentinel.env.
    session_key_secret: str = "session-signing-key"
    group_roles: dict[str, str] = {
        "sentinel-viewers": "viewer",
        "sentinel-operators": "operator",
        "sentinel-managers": "manager",
        "sentinel-admins": "admin",
    }
    # Default role member lists (extend in sentinel.env as JSON arrays, e.g. SENTINEL_ADMIN_USERS='["dev","admin","alice"]').
    admin_users: list[str] = ["dev", "admin"]
    viewer_users: list[str] = ["user"]

    # Single sign-on with OpenID Connect (ADFS, Entra ID, Ping, Keycloak ...). Password
    # sign-in through LDAP stays available. Roles come from the token's groups claim,
    # mapped with group_roles like LDAP groups. Redirect URI: <public_url>/api/auth/sso/callback.
    sso_enabled: bool = False
    sso_issuer: str = ""  # discovery is read from <issuer>/.well-known/openid-configuration
    sso_client_id: str = ""
    # CyberArk name of the client secret; empty = public client (PKCE only).
    sso_client_secret_secret: str = "sso-client-secret"
    sso_scopes: str = "openid profile email"
    sso_username_claim: str = "preferred_username"
    sso_groups_claim: str = "groups"
    sso_label: str = "Sign in with SSO"
    # True: the hourly role re-check asks AD for the user's groups, as for password
    # sign-in (needs the SSO user name to be the AD account name). False: the roles from
    # the token hold until the session ends (8 hours).
    sso_ldap_recheck: bool = True

    secret_provider: Literal["ccp", "conjur", "env"] = "env"
    ccp_url: str = ""
    # AppID and Safe used for any secret name that has no entry in secrets.yaml.
    ccp_default_app_id: str = ""
    ccp_default_safe: str = ""
    ccp_client_cert: str = ""
    ccp_client_key: str = ""
    ccp_ca_bundle: str = ""
    conjur_url: str = ""
    conjur_account: str = ""
    conjur_authn_login: str = ""
    conjur_api_key: str = ""
    secrets_file: Path = Path("config/secrets.yaml")

    ai_base_url: str = ""
    ai_model: str = "internal-model"
    ai_key_secret: str = "ai-api-key"
    ai_allowed_hosts: list[str] = []

    servicenow_url: str = ""
    servicenow_user_secret: str = "servicenow-user"
    servicenow_password_secret: str = "servicenow-password"
    internal_assignment_group: str = "sentinel-ops"

    # Leadership view: patch SLA for open CVEs on our tool hosts (days since first seen).
    cve_sla_critical_days: int = Field(default=15, ge=1, le=365)
    cve_sla_high_days: int = Field(default=30, ge=1, le=365)

    smtp_host: str = ""
    smtp_port: int = 25
    smtp_starttls: bool = False
    smtp_ca_bundle: str = ""
    smtp_user_secret: str = ""
    smtp_password_secret: str = ""
    smtp_from: str = "sentinel@corp.local"
    manager_emails: list[str] = []
    # Open critical alerts nobody acknowledges go to the secondary on-call person
    # from the uploaded rota (oncall_region picks the rota rows), or to
    # escalation_email when no rota row covers today.
    escalation_after_min: int = 15
    # How often app size counts (repositories, projects, controllers) are read from each app's API.
    app_counts_interval_s: int = 900
    # Endpoints still holding the shipped example value (example.internal, FILL, changeme) are
    # not polled and raise no "down" alerts; Data readiness lists them as not configured.
    # Set true only for test rigs that answer on example hosts.
    alert_on_placeholder_endpoints: bool = False
    oncall_region: str = "UTC"
    # The on-call rota workbook on the wiki (e.g. a Confluence attachment download URL).
    # When set, the sync_rota job reads it every rota_sync_interval_s, like an upload.
    rota_url: str = ""
    rota_auth: Literal["none", "bearer", "basic"] = "bearer"
    rota_token_secret: str = "rota-token"  # bearer: personal access token
    rota_user_secret: str = "rota-user"  # basic: user name and password secrets
    rota_password_secret: str = "rota-password"
    rota_sync_interval_s: int = 3600
    escalation_email: str = ""
    report_recipients: list[str] = []
    report_schedules: list[dict] = [{"kind": "weekly", "day": 0, "hour": 9, "minute": 0, "timezone": "UTC"}]
    dual_approval_users: list[str] = []

    # Open issues view: Jira and GitHub (per-app projects and repos in the app YAML ``issues:``).
    jira_url: str = ""
    jira_api: Literal["server", "cloud"] = "server"  # server = Data Center (/rest/api/2/search)
    jira_auth: Literal["bearer", "basic"] = "bearer"  # bearer = personal access token
    jira_token_secret: str = "jira-token"  # bearer token, or the API token for basic
    jira_user_secret: str = "jira-user"  # basic only: user name or e-mail
    github_api_url: str = ""  # https://api.github.com or https://<ghe-host>/api/v3
    github_token_secret: str = "github-issues-token"
    issues_sync_interval_s: int = 900
    issues_max_per_app: int = 500
    series_budget: int = 2_000_000
    # Optional Dynatrace problem feed (read only, token scope problems.read). Empty URL = off.
    # SaaS: https://<env>.live.dynatrace.com ; Managed: https://<host>/e/<environment-id>
    dynatrace_url: str = ""
    dynatrace_token_secret: str = "dynatrace-api-token"
    # Extra problemSelector criteria, e.g. managementZones("DevOps"); status("open") is always added.
    dynatrace_problem_selector: str = ""
    dynatrace_sync_interval_s: int = 300

    avi_url: str = ""
    avi_syslog_port: int = 5514
    avi_user_secret: str = "avi-user"
    avi_password_secret: str = "avi-password"
    nas_rest_url: str = ""
    archive_dir: Path | None = None
    # Daily purge of old history in PostgreSQL (see sentinel/retention.py).
    # Problems, alerts, changes, requests, fix runs, maintenance windows, host file changes
    # and closed CVE findings older than this are deleted. Open items are always kept.
    retention_days: int = 180
    # Audit events are kept longer. With archive_dir set they are first copied to
    # <archive_dir>/audit/audit-<date>.jsonl.gz, then deleted.
    audit_retention_days: int = 365

    winrm_user_secret: str = ""
    winrm_password_secret: str = ""
    winrm_transport: str = "ntlm"
    winrm_https: bool = True
    winrm_ca_bundle: str = ""
    ssh_user_secret: str = ""
    ssh_password_secret: str = ""
    ssh_key_path: str = ""
    ssh_known_hosts: str = ""
    jenkins_url: str = ""
    jenkins_user_secret: str = ""
    jenkins_token_secret: str = ""

    chatops_enabled: bool = False
    chatops_provider: Literal["teams", "slack"] = "slack"
    chatops_webhook_url_secret: str = "chatops-webhook-url"
    chatops_signing_secret: str = "chatops-signing-secret"
    chatops_channel_by_app: dict[str, str] = {}

    # --- Final Plan A3 settings ---
    # S3 binary-store check
    s3_endpoint_url: str = ""
    s3_region: str = "us-east-1"
    s3_bucket: str = ""
    s3_path_style: bool = True
    s3_secret: str = "s3-readonly"
    s3_check_interval_s: int = 300
    # CyberArk PVWA metadata scan
    cyberark_pvwa_url: str = ""
    cyberark_pvwa_secret: str = "cyberark-pvwa-readonly"
    cyberark_expiry_property: str = "FILL-cyberark-expiry-property"
    # Jenkins polling tuning
    jenkins_poll_workers: int = 8
    jenkins_max_controllers_per_poll: int = 50
    jenkins_tier_patterns: dict[str, str] = {"aps": "aps", "dev": "dev"}
    jenkins_top_labels: int = 50
    # Expiry ladder & risk window
    expiry_ladder_days: list[int] = [90, 60, 30, 15, 7, 1]
    at_risk_days: int = 14
    # Cardinality & polling budgets
    series_budget_per_app: int = 20_000
    poll_jitter_pct: int = 20
    budget_pack_per_app: int = 4
    # Apps whose pack is polled at the same time by the poll_packs job (final plan C3).
    pack_poll_workers: int = 6
    budget_winrm: int = 10
    budget_ssh: int = 10
    budget_snmp: int = 4
    budget_url: int = 20
    # API guardrails & rate limits
    api_max_range_days: int = 90
    api_max_points: int = 11_000
    api_rate_interactive_per_s: int = 20
    api_rate_heavy_per_s: int = 2
    # Off only for load tests; on in every real install.
    api_rate_limit_enabled: bool = True
    freshness_multiplier: int = 3
    ui_time_zone: str = "Asia/Kolkata"
    # Home "Agents online" tile: amber below warn %, red below crit %.
    ui_agents_warn_pct: int = 95
    ui_agents_crit_pct: int = 90
    api_workers: int = 1
    logs_stored_columns: bool = False
    map_history_lookback_days: int = 7
    ai_price_per_1k_tokens: float | None = None
    admin_requires_sso: bool = False
    webhook_sources: list[str] = ["jenkins", "argocd", "bitbucket"]
    self_slo_targets: dict[str, float | str] = {}

    ui_max_phase: int = 3

from datetime import datetime
import re
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

ID_PATTERN = r"^[a-z0-9][a-z0-9-]{1,62}$"
LABEL_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,30}$")


def _check_labels(v: dict[str, str]) -> dict[str, str]:
    for k in v:
        if not LABEL_KEY_RE.match(k):
            raise ValueError(f"invalid label key {k!r}: must match ^[a-z][a-z0-9_]{{0,30}}$")
    return v
SlugId = Annotated[str, Field(pattern=ID_PATTERN)]
# One group name or a list of them (``hosts_from: linux`` or ``hosts_from: [web, app]``).
HostGroups = Annotated[list[str], BeforeValidator(lambda v: [v] if isinstance(v, str) else v)]
Region = Literal["emea", "apac", "amer"]
# Which estate an item belongs to. Empty means "same as its app", and an app with no env
# belongs to the environment SENTINEL itself runs in (SENTINEL_ENVIRONMENT).
EnvName = Literal["prod", "staging", "stg_demo"]
AppCategory = Literal[
    "scm",
    "ci_cd",
    "artifact_repository",
    "security_scanner",
    "quality",
    "deploy",
    "testing",
    "internal",
]


class ProbeConfig(BaseModel):
    """Optional host-side sentinel-probe configuration."""

    localhost_url: str | None = None
    nas_paths: list[str] = Field(default_factory=list)
    nas_write_dir: str | None = None
    watch_paths: dict[str, list[str]] = Field(default_factory=dict)
    packages: bool = True
    interval_seconds: int = Field(default=60, ge=10)
    canary: bool = False
    # Dependency discovery: send established TCP connections (see docs/guides/inventory.md).
    connections: bool = True
    ignore_ports: list[int] = Field(default_factory=lambda: [22, 3389, 5985, 5986, 4317, 4318])
    # Jenkins agent script paths (e.g. C:\jenkins\agent.bat, /opt/jenkins/agent.sh) for discovery.
    jenkins_agent_files: list[str] = Field(default_factory=list)
    # Final plan D3: OS services that must be running (Windows service names / systemd units).
    services: list[str] = Field(default_factory=list)


class Component(BaseModel):
    """A single monitored component belonging to an application."""

    id: SlugId
    kind: Literal["server", "database", "avi_vs", "url", "nas_share", "k8s_cluster", "custom_check"]
    name: str
    owner_group: str
    snow_ci: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    role: str | None = None
    hosts: list[str] = Field(default_factory=list)
    # Groups in hosts/<app>.ini whose hosts are added to ``hosts``. When empty and the
    # file has a group named like this component's id, that group is used.
    hosts_from: HostGroups = Field(default_factory=list)
    fix_actions: list[str] = Field(default_factory=list)
    secret: str | None = None
    region: Region | None = None
    env: EnvName | None = None
    site: str | None = None
    keep_unparsed: bool = False
    expect_status: list[int] | None = None
    freshness_seconds: int | None = None
    engine: Literal["postgresql", "oracle", "sqlserver"] = "postgresql"
    port: int | None = None
    # url only (Nexus IQ): the node's admin connector port for /healthcheck (Nexus IQ default 8071).
    admin_port: int | None = Field(default=None, ge=1, le=65535)
    service_name: str | None = None
    instance: str | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    runbook: str = ""

    @field_validator("labels")
    @classmethod
    def _check_comp_labels(cls, v: dict[str, str]) -> dict[str, str]:
        return _check_labels(v)

    @field_validator("runbook")
    @classmethod
    def _check_runbook_url(cls, v: str) -> str:
        s = v.strip()
        if s and not (s.startswith("https://") or s.startswith("http://")):
            raise ValueError(f"runbook must be an http:// or https:// URL, got {s!r}")
        return s
    enabled: bool = True
    paused_until: datetime | None = None
    reason: str | None = None
    probe: ProbeConfig | None = None
    # nas_share only: ids of components or node groups in this app whose servers mount the
    # share. Empty = every server whose probe lists nas_paths (see docs/guides/inventory.md).
    mounted_by: HostGroups = Field(default_factory=list)
    # nas_share only: how SENTINEL reads capacity. rest = SENTINEL_NAS_REST_URL (default);
    # snmp = SNMP v2c to ``filer_host`` (port ``port`` or 161, community from ``secret``),
    # HOST-RESOURCES-MIB; ``volumes`` limits it to these storage names (empty = every disk).
    protocol: Literal["rest", "snmp"] | None = None
    filer_host: str | None = None
    volumes: list[str] = Field(default_factory=list)
    # k8s_cluster only. namespaces: the app's namespaces (links the app to the volumes they
    # mount). api_url: the cluster's API server, read with ``secret`` (a read-only token) to
    # discover NFS volumes. cluster_name: the cluster's name in metrics (default: this id).
    namespaces: list[str] = Field(default_factory=list)
    api_url: str | None = None
    cluster_name: str | None = None


class NodeGroup(BaseModel):
    """A logical pool of hosts/agents/nodes with an expected count."""

    id: SlugId
    name: str
    role: str
    os: Literal["windows", "linux"] | None = None
    region: Region | None = None
    env: EnvName | None = None
    expected_count: int = Field(default=0, ge=0)
    discovery: Literal["pack", "k8s", "hosts", "none"] = "pack"
    hosts: list[str] = Field(default_factory=list)
    # Groups in hosts/<app>.ini whose hosts are added to ``hosts`` (same rules as components).
    hosts_from: HostGroups = Field(default_factory=list)
    warn_below_pct: int = Field(default=90, ge=0, le=100)
    crit_below_pct: int = Field(default=75, ge=0, le=100)
    owner_group: str = "ops"
    snow_ci: str | None = None
    site: str | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    parent: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    enabled: bool = True

    @field_validator("labels")
    @classmethod
    def _check_group_labels(cls, v: dict[str, str]) -> dict[str, str]:
        return _check_labels(v)
    paused_until: datetime | None = None
    reason: str | None = None
    probe: ProbeConfig | None = None


class SignalOverride(BaseModel):
    """Per-app YAML override for a pack key signal."""

    enabled: bool | None = None
    warn: float | None = None
    crit: float | None = None
    title: str | None = None
    pinned: bool | None = None
    paused_until: datetime | None = None
    reason: str | None = None


class LogPatternOverride(BaseModel):
    """Per-app YAML override for a pack crucial log pattern."""

    enabled: bool | None = None
    match: str | None = None
    severity: Literal["warning", "critical"] | None = None
    min_count_5m: int | None = Field(default=None, ge=1)
    paused_until: datetime | None = None
    reason: str | None = None


class FixVerify(BaseModel):
    """Recovery check after a fix action ran: ``expr`` is a MetricsQL/PromQL query that returns
    at least one series, all non-zero, once the service is back (for example
    ``max(jenkins_controller_up{sentinel_component="jenkins/oc-1"}) == 1``)."""

    model_config = ConfigDict(extra="forbid")

    expr: str = Field(min_length=1)
    within_minutes: int = Field(default=10, ge=1, le=240)


class FixAction(BaseModel):
    """An allowed remediation action for an application."""

    id: SlugId
    title: str
    # Either type + target, or template (+ params) from inventory/action-templates.yaml.
    # A template's type, target and risk are filled in when the action runs; params are
    # fixed here in Git (reviewed), never typed in the UI.
    type: Literal["jenkins", "winrm", "ssh", "profile"] | None = None
    target: str = ""
    risk: Literal["low", "normal"] = "normal"
    process: str | None = None
    verify: FixVerify | None = None
    rollback: str | None = None
    template: str | None = None
    params: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _type_target_or_template(self) -> "FixAction":
        if self.template:
            if self.type is not None or self.target:
                raise ValueError(f"fix action '{self.id}': use either template or type/target, not both")
        elif self.type is None or not self.target:
            raise ValueError(f"fix action '{self.id}': type and target are required unless template is set")
        return self


class TargetVersion(BaseModel):
    """Expected version for a category and optional component role."""

    category: str
    role: str | None = None
    version: str


class LogField(BaseModel):
    """Structured field extraction rule for an application's logs."""

    name: SlugId
    kind: Literal["json", "kv", "regex"] = "kv"
    source: str = "message"
    pattern: str | None = None
    materialize: bool = False


class LogRule(BaseModel):
    """Collector-side log filtering and sampling configuration."""

    source: str
    min_level: Literal["DEBUG", "INFO", "WARN", "ERROR"] = "WARN"
    multiline_start: str | None = None
    namespaces: list[str] = Field(default_factory=list)
    sample_percent: int = Field(default=100, ge=1, le=100)
    keep_unparsed: bool = False
    enabled: bool = True
    paused_until: datetime | None = None
    reason: str | None = None
    probe: ProbeConfig | None = None


class ApiField(BaseModel):
    """One value read from the app's own REST API (path is relative to the app URL)."""

    path: str
    field: str  # dotted JSON path, list indexes allowed: "data.0.version"


class LicenceEndpoint(BaseModel):
    path: str = ""
    expires_field: str = ""
    product: str | None = None
    seats_used_field: str | None = None
    seats_total_field: str | None = None
    date_format: str | None = None  # strptime format; default ISO 8601 or epoch seconds/ms
    expires_at: datetime | None = None  # manual expiry date when no vendor API exists
    expiry_ladder_days: list[int] | None = None


class MembersEndpoint(BaseModel):
    path: str
    list_field: str = ""  # dotted path to the list; empty when the response is the list
    name_field: str = "name"
    state_field: str = "status"
    online_values: list[str] = Field(default_factory=lambda: ["online", "up", "connected", "active", "idle", "running", "ok"])
    busy_values: list[str] = Field(default_factory=list)


class AppEndpoints(BaseModel):
    """API endpoints set in the app YAML. When set they are used instead of the pack's built-in call,
    so an unconfirmed or changed vendor API is fixed by editing YAML, not code."""

    version: dict[str, ApiField] = Field(default_factory=dict)
    licence: LicenceEndpoint | None = None
    members: dict[str, MembersEndpoint] = Field(default_factory=dict)  # node group id -> endpoint


class JvmConfig(BaseModel):
    enabled: bool = False
    mode: Literal["agent", "jmx"] = "agent"
    components: list[str] = Field(default_factory=list)
    jmx_port: int | None = Field(default=None, ge=1, le=65535)
    secret: str | None = None


class TracingConfig(BaseModel):
    """Code-level tracing (phase 2, off by default) with the OpenTelemetry Java agent.

    When ``enabled``, ``sentinel agents render-tracing`` writes the agent settings for the
    hosts of ``components`` and the gateway keeps errors, slow requests and ``sample_pct``
    percent of the rest. Span metrics (calls, errors, latency) count every request.
    """

    model_config = {"extra": "forbid"}

    enabled: bool = False
    # OTEL_SERVICE_NAME the agent reports; defaults to the app id.
    service_name: str | None = None
    # Other service names this app reports (for example one per JVM), mapped back to the app.
    services: list[str] = Field(default_factory=list)
    # Components (server kind) whose hosts run the Java agent; empty = every server component.
    components: list[str] = Field(default_factory=list)
    sample_pct: float = Field(default=10.0, ge=0, le=100)
    # Requests slower than this are always kept.
    slow_ms: int = Field(default=1000, ge=50)

    def names(self, app_id: str) -> list[str]:
        return [self.service_name or app_id, *[s for s in self.services if s != (self.service_name or app_id)]]


class JiraIssues(BaseModel):
    """Open Jira issues of this app: a project key, or a JQL that selects open issues."""

    model_config = {"extra": "forbid"}

    project: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{1,30}$")
    # Used as is when set (it must select only open issues), e.g.
    # 'project = PLAT AND component = Jenkins AND statusCategory != Done ORDER BY priority DESC'
    jql: str | None = Field(default=None, max_length=2000)


class GithubIssues(BaseModel):
    """Open GitHub issues (pull requests left out) of these repositories."""

    model_config = {"extra": "forbid"}

    repos: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")]] = Field(default_factory=list)
    labels: list[str] = Field(default_factory=list)  # only issues with all of these labels


class IssuesConfig(BaseModel):
    """Where the Open issues view reads this app's issues (see docs/guides/inventory.md)."""

    model_config = {"extra": "forbid"}

    jira: JiraIssues | None = None
    github: GithubIssues | None = None


class DynatraceConfig(BaseModel):
    """Which Dynatrace problems belong to this app (optional Dynatrace feed)."""

    model_config = {"extra": "forbid"}

    # A problem in any of these management zones (name, case ignored) is this app's.
    management_zones: list[str] = Field(default_factory=list)


JOURNEY_STEP_TYPES = ("http", "git", "jenkins", "upload_download", "browser")


class JourneyStep(BaseModel):
    """One step of a golden journey. The other keys depend on the type (see docs/guides/inventory.md)."""

    model_config = {"extra": "allow"}

    name: str | None = None
    type: Literal["http", "git", "jenkins", "upload_download", "browser"] = "http"


class Journey(BaseModel):
    """A synthetic user journey SENTINEL runs on a schedule (Health checks → Journeys)."""

    model_config = {"extra": "forbid"}

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,62}$")
    enabled: bool = True
    every_s: int = Field(default=300, ge=60, le=86400)
    timeout_s: float = Field(default=120.0, ge=5, le=600)
    # Component the journey tests (its PROD/STG and switch apply); empty = the app itself.
    component: str | None = None
    golden_path: bool = False
    steps: list[JourneyStep] = Field(min_length=1)


class TeamConfig(BaseModel):
    """Owner-group routing configuration from inventory/teams.yaml."""

    id: SlugId
    emails: list[str] = Field(default_factory=list)
    teams_webhook_secret: str = ""
    servicenow_group: str = ""
    oncall_rota: str = ""


class TeamsFile(BaseModel):
    teams: list[TeamConfig] = Field(default_factory=list)


class GoldenPath(BaseModel):
    """An ordered chain of apps that delivery depends on (inventory/golden-path.yaml).

    Example: Bitbucket -> Jenkins -> SonarQube -> Artifactory. Home shows it in this order.
    """

    model_config = {"extra": "forbid"}

    id: SlugId
    name: str
    steps: list[SlugId] = Field(min_length=2)


class GoldenPathFile(BaseModel):
    model_config = {"extra": "forbid"}

    paths: list[GoldenPath] = Field(default_factory=list)


class Credential(BaseModel):
    """A credential, certificate, or key tracked for expiry (TLS, CyberArk PVWA, CCP file, or manual)."""

    id: SlugId
    kind: Literal["certificate", "private_key", "keystore", "password", "ssh_key", "api_token"]
    safe: str = ""
    object: str = ""
    used_by: list[str] = Field(default_factory=list)
    expires_from: Literal["tls", "cyberark", "cyberark_file", "manual"] = "cyberark"
    tls_endpoints: list[str] = Field(default_factory=list)
    paired_with: str | None = None
    expiry_property: str | None = None  # None = settings.cyberark_expiry_property
    expires_at: datetime | None = None
    expiry_ladder_days: list[int] | None = None
    owner_group: str = "ops"

    @model_validator(mode="after")
    def _check_cyberark_file_cert_only(self) -> "Credential":
        if self.expires_from == "cyberark_file" and self.kind != "certificate":
            raise ValueError(
                f"credential {self.id!r}: expires_from='cyberark_file' is allowed only for kind='certificate', got {self.kind!r}"
            )
        return self


class AppFile(BaseModel):
    """Top-level inventory definition for an application (v1 or v2)."""

    schema_: Literal[1, 2] = Field(default=1, alias="schema")
    app: SlugId
    service: str | None = None
    name: str
    owner_group: str
    snow_ci: str
    region: str = "UTC"
    regions: list[Region] = Field(default_factory=list)
    env: EnvName | None = None
    category: AppCategory | None = None
    tier: str | None = None
    pack: str | None = None
    site: str | None = None
    slo_objective: float = 99.9
    enabled: bool = True
    paused_until: datetime | None = None
    reason: str | None = None
    probe: ProbeConfig | None = None
    depends_on_apps: list[str] = Field(default_factory=list)
    components: list[Component] = Field(default_factory=list)
    node_groups: list[NodeGroup] = Field(default_factory=list)
    signals: dict[str, SignalOverride] = Field(default_factory=dict)
    log_patterns: dict[str, LogPatternOverride] = Field(default_factory=dict)
    shared: list[str] = Field(default_factory=list)
    credentials: list[Credential] = Field(default_factory=list)
    runbook: str = ""

    @field_validator("runbook")
    @classmethod
    def _check_app_runbook_url(cls, v: str) -> str:
        s = v.strip()
        if s and not (s.startswith("https://") or s.startswith("http://")):
            raise ValueError(f"runbook must be an http:// or https:// URL, got {s!r}")
        return s
    fix_actions: list[FixAction] = Field(default_factory=list)
    target_versions: list[TargetVersion] = Field(default_factory=list)
    log_rules: list[LogRule] = Field(default_factory=list)
    log_fields: list[LogField] = Field(default_factory=list)
    endpoints: AppEndpoints = Field(default_factory=AppEndpoints)
    tracing: TracingConfig = Field(default_factory=TracingConfig)
    issues: IssuesConfig = Field(default_factory=IssuesConfig)
    journeys: list[Journey] = Field(default_factory=list)
    dynatrace: DynatraceConfig = Field(default_factory=DynatraceConfig)
    processes: list[str] = Field(default_factory=list)
    k8s_namespaces: list[str] = Field(default_factory=list)
    profile: str | None = None
    jvm: "JvmConfig" = Field(default_factory=lambda: JvmConfig())

    model_config = {"populate_by_name": True}

    @model_validator(mode="after")
    def _check_node_group_parents(self) -> "AppFile":
        valid_ids = {c.id for c in self.components} | {g.id for g in self.node_groups}
        for grp in self.node_groups:
            if grp.parent is not None:
                if grp.parent == grp.id or grp.parent not in valid_ids:
                    raise ValueError(
                        f"node_group {grp.id!r} references unknown or invalid parent {grp.parent!r}"
                    )
        return self

    @property
    def schema_version(self) -> int:
        return self.schema_

    def __getattr__(self, name: str):
        if name == "schema":
            return self.schema_
        raise AttributeError(name)

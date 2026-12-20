from collections import defaultdict
from contextlib import asynccontextmanager
import logging
import socket
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from sentinel.ai.client import AiClient
from sentinel.api.actions import router as actions_router
from sentinel.api.ai_usage import router as ai_usage_router
from sentinel.api.app_map import router as app_map_router
from sentinel.api.alerts import router as alerts_router
from sentinel.api.anomalies import router as anomalies_router
from sentinel.api.approvals import router as approvals_router
from sentinel.api.apps import router as apps_router
from sentinel.api.ask import router as ask_router
from sentinel.api.audit import router as audit_router
from sentinel.api.auth import router as auth_router
from sentinel.api.avi_nas import router as avi_nas_router
from sentinel.api.capacity import router as capacity_router
from sentinel.api.changes import router as changes_router
from sentinel.api.chatops import router as chatops_router
from sentinel.api.checks import router as checks_router
from sentinel.api.dashboards import router as dashboards_router
from sentinel.api.excel_dash import router as excel_dash_router
from sentinel.api.databases import router as databases_router
from sentinel.api.estate import entity_router as entity_router, router as estate_router
from sentinel.api.explain import router as explain_router
from sentinel.api.fleet import router as fleet_router
from sentinel.api.errors import install_error_handlers
from sentinel.api.health import router as health_router
from sentinel.api.history import router as history_router
from sentinel.api.hosts import router as hosts_router
from sentinel.api.infra import router as infra_router
from sentinel.api.inbox import router as inbox_router
from sentinel.api.ingest import router as ingest_router
from sentinel.api.inventory import router as inventory_router
from sentinel.api.inventory_view import router as inventory_view_router
from sentinel.api.jenkins_ops import router as jenkins_ops_router
from sentinel.api.journeys import router as journeys_router
from sentinel.api.kubernetes import router as kubernetes_router
from sentinel.api.licences import router as licences_router
from sentinel.api.logs import router as logs_router
from sentinel.api.maintenance import router as maintenance_router
from sentinel.api.management import router as management_router
from sentinel.api.leadership import router as leadership_router
from sentinel.api.shared_infra import router as shared_infra_router
from sentinel.api.metrics_explorer import router as metrics_explorer_router
from sentinel.api.platform import router as platform_router
from sentinel.api.ingest_events import router as ingest_events_router
from sentinel.api.network_paths import router as network_paths_router
from sentinel.api.renewals import router as renewals_router
from sentinel.api.probes import router as probes_router
from sentinel.api.search import router as search_router
from sentinel.api.problems import router as problems_router
from sentinel.api.correlation import router as correlation_router
from sentinel.api.readiness import router as readiness_router
from sentinel.api.issues import router as issues_router
from sentinel.api.dynatrace import router as dynatrace_router
from sentinel.api.risks import router as risks_router
from sentinel.api.traces import services_router, traces_router
from sentinel.api.reports import router as reports_router
from sentinel.api.security import router as security_router
from sentinel.api.scorecard import router as scorecard_router
from sentinel.api.settings import router as settings_router
from sentinel.api.slos import router as slos_router
from sentinel.api.status_page import router as status_router
from sentinel.api.golden_path import router as golden_path_router
from sentinel.api.what_changed import router as what_changed_router
from sentinel.api.subscriptions import router as subscriptions_router
from sentinel.api.switches import router as switches_router
from sentinel.api.topology import router as topology_router
from sentinel.api.versions import router as versions_router
from sentinel.auth.ldap import Directory, LdapDirectory, LocalDirectory, StagingFakeDirectory
from sentinel.auth.roles import SessionUser, get_current_user
from sentinel.config import DEFAULT_SESSION_SECRET, Settings
from sentinel.db import Base, make_engine, make_session_factory, pool_options
from sentinel.http_security import SecurityHeadersMiddleware
from sentinel.logging_setup import ApiMetricsCollector, RequestObservabilityMiddleware
from sentinel.api.cache import CacheInvalidationMiddleware
from sentinel.ratelimit import RateLimitMiddleware
from sentinel.envscope import EnvScopeMiddleware, allowed_environments
from sentinel.inventory.loader import InventoryStore
import sentinel.models  # noqa: F401  (registers every table for create_all)
from sentinel.secrets import SecretProvider, configure_secrets
from sentinel.stores.logs import ClickHouseLogStore, LogStore
from sentinel.stores.metrics import MetricsClient

logger = logging.getLogger(__name__)


class StartupError(RuntimeError):
    """Raised when production startup validation fails."""


def check_startup(settings: Settings) -> list[str]:
    """Return a list of configuration problems for the given settings."""
    problems: list[str] = []
    if not settings.session_key_secret and (
        settings.session_secret == DEFAULT_SESSION_SECRET or len(settings.session_secret) < 32
    ):
        problems.append("session_secret must be changed from default and at least 32 characters")
    if settings.secret_provider == "env":
        problems.append("secret_provider cannot be 'env' in prod")
    if settings.directory == "fake":
        problems.append("directory cannot be 'fake' in prod")
    if getattr(settings, "admin_requires_sso", False):
        from sentinel.auth.sso import sso_config_problem

        sso_problem = sso_config_problem(settings)
        if sso_problem is not None:
            # Otherwise every admin and manager would be locked out.
            problems.append(f"admin_requires_sso is on but SSO is not set up: {sso_problem}")
    if settings.ai_base_url:
        host = urlparse(settings.ai_base_url).hostname or ""
        if host not in settings.ai_allowed_hosts:
            problems.append(f"ai_base_url host '{host}' is not in ai_allowed_hosts")
    if not settings.ssh_known_hosts:
        problems.append("ssh_known_hosts must be set in prod")
    if (settings.manager_emails or settings.report_recipients) and not settings.smtp_host:
        problems.append("smtp_host must be set in prod when manager_emails or report_recipients are set")
    if settings.environment == "prod" and settings.demo_env:
        problems.append("demo_env must be false in prod")
    return problems


def _resolve_directory(settings: Settings, directory: Directory | None) -> Directory:
    if directory is not None:
        return directory
    if settings.directory == "local":
        return LocalDirectory(settings.local_users_file)
    if settings.directory == "fake":
        if settings.environment != "staging":
            raise RuntimeError("Fake directory is only allowed when SENTINEL_ENVIRONMENT=staging")
        return StagingFakeDirectory(
            admin_users=settings.admin_users,
            viewer_users=settings.viewer_users,
        )
    return LdapDirectory(settings)


def create_app(
    settings: Settings | None = None,
    directory: Directory | None = None,
    metrics: MetricsClient | None = None,
    log_store: LogStore | None = None,
    ai_client: AiClient | None = None,
    secret_provider: SecretProvider | None = None,
) -> FastAPI:
    """Create and configure the SENTINEL FastAPI application."""
    resolved = settings or Settings()
    problems = check_startup(resolved)
    if problems:
        if resolved.environment == "prod":
            raise StartupError("; ".join(problems))
        for p in problems:
            logger.warning("Startup check warning: %s", p)

    engine = make_engine(resolved.database_url, resolved.database_password_secret, pool_options(resolved))
    if resolved.database_url.startswith("sqlite"):
        Base.metadata.create_all(engine)
    session_factory = make_session_factory(engine)

    def _audit_secret(name: str) -> None:
        from sentinel.audit import record

        with session_factory() as s:
            record(s, "system", "secret.fetch", name, {})

    configure_secrets(resolved, on_audit=_audit_secret, provider=secret_provider)
    if resolved.session_key_secret:
        from sentinel.secrets import get_secret as _gs

        try:
            key = _gs(resolved.session_key_secret)
        except Exception as exc:
            key = ""
            if resolved.environment == "prod":
                raise StartupError(f"session key secret '{resolved.session_key_secret}' not available: {type(exc).__name__}")
            logger.warning("Session key secret not available; using session_secret from settings")
        if key and len(key) < 32:
            if resolved.environment == "prod":
                raise StartupError("session signing key from the secret store must be at least 32 characters")
            logger.warning("Session key from the secret store is shorter than 32 characters; not used")
        elif key:
            resolved.session_secret = key
    from sentinel.api.view_gate import view_gate

    # A view switched off on the Features page also closes its APIs.
    @asynccontextmanager
    async def _lifespan(app: FastAPI):
        # Push the API's own request metrics to VictoriaMetrics while the API runs.
        flusher = None
        if resolved.api_metrics_push and not resolved.database_url.startswith("sqlite"):
            from sentinel.collect.writer import MetricWriter
            from sentinel.logging_setup import ApiMetricsFlusher
            from sentinel.stores.metrics import victoria_auth

            writer = MetricWriter(resolved.victoria_nodes or [resolved.victoria_url], auth=victoria_auth(resolved))
            flusher = ApiMetricsFlusher(app.state.api_metrics, writer, instance=socket.gethostname())
            flusher.start()
        # Pick up inventory YAML edits without Inventory -> Reload (the worker does the same).
        watcher = getattr(app.state, "inventory_watcher", None)
        if watcher is not None:
            watcher.start()
        try:
            yield
        finally:
            if watcher is not None:
                watcher.stop()
            if flusher is not None:
                flusher.stop()

    app = FastAPI(title="SENTINEL", version="0.1.0", dependencies=[Depends(view_gate)], lifespan=_lifespan)
    app.state.settings = resolved
    app.state.directory = _resolve_directory(resolved, directory)
    app.state.login_failures = defaultdict(list)
    app.state.engine = engine
    app.state.session_factory = session_factory
    from sentinel.secrets import get_secret

    ch_password = ""
    try:
        ch_password = get_secret(resolved.clickhouse_password_secret)
    except Exception:
        pass

    ai_key = ""
    if resolved.ai_base_url and resolved.ai_key_secret:
        try:
            ai_key = get_secret(resolved.ai_key_secret)
        except Exception:
            pass

    custom_metrics = metrics is not None
    if metrics is None:
        from sentinel.stores.metrics import victoria_auth

        metrics = MetricsClient(
            resolved.victoria_nodes or [resolved.victoria_url],
            auth=victoria_auth(resolved),
            connect_timeout=resolved.store_connect_timeout_s,
            read_timeout=resolved.store_read_timeout_s,
            retry_s=resolved.store_node_retry_s,
        )
    from sentinel.demo.guard import EnvGuardedMetrics

    demo_metrics = None
    if resolved.demo_env and not custom_metrics:
        from sentinel.demo.metrics import DemoMetricsClient

        demo_metrics = DemoMetricsClient(resolved.demo_inventory_dir)
    app.state.metrics = EnvGuardedMetrics(metrics, demo_metrics=demo_metrics)
    real_log_store = log_store or ClickHouseLogStore(
        resolved.clickhouse_nodes or [resolved.clickhouse_url],
        username=resolved.clickhouse_read_user,
        password=ch_password,
        connect_timeout=resolved.store_connect_timeout_s,
        read_timeout=resolved.store_read_timeout_s,
        retry_s=resolved.store_node_retry_s,
        stored_columns=resolved.logs_stored_columns,
    )
    from sentinel.stores.traces import RealTraceStore, service_app_map

    real_trace_store = RealTraceStore(
        app.state.metrics,
        real_log_store if isinstance(real_log_store, ClickHouseLogStore) else None,
        lambda name: service_app_map(app.state.inventory_store.everything).get(name),
    )
    if resolved.demo_env:
        from sentinel.demo.logs import DemoLogStore, EnvRoutedLogStore
        from sentinel.demo.traces import DemoTraceStore, EnvRoutedTraceStore

        app.state.log_store = EnvRoutedLogStore(real_log_store, DemoLogStore(resolved.demo_inventory_dir))
        app.state.trace_store = EnvRoutedTraceStore(real_trace_store, DemoTraceStore(resolved.demo_inventory_dir))
    else:
        app.state.log_store = real_log_store
        app.state.trace_store = real_trace_store
    app.state.ai_client = ai_client or AiClient(
        base_url=resolved.ai_base_url,
        model=resolved.ai_model,
        api_key=ai_key,
    )

    from sentinel.exceldash.store import ExcelDashStore

    extra_inv = [resolved.demo_inventory_dir] if resolved.demo_env else []
    inventory_store = InventoryStore(
        resolved.inventory_dir,
        default_env=resolved.inventory_default_env or resolved.environment,
        extra_dirs=extra_inv,
    )
    load_result = inventory_store.reload()
    app.state.inventory_store = inventory_store
    app.state.inventory_errors = load_result.errors
    from sentinel.inventory.watch import InventoryWatcher

    app.state.inventory_watcher = InventoryWatcher(
        inventory_store, on_reload=lambda result: setattr(app.state, "inventory_errors", result.errors)
    )
    extra_excel = [resolved.demo_inventory_dir.parent / "excel-dashboards-demo"] if resolved.demo_env else []
    app.state.excel_dash = ExcelDashStore(
        resolved.excel_dashboards_dir,
        extra_dirs=extra_excel,
        max_rows=resolved.excel_max_rows,
        max_sheets=resolved.excel_max_sheets,
        max_charts=resolved.excel_max_charts,
    )
    app.state.excel_dash.warmup(set(inventory_store.everything.apps))

    @app.get("/api/ping")
    def ping() -> dict:
        return {"status": "ok", "environment": resolved.environment, "environments": allowed_environments(resolved), "ui_max_phase": resolved.ui_max_phase}

    @app.get("/api/bootstrap")
    def bootstrap(request: Request, user: SessionUser = Depends(get_current_user)) -> dict:
        from datetime import datetime, timezone
        from sqlalchemy import or_, select
        from sentinel.api.auth import _user_dict
        from sentinel.api.switches import get_ui_config
        from sentinel.envscope import request_scope
        from sentinel.maintenance import MaintenanceWindowRow

        ui_cfg = get_ui_config(request)
        live_envs = allowed_environments(resolved)
        if user.environments:
            envs = [e for e in live_envs if e in user.environments or e == "stg_demo"]
        else:
            envs = live_envs
        user_payload = _user_dict(user)
        user_payload["environments"] = envs

        active_maintenance: list[dict] = []
        maintenance_notice: str | None = getattr(resolved, "maintenance_notice", None)
        now = datetime.now(timezone.utc)
        try:
            with request.app.state.session_factory() as session:
                stmt = (
                    select(MaintenanceWindowRow)
                    .where(
                        MaintenanceWindowRow.start <= now,
                        or_(MaintenanceWindowRow.end.is_(None), MaintenanceWindowRow.end >= now),
                    )
                    .order_by(MaintenanceWindowRow.start.desc())
                )
                # Only windows of the chosen PROD/STG/DEMO environment (a DEMO window used to
                # show its banner in STG too).
                scope = request_scope(request)
                for w in session.scalars(stmt).all():
                    if not scope.has_maintenance(w.scope):
                        continue
                    if len(active_maintenance) >= 5:
                        break
                    active_maintenance.append({
                        "id": w.id,
                        "reason": w.reason,
                        "scope": w.scope,
                        "end": w.end.isoformat().replace("+00:00", "Z") if w.end else None,
                    })
        except Exception:
            pass

        return {
            "user": user_payload,
            "environments": envs,
            "ui_max_phase": resolved.ui_max_phase,
            "views_off": ui_cfg["views_off"],
            "views_off_detail": ui_cfg["views_off_detail"],
            "active_maintenance": active_maintenance,
            "maintenance_notice": maintenance_notice,
            "time_zone": resolved.ui_time_zone,
            "agents_warn_pct": resolved.ui_agents_warn_pct,
            "agents_crit_pct": resolved.ui_agents_crit_pct,
        }

    app.include_router(auth_router)
    app.include_router(inventory_router)
    app.include_router(health_router)
    app.include_router(audit_router)
    app.include_router(topology_router)
    app.include_router(apps_router)
    app.include_router(ai_usage_router)
    app.include_router(hosts_router)
    app.include_router(infra_router)
    app.include_router(databases_router)
    app.include_router(checks_router)
    app.include_router(logs_router)
    app.include_router(app_map_router)
    app.include_router(alerts_router)
    app.include_router(anomalies_router)
    app.include_router(maintenance_router)
    app.include_router(platform_router)
    app.include_router(inventory_view_router)
    app.include_router(settings_router)
    app.include_router(changes_router)
    app.include_router(chatops_router)
    app.include_router(approvals_router)
    app.include_router(problems_router)
    app.include_router(correlation_router)
    app.include_router(readiness_router)
    app.include_router(risks_router)
    app.include_router(issues_router)
    app.include_router(dynatrace_router)
    app.include_router(services_router)
    app.include_router(traces_router)
    app.include_router(actions_router)
    app.include_router(inbox_router)
    app.include_router(versions_router)
    app.include_router(licences_router)
    app.include_router(kubernetes_router)
    app.include_router(avi_nas_router)
    app.include_router(metrics_explorer_router)
    app.include_router(journeys_router)
    app.include_router(explain_router)
    app.include_router(history_router)
    app.include_router(ask_router)
    app.include_router(management_router)
    app.include_router(leadership_router)
    app.include_router(shared_infra_router)
    app.include_router(slos_router)
    app.include_router(dashboards_router)
    app.include_router(excel_dash_router)
    app.include_router(capacity_router)
    app.include_router(reports_router)
    app.include_router(status_router)
    app.include_router(golden_path_router)
    app.include_router(what_changed_router)
    app.include_router(subscriptions_router)
    app.include_router(switches_router)
    app.include_router(estate_router)
    app.include_router(entity_router)
    app.include_router(fleet_router)
    app.include_router(ingest_router)
    app.include_router(security_router)
    app.include_router(scorecard_router)
    app.include_router(jenkins_ops_router)
    app.include_router(probes_router)
    app.include_router(search_router)
    app.include_router(network_paths_router)
    app.include_router(renewals_router)
    app.include_router(ingest_events_router)
    api_metrics = ApiMetricsCollector()
    app.state.api_metrics = api_metrics
    install_error_handlers(app)
    # Inside RequestObservabilityMiddleware so a 429 still carries X-Request-ID.
    app.add_middleware(CacheInvalidationMiddleware)
    app.add_middleware(RateLimitMiddleware, settings=resolved)
    app.add_middleware(RequestObservabilityMiddleware, collector=api_metrics, slow_request_ms=resolved.slow_request_ms)
    app.add_middleware(SecurityHeadersMiddleware, is_prod=resolved.environment == "prod")
    app.add_middleware(EnvScopeMiddleware, settings=resolved)
    # Added last so GZipMiddleware sits outermost in the ASGI stack.
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    if resolved.ui_dist_dir and resolved.ui_dist_dir.is_dir():
        assets_dir = resolved.ui_dist_dir / "assets"
        if assets_dir.is_dir():
            class _ImmutableAssets(StaticFiles):
                async def get_response(self, path: str, scope: dict):
                    resp = await super().get_response(path, scope)
                    if resp.status_code == 200:
                        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
                    return resp

            app.mount("/assets", _ImmutableAssets(directory=str(assets_dir)), name="assets")
        index_html = resolved.ui_dist_dir / "index.html"

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa_fallback(full_path: str):
            if index_html.is_file():
                return FileResponse(str(index_html), headers={"Cache-Control": "no-cache"})
            return {"detail": "UI bundle not found"}

    return app

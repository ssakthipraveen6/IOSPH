from datetime import datetime, timezone
import json
from pathlib import Path
import re
import httpx
import pytest
from fastapi.testclient import TestClient

from sentinel.ai.client import AiClient
from sentinel.alerts.engine import AlertEngine
from sentinel.auth.ldap import BadCredentials, DirectoryUser
from sentinel.collect.writer import MetricWriter
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.itsm.models import Incident
from sentinel.itsm.servicenow import ItsmUnavailable
from sentinel.jobs.registry import default_jobs
from sentinel.main import create_app
from sentinel.stores.logs import LogLine
from sentinel.stores.metrics import Sample, Series
from sentinel.worker import JobContext, Scheduler
from tests.conftest import copy_example_hosts


class E2EDirectory:
    USERS = {
        "viewer": ["sentinel-viewers"],
        "operator": ["sentinel-operators"],
        "manager": ["sentinel-managers"],
        "admin": ["sentinel-admins"],
    }

    def authenticate(self, username: str, password: str) -> DirectoryUser:
        if username in self.USERS and password == "pw":
            return DirectoryUser(
                username=username,
                display_name=username.title(),
                email=f"{username}@corp.local",
                groups=self.USERS[username],
            )
        raise BadCredentials("bad")

    def groups(self, username: str) -> list[str]:
        return self.USERS.get(username, [])


class FakeVictoria(MetricWriter):
    """In-memory VictoriaMetrics fake storing written samples and answering instant/range queries."""

    def __init__(self) -> None:
        super().__init__([])
        self.samples: dict[tuple[str, tuple[tuple[str, str], ...]], Sample] = {}

    def write(self, samples: list[Sample]) -> None:
        for s in samples:
            key = (s.name, tuple(sorted(s.labels.items())))
            self.samples[key] = s

    def instant(self, expr: str) -> list[Sample]:
        m_name = expr.strip()
        if m_name.startswith("max by"):
            m_name = "sentinel_component_status"
        app_filter = None
        m_app = re.search(r'sentinel_app="([^"]+)"', expr)
        if m_app:
            app_filter = m_app.group(1)
            m_name = expr.split("{", 1)[0].strip()
        comp_filter = None
        m_comp = re.search(r'sentinel_component="([^"]+)"', expr)
        if m_comp:
            comp_filter = m_comp.group(1)
            m_name = expr.split("{", 1)[0].strip()

        out: list[Sample] = []
        for (name, _), sample in self.samples.items():
            if name != m_name:
                continue
            if app_filter and sample.labels.get("sentinel_app") != app_filter:
                continue
            if comp_filter and sample.labels.get("sentinel_component") != comp_filter:
                continue
            out.append(sample)
        return out

    def range(self, expr: str, start: datetime, end: datetime, step_seconds: int) -> list[Series]:
        return [Series(labels=s.labels, points=[(s.at, s.value)]) for s in self.instant(expr)]


class FakeClickHouse:
    def __init__(self) -> None:
        self.lines: list[LogLine] = []

    def search(self, q):
        out = []
        for line in self.lines:
            if q.app and line.app != q.app:
                continue
            if q.component and line.component != q.component:
                continue
            if q.host and line.host != q.host:
                continue
            if q.text and q.text.lower() not in line.message.lower():
                continue
            out.append(line)
        return out[: q.limit]


class FakeSnow:
    def __init__(self) -> None:
        self.down = False
        self.by_corr: dict[str, Incident] = {}
        self.created: list[tuple] = []
        self.links: list[tuple[str, str]] = []
        self.work_notes: list[tuple[str, str]] = []

    def changes(self, ci_ids, start, end):
        if self.down:
            raise ItsmUnavailable("down")
        return []

    def open_incident_for(self, ci_id: str):
        if self.down:
            raise ItsmUnavailable("down")
        return None

    def create_incident(self, draft):
        if self.down:
            raise ItsmUnavailable("down")
        if draft.correlation_id and draft.correlation_id in self.by_corr:
            return self.by_corr[draft.correlation_id]
        inc = Incident(
            number=f"INC{len(self.created) + 1:05d}",
            sys_id=f"sys-{len(self.created) + 1}",
            state="New",
            ci=draft.cmdb_ci,
            short_description=draft.short_description,
        )
        if draft.correlation_id:
            self.by_corr[draft.correlation_id] = inc
        self.created.append((draft, inc))
        return inc

    def link(self, parent, child):
        if self.down:
            raise ItsmUnavailable("down")
        self.links.append((parent.number, child.number))

    def attach(self, incident, filename, png):
        pass

    def add_work_note(self, incident, text):
        if self.down:
            raise ItsmUnavailable("down")
        self.work_notes.append((incident.number, text))


class FakeUrlProbe:
    def measure(self, target, now, ssl_context=None):
        return {"url_dns_ms": 1.0, "url_tcp_ms": 2.0, "url_tls_ms": 3.0}, 60.0


class AlwaysHeldLock:
    held = True

    def acquire(self) -> bool:
        return True


class E2EHarness:
    def __init__(self, app, scheduler, victoria, clickhouse, snow, mail, clock, url_state):
        self.app = app
        self.scheduler = scheduler
        self.victoria = victoria
        self.clickhouse = clickhouse
        self.snow = snow
        self.mail = mail
        self.clock = clock
        self.url_state = url_state


@pytest.fixture
def e2e(tmp_path):
    example_dir = Path(__file__).parents[3] / "fixtures/inventory-example"
    inv_dir = tmp_path / "inv"
    (inv_dir / "apps").mkdir(parents=True)
    (inv_dir / "shared.yaml").write_text((example_dir / "shared.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    for fname in ("jenkins.yaml", "artifactory.yaml", "bitbucket.yaml"):
        txt = (example_dir / "apps" / fname).read_text(encoding="utf-8")
        if fname == "jenkins.yaml":
            txt = txt.replace('hosts: ["https://jenkins.example.internal"]', 'hosts: ["https://jenkins.local"]')
        (inv_dir / "apps" / fname).write_text(txt, encoding="utf-8")
    copy_example_hosts(inv_dir / "apps")

    victoria = FakeVictoria()
    clickhouse = FakeClickHouse()
    snow = FakeSnow()
    mail: list[tuple] = []
    clock = [datetime.now(timezone.utc)]
    url_state = {"status": 200}

    def ai_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode())
        msgs = body.get("messages", [])
        if len(msgs) == 1 and "healthy" in msgs[0].get("content", "").lower():
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": json.dumps({"tool": "app_health", "args": {"app_id": "jenkins"}})}}]},
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps({"text": "Checked app_health for jenkins."})}}]},
        )

    ai = AiClient("https://ai.local/v1", "internal-model", "key", http=httpx.Client(transport=httpx.MockTransport(ai_handler)))
    settings = Settings(
        environment="staging",
        inventory_dir=inv_dir,
        database_url=f"sqlite:///{tmp_path / 'e2e.db'}",
        directory="fake",
        secret_provider="env",
        manager_emails=["mgr@corp.local"],
        ui_max_phase=3,
    )
    app = create_app(
        settings,
        directory=E2EDirectory(),
        metrics=victoria,
        log_store=clickhouse,
        ai_client=ai,
    )
    app.state.servicenow = snow
    app.state.clock = lambda: clock[0]
    app.state.notify_managers = lambda msg, recips: mail.append((msg, recips))

    class FakeExec:
        def execute(self, action, host, req_id):
            return "done", f"cleared workspace on {host}"

    app.state.action_executors = {"jenkins": FakeExec(), "winrm": FakeExec(), "ssh": FakeExec()}

    # Seed baseline healthy metrics for non-URL components in all 3 apps
    now = clock[0]
    seed: list[Sample] = []
    for cid, comp in app.state.inventory_store.current.components.items():
        if comp.kind == "avi_vs":
            seed.extend(
                [
                    Sample({"sentinel_component": cid}, 1.0, now, "avi_vs_up"),
                    Sample({"sentinel_component": cid}, 2.0, now, "avi_pool_members_up"),
                    Sample({"sentinel_component": cid}, 2.0, now, "avi_pool_members_total"),
                ]
            )
        elif comp.kind == "server":
            seed.append(Sample({"sentinel_component": cid}, 40.0, now, "disk_used_pct"))
        elif comp.kind == "database":
            seed.append(Sample({"sentinel_component": cid}, 1.0, now, "db_up"))
        elif comp.kind == "nas_share":
            seed.extend(
                [
                    Sample({"sentinel_component": cid}, 1.0, now, "nas_up"),
                    Sample({"sentinel_component": cid}, 20.0, now, "nas_used_pct"),
                ]
            )
    victoria.write(seed)

    alert_engine = AlertEngine([], victoria, send_fn=lambda a, r: mail.append((a, r)) if r else None)
    probe = FakeUrlProbe()

    def ctx_factory() -> JobContext:
        return JobContext(
            settings=settings,
            inventory_store=app.state.inventory_store,
            writer=victoria,
            now=clock[0],
            metrics=victoria,
            log_store=clickhouse,
            engine=app.state.engine,
            alert_engine=alert_engine,
            snow=snow,
            notifier=mail,
            ai=ai,
            http_factory=lambda: httpx.Client(
                transport=httpx.MockTransport(lambda _r: httpx.Response(url_state["status"], text="status"))
            ),
            transport_probe=probe,
        )

    # Keep jobs with every_s=0 in e2e so every scheduler.tick() runs all non-daily jobs deterministically
    e2e_jobs = [
        type(j)(
            j.name,
            0 if j.at_utc is None else j.every_s,
            j.run,
            at_utc=j.at_utc,
            timeout_s=j.timeout_s,
            phase=j.phase,
        )
        for j in default_jobs()
    ]
    scheduler = Scheduler(e2e_jobs, AlwaysHeldLock(), ctx_factory=ctx_factory, clock=lambda: clock[0].timestamp())
    return E2EHarness(app, scheduler, victoria, clickhouse, snow, mail, clock, url_state)


@pytest.fixture
def e2e_app(e2e):
    return e2e.app


def login_as(client: TestClient, username: str) -> None:
    r = client.post("/api/auth/login", json={"username": username, "password": "pw"})
    assert r.status_code == 200
    client.headers["X-CSRF-Token"] = client.cookies.get("sentinel_csrf", "")

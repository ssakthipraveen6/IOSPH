from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from sentinel.collect.gateway_apply import apply_gateway_config
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.switches import Switches, SwitchState

INV = Path(__file__).parents[3] / "fixtures/inventory-example"


def _store():
    st = InventoryStore(INV)
    st.reload()
    return st


def _first_log_rule(store):
    for app_id, app in store.current.apps.items():
        for rule in app.log_rules:
            return app_id, rule.source
    raise AssertionError("example inventory has no log rule")


def test_switching_off_a_log_rule_rewrites_the_gateway_config_and_restarts(tmp_path):
    store = _store()
    now = datetime.now(timezone.utc)
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    settings = Settings(gateway_config_path=tmp_path / "gateway.yaml", otelcol_bin="", gateway_restart_command=["restart-gw"])
    on = Switches(None, {}, store.current, now)
    first = apply_gateway_config(store.current, settings, on, run=run)
    assert first.state == "applied" and calls == [["restart-gw"]]
    assert apply_gateway_config(store.current, settings, on, run=run).state == "unchanged"
    assert len(calls) == 1

    app_id, source = _first_log_rule(store)
    off = Switches(None, {f"app:{app_id}": SwitchState(on=False, source="admin")}, store.current, now)
    second = apply_gateway_config(store.current, settings, off, run=run)
    assert second.state == "applied" and second.config_hash != first.config_hash
    assert (tmp_path / "gateway.yaml.prev").exists()
    assert len(calls) == 2


def test_no_config_folder_means_nothing_is_written(tmp_path):
    store = _store()
    settings = Settings(gateway_config_path=tmp_path / "missing" / "gateway.yaml", otelcol_bin="")
    res = apply_gateway_config(store.current, settings, Switches(None, {}, store.current, datetime.now(timezone.utc)),
                               run=lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not run")))
    assert res.state == "not_installed" and not (tmp_path / "missing").exists()


def test_invalid_config_is_never_swapped_in(tmp_path):
    store = _store()
    fake_otel = tmp_path / "otelcol"
    fake_otel.write_text("")
    target = tmp_path / "gateway.yaml"
    target.write_text("old: config\n")
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=1, stdout="", stderr="bad receiver")

    settings = Settings(gateway_config_path=target, otelcol_bin=str(fake_otel), gateway_restart_command=["restart-gw"])
    res = apply_gateway_config(store.current, settings, Switches(None, {}, store.current, datetime.now(timezone.utc)), run=run)
    assert res.state == "invalid" and "bad receiver" in res.detail
    assert target.read_text() == "old: config\n"
    assert all(c[0] != "restart-gw" for c in calls)


def test_every_node_job_runs_without_the_leader_lock():
    from sentinel.worker import Job, Scheduler

    ran = []

    class NoLock:
        held = False

        def acquire(self):
            return False

    class W:
        def write(self, s):
            pass

    ctx = SimpleNamespace(engine=None, state={}, inventory_store=_store(), now=datetime.now(timezone.utc),
                          alert_engine=object(), metrics=None, writer=W())
    jobs = [Job("leader_only", 1, lambda c: ran.append("leader")), Job("local", 1, lambda c: ran.append("local"), every_node=True)]
    Scheduler(jobs, NoLock(), ctx_factory=lambda: ctx).tick()
    assert ran == ["local"]

from datetime import datetime, timedelta, timezone
from pathlib import Path

from sentinel.demo.logs import DemoLogStore, EnvRoutedLogStore
from sentinel.envscope import current_env
from sentinel.stores.logs import LogQuery

ROOT = Path(__file__).parents[3]


def test_demo_log_store_filters_and_volume_match():
    store = DemoLogStore(ROOT / "fixtures/inventory-demo")
    now = datetime.now(timezone.utc)
    q = LogQuery(start=now - timedelta(hours=1), end=now, app="demo-jenkins", limit=10000)
    lines = store.search(q)
    assert len(lines) > 0
    assert all(l.app == "demo-jenkins" for l in lines)
    vol = store.volume(q, 300)
    assert sum(n for _, n in vol) == len(lines)

    err_q = LogQuery(start=now - timedelta(hours=1), end=now, app="demo-jenkins", min_level="ERROR", limit=1000)
    err_lines = store.search(err_q)
    assert len(err_lines) > 0
    assert all(l.level == "ERROR" for l in err_lines)


def test_env_routed_log_store_keeps_prod_away_from_demo():
    class _Real:
        def __init__(self):
            self.calls = 0

        def search(self, q):
            self.calls += 1
            return []

        def volume(self, q, step):
            return []

        def facets(self, q, top=10):
            return {}

        def pattern_counts(self, q, patterns, since):
            return {}

    real = _Real()
    demo = DemoLogStore(ROOT / "fixtures/inventory-demo")
    routed = EnvRoutedLogStore(real, demo)
    now = datetime.now(timezone.utc)
    q = LogQuery(start=now - timedelta(hours=1), end=now, limit=10)

    tok = current_env.set("prod")
    try:
        assert routed.search(q) == []
        assert real.calls == 1
    finally:
        current_env.reset(tok)

    tok2 = current_env.set("stg_demo")
    try:
        assert len(routed.search(q)) > 0
        assert real.calls == 1
    finally:
        current_env.reset(tok2)

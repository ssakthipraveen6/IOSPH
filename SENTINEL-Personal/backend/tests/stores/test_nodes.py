import threading

from sentinel.stores.nodes import NodePool


def test_node_pool_order_skip_and_retry():
    now = [100.0]
    pool = NodePool(["http://n1", "http://n2", "http://n3"], retry_s=30.0, clock=lambda: now[0])

    assert pool.ordered() == ["http://n1", "http://n2", "http://n3"]

    pool.mark_failed("http://n1")
    assert pool.ordered() == ["http://n2", "http://n3"]

    # Still skipped before retry_s elapses.
    now[0] = 129.9
    assert pool.ordered() == ["http://n2", "http://n3"]

    # Retried once retry_s has passed.
    now[0] = 130.0
    assert pool.ordered() == ["http://n1", "http://n2", "http://n3"]

    # Recovering removes it from dead map.
    pool.mark_ok("http://n1")
    assert pool.ordered() == ["http://n1", "http://n2", "http://n3"]


def test_node_pool_all_dead_returns_soonest():
    now = [10.0]
    pool = NodePool(["http://n1", "http://n2"], retry_s=30.0, clock=lambda: now[0])

    pool.mark_failed("http://n1")  # dead until 40.0
    now[0] = 15.0
    pool.mark_failed("http://n2")  # dead until 45.0

    # All dead: only n1 (earliest retry) is returned so a request pays 1 timeout, not N.
    assert pool.ordered() == ["http://n1"]


def test_node_pool_thread_safety():
    pool = NodePool(["http://n1", "http://n2", "http://n3"], retry_s=0.05)
    errors: list[Exception] = []

    def worker(idx: int) -> None:
        try:
            for i in range(100):
                nodes = pool.ordered()
                assert len(nodes) >= 1
                if i % 3 == 0:
                    pool.mark_failed(f"http://n{(idx + i) % 3 + 1}")
                else:
                    pool.mark_ok(f"http://n{(idx + i) % 3 + 1}")
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors


def test_node_pool_all_dead_cooldown():
    now = [100.0]
    pool = NodePool(["http://n1"], retry_s=30.0, clock=lambda: now[0], all_dead_cooldown_s=5.0)
    pool.mark_failed("http://n1")
    # First probe after failure is allowed
    assert pool.ordered() == ["http://n1"]
    # Within 5s cooldown, returns [] to fail fast
    now[0] = 102.0
    assert pool.ordered() == []
    # After 5s cooldown, probes once more
    now[0] = 106.0
    assert pool.ordered() == ["http://n1"]

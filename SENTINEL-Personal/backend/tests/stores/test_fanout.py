import time

from sentinel.envscope import current_env
from sentinel.stores.fanout import gather
from sentinel.stores.metrics import StoreUnavailable


def test_fanout_keeps_env():
    tok = current_env.set("staging")
    try:
        res = gather({"env": lambda: current_env.get()}, timeout_s=2.0)
        assert res["env"] == "staging"
    finally:
        current_env.reset(tok)


def test_fanout_timeout_isolated():
    def slow():
        time.sleep(0.5)
        return "late"

    res = gather({"fast": lambda: "ok", "slow": slow}, timeout_s=0.05)
    assert res["fast"] == "ok"
    assert isinstance(res["slow"], StoreUnavailable)

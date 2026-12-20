"""A2: status of shared items (Avi, LDAP/SSO, NAS, PostgreSQL, Kubernetes)."""

from types import SimpleNamespace as NS

from sentinel.inventory.shared_status import read_shared_checks, shared_states


def _inv():
    comp = lambda cid, deps: NS(id=cid, depends_on=deps, enabled=True)  # noqa: E731
    apps = {
        "a1": NS(enabled=True, components=[comp("db", ["shared/pg"]), comp("nas", ["shared/nas"])]),
        "a2": NS(enabled=True, components=[comp("db", ["shared/pg"])]),
        "a3": NS(enabled=True, components=[comp("db", ["shared/pg"])]),
        "off": NS(enabled=False, components=[comp("db", ["shared/pg"])]),
    }
    shared = {
        "pg": NS(kind="db_cluster", enabled=True),
        "nas": NS(kind="nas_filer", enabled=True),
        "ldap": NS(kind="ldap", enabled=True),
        "sso": NS(kind="sso", enabled=True),
        "k8s": NS(kind="k8s_cluster", enabled=True),
        "gone": NS(kind="avi_controller", enabled=False),
    }
    return NS(apps=apps, shared=shared)


def st(s):
    return NS(status=s)


def test_no_data_anywhere_is_no_data_never_healthy():
    out = shared_states(_inv(), {})
    assert {k: v.status for k, v in out.items()} == {
        "shared/gone": "disabled",
        "shared/k8s": "no_data",
        "shared/ldap": "no_data",
        "shared/nas": "no_data",
        "shared/pg": "no_data",
        "shared/sso": "no_data",
    }
    assert out["shared/k8s"].source == "none"
    assert "depends_on" in out["shared/k8s"].reason


def test_derived_from_dependents():
    healthy = shared_states(_inv(), {"a1/db": st("healthy"), "a2/db": st("healthy")})
    assert healthy["shared/pg"].status == "healthy"
    assert healthy["shared/pg"].source == "derived"
    one_bad = shared_states(_inv(), {"a1/db": st("critical"), "a2/db": st("healthy"), "a3/db": st("healthy")})
    assert one_bad["shared/pg"].status == "warning"
    half_bad = shared_states(_inv(), {"a1/db": st("critical"), "a2/db": st("critical"), "a3/db": st("healthy")})
    assert half_bad["shared/pg"].status == "critical"
    # a single critical dependent may be the component itself: only a warning on the shared item
    single = shared_states(_inv(), {"a1/nas": st("critical")})
    assert single["shared/nas"].status == "warning"
    # disabled apps do not count
    assert shared_states(_inv(), {"off/db": st("critical")})["shared/pg"].status == "no_data"


def test_ldap_sso_checks_and_not_ready():
    out = shared_states(_inv(), {}, up={"ldap": 1.0, "sso": 0.0}, not_ready={"k8s": "host not set"})
    assert (out["shared/ldap"].status, out["shared/ldap"].source) == ("healthy", "check")
    assert out["shared/sso"].status == "critical"
    assert (out["shared/k8s"].status, out["shared/k8s"].reason) == ("no_data", "host not set")


def test_own_status_and_alerts_win():
    out = shared_states(_inv(), {"shared/pg": st("warning"), "a1/db": st("healthy")})
    assert (out["shared/pg"].status, out["shared/pg"].source) == ("warning", "check")
    out = shared_states(
        _inv(), {"a1/db": st("healthy")}, up={"ldap": 1.0},
        alerts=[("shared/pg", "warning"), ("shared/pg", "critical"), ("shared/ldap", "warning"), ("a1/db", "critical")],
    )
    assert (out["shared/pg"].status, out["shared/pg"].source) == ("critical", "alert")
    assert out["shared/ldap"].status == "warning"


def test_read_shared_checks_takes_lowest_value():
    samples = {
        "sentinel_ldap_up": [NS(labels={"shared_id": "ldap"}, value=1.0), NS(labels={"shared_id": "ldap"}, value=0.0)],
        "sentinel_sso_up": [NS(labels={"shared_id": "sso"}, value=1.0)],
        "sentinel_shared_check_not_ready": [NS(labels={"shared_id": "k8s", "state": "not_configured"}, value=1.0, reason="host not set")],
    }
    metrics = NS(instant_by_name=lambda names, extra_filters=None: {n: samples.get(n, []) for n in names})
    up, not_ready = read_shared_checks(metrics)
    assert up == {"ldap": 0.0, "sso": 1.0}
    assert not_ready == {"k8s": "host not set"}

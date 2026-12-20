"""Certificates & licences screen: CyberArk credentials are listed once each, and only
certificate objects go on the certificates list (they used to collapse into one row)."""
from datetime import datetime, timezone

from sentinel.api.licences import certificate_list, credential_list
from sentinel.correlate.risks import expiry_risks
from sentinel.envscope import Scope
from sentinel.stores.metrics import Sample

NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)


class FakeMetrics:
    def __init__(self, by_name):
        self.by_name = by_name

    def instant(self, query, extra_filters=None):
        return list(self.by_name.get(query, []))


def _s(labels, value):
    return Sample(labels, float(value), NOW)


def _base(cred, kind, **extra):
    return {"sentinel_app": "jenkins", "credential": cred, "kind": kind, "safe": "JNK",
            "source": "cyberark_file", "owner_group": "devops", **extra}


def _metrics():
    return FakeMetrics({
        "sentinel_credential_days_left": [
            _s(_base("web-cert", "certificate", chain_position="leaf", fingerprint="AA:BB", subject="jenkins.corp.local", used_by="artifactory"), 40),
            _s(_base("web-cert", "certificate", chain_position="chain", fingerprint="CC:DD", subject="Corp Issuing CA"), 900),
            _s(_base("web-key", "key", paired_with="web-cert", used_by="artifactory"), 40),
            _s(_base("svc-pass", "password", source="cyberark"), 5),
        ],
        "sentinel_credential_expiry_unknown": [
            _s(_base("api-token", "token", source="cyberark"), 1),
        ],
        "sentinel_credential_rotation_ok": [
            _s(_base("svc-pass", "password", source="cyberark"), 0),
        ],
        "sentinel_credential_mismatch": [
            _s({**_base("web-cert", "certificate"), "endpoint": "jenkins.corp.local:443"}, 1),
        ],
    })


def _scope():
    return Scope(apps={"jenkins", "artifactory"}, home_apps={"jenkins", "artifactory"}, unknown_ok=True)


def test_only_certificates_go_on_the_certificates_list_one_row_each():
    certs = certificate_list(_metrics(), _scope())
    subjects = sorted(c["subject"] for c in certs)
    assert subjects == ["Corp Issuing CA", "jenkins.corp.local"]
    leaf = next(c for c in certs if c["subject"] == "jenkins.corp.local")
    assert leaf["fingerprint"] == "aabb"
    assert leaf["locations"] == ["CyberArk JNK/web-cert"]
    assert leaf["app"] == "jenkins"
    assert leaf["apps"] == ["artifactory", "jenkins"]  # used_by kept after the fingerprint merge


def test_credential_list_one_row_per_credential_with_unknowns_kept():
    rows = credential_list(_metrics(), _scope())
    by = {r["credential"]: r for r in rows}
    assert set(by) == {"web-cert", "web-key", "svc-pass", "api-token"}
    assert by["web-cert"]["days_left"] == 40          # leaf, not the intermediate (900)
    assert by["web-cert"]["mismatch"] is True
    assert by["web-key"]["used_by"] == ["artifactory"]
    assert by["svc-pass"]["rotation_ok"] is False
    assert by["api-token"]["days_left"] is None and by["api-token"]["expiry_unknown"] is True
    assert [r["credential"] for r in rows][:1] == ["svc-pass"]  # soonest first, unknown last
    assert rows[-1]["credential"] == "api-token"


def test_expiry_risks_include_keys_and_passwords_with_used_by_apps():
    class Dep:
        nodes = {}
    risks = expiry_risks([], [], Dep(), credential_list(_metrics(), _scope()))
    assert len(risks) == 1
    assert risks[0]["detail"] == "credential"
    assert "svc-pass" in risks[0]["title"]
    assert risks[0]["apps"] == ["jenkins"]


def test_store_down_gives_empty_lists():
    from sentinel.stores.metrics import StoreUnavailable

    class Down:
        def instant(self, query, extra_filters=None):
            raise StoreUnavailable("down")
    assert certificate_list(Down(), _scope()) == []
    assert credential_list(Down(), _scope()) == []

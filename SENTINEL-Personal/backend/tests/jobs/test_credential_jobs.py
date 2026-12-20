"""credential_expiry: every source, chains, pairing, mismatch, safety rules."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path

import pytest

from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Credential
from sentinel.jobs.credential_jobs import scan_credentials
from sentinel.secrets.x509_dates import parse_certificates

CERTS = Path(__file__).resolve().parents[1] / "fixtures" / "certs"
NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)


def _inv(*creds: Credential) -> Inventory:
    app = AppFile(app="jenkins", name="J", owner_group="g", snow_ci="CI", components=[], credentials=list(creds))
    return Inventory(apps={"jenkins": app})


def _by(samples, name):
    return [s for s in samples if s.name == name]


def test_cyberark_file_reads_app_safe_and_reports_leaf_and_chain(caplog) -> None:
    chain = (CERTS / "chain-unordered.pem").read_text()
    calls: list[tuple[str, str]] = []

    def fetch(safe: str, obj: str) -> str:
        calls.append((safe, obj))
        return chain

    cred = Credential(id="ui-cert", kind="certificate", safe="JENKINS-SAFE", object="jenkins-ui-crt",
                      expires_from="cyberark_file", used_by=["url"])
    with caplog.at_level(logging.DEBUG):
        out = scan_credentials(_inv(cred), NOW, expiry_property_default="FILL", fetch_object=fetch,
                               tls_reader=lambda h, p: None, pvwa=None)
    assert calls == [("JENKINS-SAFE", "jenkins-ui-crt")]
    days = _by(out, "sentinel_credential_days_left")
    assert len(days) == 3
    leaf = next(s for s in days if s.labels["chain_position"] == "leaf")
    assert leaf.labels["subject"] == "jenkins.corp.local"
    assert leaf.labels["used_by"] == "url"
    exp = parse_certificates(chain)
    leaf_na = next(c for c in exp if c["is_leaf"])["not_after"]
    assert leaf.value == float(int((leaf_na - NOW).total_seconds() // 86400))
    assert not _by(out, "sentinel_credential_expiry_unknown")
    assert not _by(out, "sentinel_credential_rotation_ok")
    assert "BEGIN CERTIFICATE" not in caplog.text


def test_cyberark_file_placeholder_object_is_unknown_without_a_fetch() -> None:
    def fetch(safe: str, obj: str) -> str:
        raise AssertionError("must not fetch a placeholder")

    cred = Credential(id="c1", kind="certificate", safe="FILL-SAFE", object="FILL-obj", expires_from="cyberark_file")
    out = scan_credentials(_inv(cred), NOW, expiry_property_default="FILL", fetch_object=fetch,
                           tls_reader=lambda h, p: None, pvwa=None)
    assert [s.name for s in out] == ["sentinel_credential_expiry_unknown"]


def test_fetch_error_is_unknown_and_never_logs_content(caplog) -> None:
    def fetch(safe: str, obj: str) -> str:
        raise RuntimeError("secret-value-should-not-appear")

    cred = Credential(id="c1", kind="certificate", safe="S", object="o", expires_from="cyberark_file")
    with caplog.at_level(logging.WARNING):
        out = scan_credentials(_inv(cred), NOW, expiry_property_default="FILL", fetch_object=fetch,
                               tls_reader=lambda h, p: None, pvwa=None)
    assert [s.name for s in out] == ["sentinel_credential_expiry_unknown"]
    assert "secret-value-should-not-appear" not in caplog.text


def test_key_paired_with_certificate_uses_its_date_and_manual_works() -> None:
    cert = Credential(id="srv-cert", kind="certificate", expires_from="manual", expires_at=NOW + timedelta(days=9))
    key = Credential(id="srv-key", kind="private_key", expires_from="manual", paired_with="srv-cert")
    out = scan_credentials(_inv(key, cert), NOW, expiry_property_default="FILL", fetch_object=None,
                           tls_reader=lambda h, p: None, pvwa=None)
    days = {s.labels["credential"]: s for s in _by(out, "sentinel_credential_days_left")}
    assert days["srv-cert"].value == 9.0
    assert days["srv-key"].value == 9.0 and days["srv-key"].labels["paired_with"] == "srv-cert"


def test_tls_source_and_mismatch_between_safe_and_server() -> None:
    chain = (CERTS / "chain-unordered.pem").read_text()
    leaf = next(c for c in parse_certificates(chain) if c["is_leaf"])
    other = dict(leaf, sha1="0" * 40)
    served = {("a.corp.local", 443): leaf, ("b.corp.local", 8443): other}
    cred = Credential(id="ui-cert", kind="certificate", safe="S", object="o", expires_from="cyberark_file",
                      tls_endpoints=["a.corp.local:443", "b.corp.local:8443", "FILL-host:443"])
    out = scan_credentials(_inv(cred), NOW, expiry_property_default="FILL", fetch_object=lambda s, o: chain,
                           tls_reader=lambda h, p: served.get((h, p)), pvwa=None)
    mm = {s.labels["endpoint"]: s.value for s in _by(out, "sentinel_credential_mismatch")}
    assert mm == {"a.corp.local:443": 0.0, "b.corp.local:8443": 1.0}

    tls_cred = Credential(id="tls1", kind="certificate", expires_from="tls", tls_endpoints=["a.corp.local", "down.corp.local:443"])
    out2 = scan_credentials(_inv(tls_cred), NOW, expiry_property_default="FILL", fetch_object=None,
                            tls_reader=lambda h, p: served.get((h, p)), pvwa=None)
    [d] = _by(out2, "sentinel_credential_days_left")
    assert d.labels["endpoint"] == "a.corp.local:443" and d.labels["fingerprint"] == leaf["sha1"]


class _Pvwa:
    def __init__(self, meta):
        self.meta = meta
        self.calls = 0

    def get_account_metadata(self, safe, obj):
        self.calls += 1
        return self.meta


@pytest.mark.parametrize(
    ("prop", "expect_days"),
    [("CertExpiry", 30.0), ("FILL-cyberark-expiry-property", None)],
)
def test_pvwa_rotation_always_reported_expiry_only_with_property(prop, expect_days) -> None:
    meta = {"secretManagement": {"status": "failure"},
            "platformAccountProperties": {"CertExpiry": (NOW + timedelta(days=30)).strftime("%Y-%m-%d")}}
    pvwa = _Pvwa(meta)
    creds = [Credential(id=f"k{i}", kind="ssh_key", safe="S", object=f"o{i}", expires_from="cyberark") for i in range(3)]
    out = scan_credentials(_inv(*creds), NOW, expiry_property_default=prop, fetch_object=None,
                           tls_reader=lambda h, p: None, pvwa=pvwa)
    assert pvwa.calls == 3
    rot = _by(out, "sentinel_credential_rotation_ok")
    assert len(rot) == 3 and all(s.value == 0.0 for s in rot)
    days = _by(out, "sentinel_credential_days_left")
    if expect_days is None:
        assert not days and len(_by(out, "sentinel_credential_expiry_unknown")) == 3
    else:
        assert [s.value for s in days] == [expect_days] * 3


def test_pvwa_never_returns_another_accounts_details() -> None:
    import httpx

    from sentinel.secrets.cyberark_pvwa import CyberArkPvwaClient

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/Logon"):
            return httpx.Response(200, json="tok")
        if request.url.path.endswith("/Accounts"):
            return httpx.Response(200, json={"value": [{"name": "jenkins-ui-crt-OLD", "safeName": "S"}]})
        return httpx.Response(200)

    client = CyberArkPvwaClient("https://pvwa.corp.local", "u", "p", http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert client.get_account_metadata("S", "jenkins-ui-crt") is None

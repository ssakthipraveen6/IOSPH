from datetime import date

from sentinel.inventory.models import TargetVersion
from sentinel.versions.drift import CertInfo, VersionItem, dedupe_certs, drift, eol


def test_rule_a_flags_outlier_and_rule_b_flags_group_and_both_deduped():
    items = [
        VersionItem("jenkins", "controller", "os", "h1", "Windows Server 2022"),
        VersionItem("jenkins", "controller", "os", "h2", "Windows Server 2022"),
        VersionItem("jenkins", "controller", "os", "h3", "Windows Server 2016"),
    ]
    targets = [TargetVersion(category="os", role="controller", version="Windows Server 2022")]
    findings = drift(items, targets)
    assert len(findings) == 1
    assert findings[0].host == "h3"
    assert set(findings[0].reasons) == {"peer_drift", "target_drift"}

    targets_new = [TargetVersion(category="os", role="controller", version="Windows Server 2025")]
    findings2 = drift(items, targets_new)
    assert {f.host for f in findings2} == {"h1", "h2", "h3"}


def test_eol_status():
    table = {"os": {"Windows Server 2016": date(2027, 1, 12), "Windows Server 2012": date(2023, 10, 10)}}
    assert eol("os", "Windows Server 2012", date(2026, 11, 29), table) == "past"
    assert eol("os", "Windows Server 2016", date(2026, 11, 29), table) == "near"
    assert eol("os", "Windows Server 2022", date(2026, 11, 29), table) == "ok"


def test_cert_dedupe_and_weak_crypto():
    certs = [
        CertInfo("fp1", "corp.crt", 30, "h1", "sha256", "TLS 1.3"),
        CertInfo("fp1", "corp.crt", 30, "h2", "sha256", "TLS 1.3"),
        CertInfo("fp1", "corp.crt", 30, "h3", "sha256", "TLS 1.3"),
        CertInfo("fp2", "old.crt", 60, "h4", "sha1", "TLS 1.0"),
    ]
    deduped = dedupe_certs(certs)
    assert len(deduped) == 2
    fp1 = next(c for c in deduped if c["fingerprint"] == "fp1")
    assert fp1["locations"] == ["h1", "h2", "h3"]
    fp2 = next(c for c in deduped if c["fingerprint"] == "fp2")
    assert fp2["weak"] is True


def test_certificate_list_merges_url_and_avi_views_of_one_certificate():
    from datetime import datetime, timezone

    from sentinel.api.licences import certificate_list
    from sentinel.envscope import Scope
    from sentinel.stores.metrics import Sample

    now = datetime(2026, 12, 5, tzinfo=timezone.utc)
    data = {
        "url_cert_days_left": [
            Sample(name="url_cert_days_left", value=20.4, at=now, labels={
                "url": "https://jenkins.corp/login", "sentinel_app": "jenkins", "fingerprint": "abcd01", "subject": "jenkins.corp"}),
            Sample(name="url_cert_days_left", value=90.0, at=now, labels={"url": "https://other.corp/", "sentinel_app": "nexus"}),
        ],
        "avi_cert_days_left": [
            Sample(name="avi_cert_days_left", value=20.0, at=now, labels={
                "vs": "jenkins-vip", "sentinel_app": "jenkins", "fingerprint": "SHA1 Fingerprint=AB:CD:01",
                "cert": "jenkins.corp", "sig_alg": "sha1WithRSAEncryption"}),
        ],
    }

    class Metrics:
        def instant(self, query, extra_filters=None):
            return data.get(query, [])

    certs = certificate_list(Metrics(), Scope())
    assert len(certs) == 2
    first = certs[0]
    assert first["subject"] == "jenkins.corp" and first["days_left"] == 20.0
    assert first["locations"] == ["https://jenkins.corp/login", "Avi VS jenkins-vip"]
    assert first["host"] == "jenkins.corp" and first["weak"] is True

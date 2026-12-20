"""x509_dates against real openssl certificates, checked with Python's own decoder."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import ssl

from sentinel.secrets.x509_dates import parse_certificates

CERTS = Path(__file__).resolve().parents[1] / "fixtures" / "certs"


def _oracle(name: str) -> dict:
    return ssl._ssl._test_decode_cert(str(CERTS / name))  # type: ignore[attr-defined]


def _cn(rdns) -> str:
    return next(v for rdn in rdns for k, v in rdn if k == "commonName")


def test_single_pem_matches_python_decoder() -> None:
    exp = _oracle("leaf.pem")
    [c] = parse_certificates((CERTS / "leaf.pem").read_text())
    assert c["not_after"] == datetime.fromtimestamp(ssl.cert_time_to_seconds(exp["notAfter"]), tz=timezone.utc)
    assert c["serial"] == exp["serialNumber"]
    assert c["subject_cn"] == _cn(exp["subject"]) == "jenkins.corp.local"
    assert c["issuer_cn"] == _cn(exp["issuer"])
    assert c["is_leaf"] is True
    assert len(c["sha1"]) == 40 and len(c["sha256"]) == 64


def test_unordered_chain_picks_leaf() -> None:
    certs = parse_certificates((CERTS / "chain-unordered.pem").read_text())
    assert [c["subject_cn"] for c in certs] == ["Sentinel Test Intermediate", "jenkins.corp.local", "Sentinel Test Root CA"]
    assert [c["is_leaf"] for c in certs] == [False, True, False]


def test_der_bytes_and_base64_der() -> None:
    import base64

    der = (CERTS / "leaf.der").read_bytes()
    assert parse_certificates(der)[0]["subject_cn"] == "jenkins.corp.local"
    assert parse_certificates(base64.b64encode(der).decode())[0]["serial"] == _oracle("leaf.pem")["serialNumber"]


def test_no_raw_names_leak_in_output() -> None:
    [c] = parse_certificates((CERTS / "leaf.pem").read_text())
    assert "subject_der" not in c and "issuer_der" not in c

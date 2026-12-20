import base64
from datetime import datetime, timezone

import pytest

from sentinel.collect.tls_cert import read_tls_cert_expiry
from sentinel.inventory.models import Credential
from sentinel.secrets.x509_dates import parse_certificates, parse_der_certificate_dates


def _der_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _tlv(tag: int, body: bytes) -> bytes:
    return bytes([tag]) + _der_len(len(body)) + body


def _make_fake_cert_der(not_before: bytes, not_after: bytes, nb_tag: int = 0x17, na_tag: int = 0x17) -> bytes:
    version = _tlv(0xA0, _tlv(0x02, b"\x02"))
    serial = _tlv(0x02, b"\x01")
    sig_alg = _tlv(0x30, b"")
    issuer = _tlv(0x30, b"")
    validity = _tlv(0x30, _tlv(nb_tag, not_before) + _tlv(na_tag, not_after))
    tbs = _tlv(0x30, version + serial + sig_alg + issuer + validity)
    return _tlv(0x30, tbs)


def test_parse_utctime_generalizedtime_pem_chain_and_bad_input():
    utc_der = _make_fake_cert_der(b"250101000000Z", b"270615120000Z", 0x17, 0x17)
    nb, na = parse_der_certificate_dates(utc_der)  # type: ignore[misc]
    assert nb == datetime(2025, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    assert na == datetime(2027, 6, 15, 12, 0, 0, tzinfo=timezone.utc)

    gen_der = _make_fake_cert_der(b"20250101000000Z", b"20550615120000Z", 0x18, 0x18)
    _, na_gen = parse_der_certificate_dates(gen_der)  # type: ignore[misc]
    assert na_gen == datetime(2055, 6, 15, 12, 0, 0, tzinfo=timezone.utc)

    pem_chain = (
        "-----BEGIN CERTIFICATE-----\n"
        + base64.b64encode(utc_der).decode("ascii")
        + "\n-----END CERTIFICATE-----\n"
        + "-----BEGIN CERTIFICATE-----\n"
        + base64.b64encode(gen_der).decode("ascii")
        + "\n-----END CERTIFICATE-----\n"
    )
    certs = parse_certificates(pem_chain)
    assert len(certs) == 2
    assert certs[0]["not_after"] == na
    assert certs[1]["not_after"] == na_gen

    # Base64 DER without PEM headers
    assert len(parse_certificates(base64.b64encode(utc_der).decode("ascii"))) == 1

    # Broken input does not crash
    assert parse_der_certificate_dates(b"not-a-cert") is None
    assert parse_certificates("!!!not-base64!!!") == []


def test_tls_cert_helper_skips_fill_and_handles_unreachable():
    assert read_tls_cert_expiry("FILL-host.corp.local", 443) == (None, None)
    assert read_tls_cert_expiry("127.0.0.1", 1, timeout_s=0.3) == (None, None)


def test_credential_rejects_cyberark_file_for_non_certificates():
    ok = Credential(id="app-cert", kind="certificate", safe="S", object="obj", expires_from="cyberark_file")
    assert ok.expires_from == "cyberark_file"

    for bad_kind in ("private_key", "keystore", "password", "ssh_key", "api_token"):
        with pytest.raises(ValueError, match="cyberark_file"):
            Credential(id="bad", kind=bad_kind, safe="S", object="obj", expires_from="cyberark_file")

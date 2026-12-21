"""Minimal stdlib ASN.1/DER X.509 certificate validity reader (no ``cryptography`` dependency).

Walks Certificate -> tbsCertificate -> (optional [0] version) -> serial -> signature -> issuer
-> validity (notBefore, notAfter). Supports UTCTime, GeneralizedTime, PEM text, chains, and
base64-encoded DER. Never logs or stores certificate contents.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import re

_PEM_BLOCK_RE = re.compile(
    r"-----BEGIN CERTIFICATE-----\s*(.*?)\s*-----END CERTIFICATE-----",
    re.DOTALL,
)


def _read_tlv(data: bytes, offset: int) -> tuple[int, bytes, int]:
    """Read one ASN.1 DER Tag-Length-Value element."""
    if offset >= len(data):
        raise ValueError("unexpected EOF in DER")
    tag = data[offset]
    offset += 1
    if offset >= len(data):
        raise ValueError("unexpected EOF reading DER length")
    first = data[offset]
    offset += 1
    if first < 0x80:
        length = first
    else:
        num_bytes = first & 0x7F
        if num_bytes == 0 or offset + num_bytes > len(data):
            raise ValueError("invalid DER length")
        length = int.from_bytes(data[offset : offset + num_bytes], "big")
        offset += num_bytes
    end = offset + length
    if end > len(data):
        raise ValueError("DER element exceeds buffer")
    return tag, data[offset:end], end


def _parse_asn1_time(tag: int, value: bytes) -> datetime:
    text = value.decode("ascii")
    if tag == 0x17:  # UTCTime: YYMMDDHHMMSSZ
        yy = int(text[0:2])
        year = 2000 + yy if yy < 50 else 1900 + yy
        return datetime(
            year,
            int(text[2:4]),
            int(text[4:6]),
            int(text[6:8]),
            int(text[8:10]),
            int(text[10:12]),
            tzinfo=timezone.utc,
        )
    if tag == 0x18:  # GeneralizedTime: YYYYMMDDHHMMSSZ
        return datetime(
            int(text[0:4]),
            int(text[4:6]),
            int(text[6:8]),
            int(text[8:10]),
            int(text[10:12]),
            int(text[12:14]),
            tzinfo=timezone.utc,
        )
    raise ValueError(f"unsupported ASN.1 time tag 0x{tag:02x}")


def parse_der_certificate_dates(der: bytes) -> tuple[datetime, datetime] | None:
    """Return ``(not_before, not_after)`` UTC datetimes from DER-encoded X.509 certificate bytes."""
    try:
        tag, cert_body, _ = _read_tlv(der, 0)
        if tag != 0x30:
            return None
        tag, tbs_body, _ = _read_tlv(cert_body, 0)
        if tag != 0x30:
            return None
        pos = 0
        # Optional [0] EXPLICIT version
        if pos < len(tbs_body) and tbs_body[pos] == 0xA0:
            _, _, pos = _read_tlv(tbs_body, pos)
        # Skip serialNumber, signature, issuer
        for _ in range(3):
            _, _, pos = _read_tlv(tbs_body, pos)
        # Read validity SEQUENCE
        v_tag, validity_body, _ = _read_tlv(tbs_body, pos)
        if v_tag != 0x30:
            return None
        nb_tag, nb_val, next_pos = _read_tlv(validity_body, 0)
        na_tag, na_val, _ = _read_tlv(validity_body, next_pos)
        return _parse_asn1_time(nb_tag, nb_val), _parse_asn1_time(na_tag, na_val)
    except (ValueError, UnicodeDecodeError, IndexError):
        return None


_OID_CN = bytes([0x55, 0x04, 0x03])  # 2.5.4.3 commonName


def _name_cn(name_der_body: bytes) -> str:
    """Common name from an X.509 Name (RDNSequence body); empty string when absent or malformed."""
    try:
        return _name_cn_strict(name_der_body)
    except (ValueError, IndexError):
        return ""


def _name_cn_strict(name_der_body: bytes) -> str:
    pos = 0
    cn = ""
    while pos < len(name_der_body):
        tag, rdn_set, pos = _read_tlv(name_der_body, pos)
        if tag != 0x31:
            continue
        spos = 0
        while spos < len(rdn_set):
            _, atv, spos = _read_tlv(rdn_set, spos)
            otag, oid, vpos = _read_tlv(atv, 0)
            if otag == 0x06 and oid == _OID_CN and vpos < len(atv):
                _, val, _ = _read_tlv(atv, vpos)
                cn = val.decode("utf-8", errors="replace")
    return cn


def parse_der_certificate_info(der: bytes) -> dict[str, object] | None:
    """Dates plus serial (hex), subject/issuer common names and raw names of one DER certificate.

    The raw ``subject_der`` / ``issuer_der`` bodies let a chain be ordered (the leaf is the
    certificate that issued nothing else). Returns None for anything that is not a certificate.
    """
    dates = parse_der_certificate_dates(der)
    if dates is None:
        return None
    try:
        _, cert_body, _ = _read_tlv(der, 0)
        _, tbs_body, _ = _read_tlv(cert_body, 0)
        pos = 0
        if pos < len(tbs_body) and tbs_body[pos] == 0xA0:
            _, _, pos = _read_tlv(tbs_body, pos)
        stag, serial, pos = _read_tlv(tbs_body, pos)
        _, _, pos = _read_tlv(tbs_body, pos)  # signature algorithm
        _, issuer, pos = _read_tlv(tbs_body, pos)
        _, _, pos = _read_tlv(tbs_body, pos)  # validity
        subject = _read_tlv(tbs_body, pos)[1] if pos < len(tbs_body) else b""
        serial_int = int.from_bytes(serial, "big", signed=False) if stag == 0x02 else 0
        return {
            "not_before": dates[0],
            "not_after": dates[1],
            "serial": format(serial_int, "X"),
            "subject_cn": _name_cn(subject),
            "issuer_cn": _name_cn(issuer),
            "subject_der": subject,
            "issuer_der": issuer,
        }
    except (ValueError, IndexError):
        return None


def leaf_index(certs: list[dict[str, object]]) -> int:
    """Index of the end-entity certificate in a chain given in any order.

    The leaf is the certificate whose subject is not the issuer of another certificate in the
    list. With one certificate, or when that cannot be decided, the first one is used.
    """
    if len(certs) <= 1:
        return 0
    issuers = {bytes(c.get("issuer_der") or b"") for i, c in enumerate(certs)
               if c.get("issuer_der") != c.get("subject_der")}
    candidates = [i for i, c in enumerate(certs) if bytes(c.get("subject_der") or b"") not in issuers]
    return candidates[0] if len(candidates) == 1 else 0


def parse_certificates(raw: str | bytes) -> list[dict[str, object]]:
    """Parse PEM text (single or chain) or base64 DER.

    Each item has ``not_before``, ``not_after``, ``sha256``, ``sha1`` (the identifier the URL
    checks use), ``serial``, ``subject_cn``, ``issuer_cn`` and ``is_leaf``.
    """
    ders: list[bytes] = []
    if isinstance(raw, bytes):
        if b"-----BEGIN CERTIFICATE-----" in raw:
            text = raw.decode("utf-8", errors="ignore")
            for m in _PEM_BLOCK_RE.finditer(text):
                ders.append(base64.b64decode("".join(m.group(1).split())))
        else:
            ders.append(raw)
    else:
        blocks = list(_PEM_BLOCK_RE.finditer(raw))
        if blocks:
            for m in blocks:
                try:
                    ders.append(base64.b64decode("".join(m.group(1).split())))
                except ValueError:
                    continue
        else:
            try:
                ders.append(base64.b64decode("".join(raw.split())))
            except ValueError:
                return []

    out: list[dict[str, object]] = []
    for der in ders:
        info = parse_der_certificate_info(der)
        if info is None:
            continue
        info["sha256"] = hashlib.sha256(der).hexdigest()
        info["sha1"] = hashlib.sha1(der).hexdigest()  # noqa: S324 - an identifier, not security
        out.append(info)
    leaf = leaf_index(out)
    for i, c in enumerate(out):
        c["is_leaf"] = i == leaf
    for c in out:
        c.pop("subject_der", None)
        c.pop("issuer_der", None)
    return out

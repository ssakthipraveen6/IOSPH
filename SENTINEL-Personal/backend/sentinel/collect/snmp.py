"""A small SNMP v2c client (GETBULK walk) for NAS capacity, with no extra dependency.

Only what the NAS poller needs: walk one subtree and decode INTEGER, OCTET STRING, OID,
Counter32, Gauge32, TimeTicks and Counter64 values (RFC 3416, BER as in X.690).
"""
from __future__ import annotations

import itertools
import os
import socket

_INT, _OCTETS, _NULL, _OID, _SEQ = 0x02, 0x04, 0x05, 0x06, 0x30
_GET_RESPONSE, _GET_BULK = 0xA2, 0xA5
_END_OF_MIB, _NO_SUCH_OBJECT, _NO_SUCH_INSTANCE = 0x82, 0x80, 0x81
_UNSIGNED = {0x41, 0x42, 0x43, 0x46}  # Counter32, Gauge32, TimeTicks, Counter64

_ids = itertools.count(int.from_bytes(os.urandom(2), "big"))


class SnmpError(Exception):
    """The agent did not answer, refused the community, or sent something unreadable."""


def _len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    body = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(body)]) + body


def _tlv(tag: int, body: bytes) -> bytes:
    return bytes([tag]) + _len(len(body)) + body


def _int(v: int) -> bytes:
    return _tlv(_INT, v.to_bytes(max(1, (v.bit_length() + 8) // 8), "big", signed=True))


def encode_oid(oid: str) -> bytes:
    parts = [int(p) for p in oid.strip(".").split(".")]
    if len(parts) < 2:
        raise ValueError(f"bad OID {oid}")
    out = bytearray([parts[0] * 40 + parts[1]])
    for p in parts[2:]:
        chunk = [p & 0x7F]
        p >>= 7
        while p:
            chunk.append(0x80 | (p & 0x7F))
            p >>= 7
        out.extend(reversed(chunk))
    return _tlv(_OID, bytes(out))


def _decode_oid(body: bytes) -> str:
    first = body[0]
    parts = [first // 40, first % 40] if first < 80 else [2, first - 80]
    val = 0
    for b in body[1:]:
        val = (val << 7) | (b & 0x7F)
        if not b & 0x80:
            parts.append(val)
            val = 0
    return ".".join(str(p) for p in parts)


def _read(buf: bytes, pos: int) -> tuple[int, bytes, int]:
    """One TLV at pos: (tag, body, next position)."""
    if pos + 2 > len(buf):
        raise SnmpError("truncated SNMP packet")
    tag = buf[pos]
    n = buf[pos + 1]
    pos += 2
    if n & 0x80:
        k = n & 0x7F
        n = int.from_bytes(buf[pos:pos + k], "big")
        pos += k
    if pos + n > len(buf):
        raise SnmpError("truncated SNMP packet")
    return tag, buf[pos:pos + n], pos + n


def _value(tag: int, body: bytes) -> object:
    if tag == _INT:
        return int.from_bytes(body, "big", signed=True)
    if tag in _UNSIGNED:
        return int.from_bytes(body, "big", signed=False)
    if tag == _OCTETS:
        return body.decode("utf-8", errors="replace")
    if tag == _OID:
        return _decode_oid(body)
    if tag == 0x40:  # IpAddress
        return ".".join(str(b) for b in body)
    return None


def bulk_request(community: str, oid: str, request_id: int, max_repetitions: int = 25) -> bytes:
    varbinds = _tlv(_SEQ, _tlv(_SEQ, encode_oid(oid) + _tlv(_NULL, b"")))
    pdu = _tlv(_GET_BULK, _int(request_id) + _int(0) + _int(max_repetitions) + varbinds)
    return _tlv(_SEQ, _int(1) + _tlv(_OCTETS, community.encode()) + pdu)


def parse_response(packet: bytes, request_id: int) -> list[tuple[str, int, object]]:
    """Varbinds of a GetResponse: (oid, value tag, value)."""
    tag, msg, _ = _read(packet, 0)
    if tag != _SEQ:
        raise SnmpError("not an SNMP message")
    _t, _version, pos = _read(msg, 0)
    _t, _community, pos = _read(msg, pos)
    tag, pdu, _ = _read(msg, pos)
    if tag != _GET_RESPONSE:
        raise SnmpError(f"unexpected SNMP PDU 0x{tag:02x}")
    _t, rid, pos = _read(pdu, 0)
    if int.from_bytes(rid, "big", signed=True) != request_id:
        raise SnmpError("SNMP answer to another request")
    _t, err, pos = _read(pdu, pos)
    _t, _idx, pos = _read(pdu, pos)
    status = int.from_bytes(err, "big")
    if status:
        raise SnmpError(f"SNMP error-status {status}")
    _t, vbl, _ = _read(pdu, pos)
    out: list[tuple[str, int, object]] = []
    p = 0
    while p < len(vbl):
        _t, vb, p = _read(vbl, p)
        _t, oid_body, q = _read(vb, 0)
        vtag, vbody, _ = _read(vb, q)
        out.append((_decode_oid(oid_body), vtag, _value(vtag, vbody)))
    return out


class SnmpV2c:
    """Walks one subtree of an SNMP v2c agent over UDP."""

    def __init__(self, host: str, community: str, port: int = 161, timeout_s: float = 3.0, retries: int = 1) -> None:
        self.host, self.community, self.port = host, community, port
        self.timeout_s, self.retries = timeout_s, retries

    def _exchange(self, payload: bytes, request_id: int) -> list[tuple[str, int, object]]:
        last: Exception | None = None
        infos = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_DGRAM)
        family, _type, _proto, _name, addr = infos[0]
        for _ in range(self.retries + 1):
            with socket.socket(family, socket.SOCK_DGRAM) as sock:
                sock.settimeout(self.timeout_s)
                try:
                    sock.sendto(payload, addr)
                    while True:
                        data, _src = sock.recvfrom(65535)
                        try:
                            return parse_response(data, request_id)
                        except SnmpError as exc:
                            if "another request" not in str(exc):
                                raise
                except socket.timeout as exc:
                    last = exc
        raise SnmpError(f"no SNMP answer from {self.host}:{self.port} (wrong community or UDP {self.port} blocked)") from last

    def walk(self, root: str, max_rows: int = 5000) -> dict[str, object]:
        """Every OID under root with its value."""
        root = root.strip(".")
        prefix = root + "."
        out: dict[str, object] = {}
        current = root
        while len(out) < max_rows:
            rid = next(_ids) & 0x7FFFFFFF
            varbinds = self._exchange(bulk_request(self.community, current, rid), rid)
            if not varbinds:
                break
            done = False
            for oid, tag, val in varbinds:
                if tag in (_END_OF_MIB, _NO_SUCH_OBJECT, _NO_SUCH_INSTANCE) or not oid.startswith(prefix) or oid in out:
                    done = True
                    break
                out[oid] = val
                current = oid
            if done:
                break
        return out

"""SNMP v2c NAS capacity: BER encoding, HOST-RESOURCES-MIB reading and a walk over UDP."""
import socket
import threading

import pytest

from sentinel.collect.pollers.nas import HR_STORAGE_ENTRY, SnmpNasClient, hr_storage_capacity
from sentinel.collect.snmp import (
    SnmpError,
    SnmpV2c,
    _GET_RESPONSE,
    _OCTETS,
    _SEQ,
    _int,
    _read,
    _tlv,
    encode_oid,
)
from sentinel.errors import NotConfigured

E = HR_STORAGE_ENTRY
# Two Windows drives and the memory row an agent also lists.
TABLE = {
    f"{E}.2.1": "1.3.6.1.2.1.25.2.1.2", f"{E}.3.1": "Physical Memory", f"{E}.4.1": 65536, f"{E}.5.1": 100, f"{E}.6.1": 50,
    f"{E}.2.2": "1.3.6.1.2.1.25.2.1.4", f"{E}.3.2": "D:\\ Label:Data  Serial Number 5a3b", f"{E}.4.2": 4096,
    f"{E}.5.2": 1000, f"{E}.6.2": 250,
    # A 24 TB volume: 3e9 blocks does not fit Integer32, so the agent sent it negative.
    f"{E}.2.3": "1.3.6.1.2.1.25.2.1.4", f"{E}.3.3": "E:\\ Label:Big", f"{E}.4.3": 8192,
    f"{E}.5.3": 3_000_000_000 - 2**32, f"{E}.6.3": 10,
}


def test_oid_encoding_matches_x690():
    assert encode_oid("1.3.6.1.2.1.1.1.0").hex() == "06082b06010201010100"
    assert encode_oid("1.3.6.1.4.1.311.1").hex() == "06082b06010401823701"


def test_capacity_counts_disks_only_and_reads_wrapped_sizes_unsigned():
    cap = hr_storage_capacity(TABLE)
    assert cap["capacity_bytes"] == 1000 * 4096 + 3_000_000_000 * 8192
    assert cap["used_bytes"] == 250 * 4096 + 10 * 8192
    assert hr_storage_capacity(TABLE, ["D:"]) == {"capacity_bytes": 4096000.0, "used_bytes": 1024000.0}
    assert hr_storage_capacity(TABLE, ["d:\\"])["capacity_bytes"] == 4096000.0
    with pytest.raises(NotConfigured):
        hr_storage_capacity(TABLE, ["F:"])


def _agent(community: str, rows: dict[str, object]):
    """A tiny SNMP v2c agent answering GETBULK from rows (sorted by OID)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    order = sorted(rows, key=lambda o: [int(x) for x in o.split(".")])

    def serve():
        while True:
            try:
                data, addr = sock.recvfrom(65535)
            except OSError:
                return
            _t, msg, _ = _read(data, 0)
            _t, _v, pos = _read(msg, 0)
            _t, comm, pos = _read(msg, pos)
            if comm.decode() != community:
                continue  # real agents stay silent on a wrong community
            _t, pdu, _ = _read(msg, pos)
            _t, rid, p = _read(pdu, 0)
            _t, _nr, p = _read(pdu, p)
            _t, maxrep, p = _read(pdu, p)
            _t, vbl, _ = _read(pdu, p)
            _t, vb, _ = _read(vbl, 0)
            _t, oid_body, _ = _read(vb, 0)
            from sentinel.collect.snmp import _decode_oid
            start = _decode_oid(oid_body)
            after = [o for o in order if [int(x) for x in o.split(".")] > [int(x) for x in start.split(".")]]
            out = b""
            for o in after[: int.from_bytes(maxrep, "big")]:
                v = rows[o]
                val = _int(v) if isinstance(v, int) else (encode_oid(v) if str(v).startswith("1.3.") else _tlv(_OCTETS, str(v).encode()))
                out += _tlv(_SEQ, encode_oid(o) + val)
            if not after:
                out = _tlv(_SEQ, encode_oid(start) + bytes([0x82, 0]))
            body = _tlv(_GET_RESPONSE, _tlv(0x02, rid) + _int(0) + _int(0) + _tlv(_SEQ, out))
            sock.sendto(_tlv(_SEQ, _int(1) + _tlv(_OCTETS, comm) + body), addr)

    threading.Thread(target=serve, daemon=True).start()
    return sock


def test_walk_over_udp_and_wrong_community():
    rows = dict(TABLE)
    rows["1.3.6.1.2.1.25.3.2.1.1.1"] = 1  # the next table: the walk must stop before it
    sock = _agent("ro-community", rows)
    port = sock.getsockname()[1]
    try:
        client = SnmpNasClient(community="ro-community", host="127.0.0.1", port=port, volumes=["D:"])
        # The component's host is the export path; the filer is asked instead.
        assert client.fetch("/vol/bitbucket_shared") == {"capacity_bytes": 4096000.0, "used_bytes": 1024000.0}
        assert len(SnmpV2c("127.0.0.1", "ro-community", port=port).walk(E)) == len(TABLE)
        with pytest.raises(SnmpError, match="wrong community"):
            SnmpV2c("127.0.0.1", "nope", port=port, timeout_s=0.3, retries=0).walk(E)
    finally:
        sock.close()

"""make_client must send the client certificate when a CA bundle PATH is also given.

httpx 0.28+ silently dropped the client certificate in that case, so CyberArk CCP (mutual
TLS) refused every secret on an install that sets SENTINEL_CCP_CA_BUNDLE. Real handshake
against a local server that requires a client certificate; keys are made fresh per run.
"""
import shutil
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from sentinel.net import make_client

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl CLI needed to make test certificates")


def _run(*args, cwd):
    subprocess.run(["openssl", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    d = tmp_path_factory.mktemp("mtls")
    _run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "2",
         "-subj", "/CN=Test CA", "-addext", "basicConstraints=critical,CA:TRUE",
         "-addext", "keyUsage=critical,keyCertSign,cRLSign", cwd=d)
    (d / "san.cnf").write_text("subjectAltName=IP:127.0.0.1\n")
    for name, ext in (("server", ["-extfile", "san.cnf"]), ("client", [])):
        _run("req", "-newkey", "rsa:2048", "-nodes", "-keyout", f"{name}.key", "-out", f"{name}.csr",
             "-subj", f"/CN={name}", cwd=d)
        _run("x509", "-req", "-in", f"{name}.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
             "-out", f"{name}.pem", "-days", "2", *ext, cwd=d)
    return d


@pytest.fixture()
def mtls_server(pki):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            peer = self.connection.getpeercert()
            body = (peer and dict(x[0] for x in peer["subject"]).get("commonName", "")) or ""
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body.encode())

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(pki / "server.pem"), str(pki / "server.key"))
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(str(pki / "ca.pem"))
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"https://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


def test_client_cert_is_sent_with_a_ca_bundle_path(pki, mtls_server):
    with make_client(cert=(str(pki / "client.pem"), str(pki / "client.key")), verify=str(pki / "ca.pem")) as c:
        r = c.get(mtls_server)
    assert r.status_code == 200
    assert r.text == "client"


def test_server_really_requires_the_client_cert(pki, mtls_server):
    with make_client(verify=str(pki / "ca.pem")) as c, pytest.raises(httpx.HTTPError):
        c.get(mtls_server)


def test_ca_bundle_path_still_verifies_the_server(mtls_server, pki, tmp_path):
    other = tmp_path / "other-ca.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(tmp_path / "o.key"),
                    "-out", str(other), "-days", "1", "-subj", "/CN=Other CA"], check=True, capture_output=True)
    with make_client(cert=(str(pki / "client.pem"), str(pki / "client.key")), verify=str(other)) as c, \
            pytest.raises(httpx.ConnectError):
        c.get(mtls_server)

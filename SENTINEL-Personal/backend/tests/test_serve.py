from pathlib import Path
import pytest

from sentinel.config import Settings
from sentinel.serve import build_uvicorn_kwargs


def test_serve_requires_tls_in_prod(tmp_path):
    settings = Settings(environment="prod")
    with pytest.raises(SystemExit):
        build_uvicorn_kwargs(settings, host="0.0.0.0", port=8443)


def test_serve_builds_ssl_and_proxy_kwargs(tmp_path):
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    cert.write_text("CERT", encoding="utf-8")
    key.write_text("KEY", encoding="utf-8")
    settings = Settings(
        environment="prod",
        tls_certfile=str(cert),
        tls_keyfile=str(key),
        forwarded_allow_ips=["10.0.0.10"],
    )
    kw = build_uvicorn_kwargs(settings, host="0.0.0.0", port=8443)
    assert kw["ssl_certfile"] == str(cert)
    assert kw["ssl_keyfile"] == str(key)
    assert kw["proxy_headers"] is True
    assert kw["forwarded_allow_ips"] == "10.0.0.10"

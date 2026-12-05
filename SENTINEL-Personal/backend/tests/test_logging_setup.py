import json
import logging

from fastapi.testclient import TestClient

from sentinel.logging_setup import configure_logging, request_id_var
from sentinel.main import create_app


def test_json_logging_and_rotating_file(tmp_path):
    configure_logging("api", log_dir=tmp_path)
    token = request_id_var.set("req-abc123")
    try:
        logging.getLogger("sentinel.test").info("hello world")
    finally:
        request_id_var.reset(token)

    log_file = tmp_path / "sentinel-api.log"
    assert log_file.exists()
    lines = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    match = [e for e in lines if e.get("msg") == "hello world"]
    assert len(match) == 1
    assert match[0]["service"] == "api"
    assert match[0]["request_id"] == "req-abc123"


def test_request_id_header_and_api_metrics_buffer(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTINEL_DATABASE_URL", f"sqlite:///{tmp_path}/logtest.db")
    app = create_app()
    client = TestClient(app)

    resp = client.get("/livez", headers={"X-Request-ID": "trace-xyz"})
    assert resp.status_code == 200
    assert resp.headers["x-request-id"] == "trace-xyz"

    samples = app.state.api_metrics.drain_samples()
    names = {s.name for s in samples}
    assert "sentinel_api_requests_total" in names
    assert "sentinel_api_request_duration_ms" in names

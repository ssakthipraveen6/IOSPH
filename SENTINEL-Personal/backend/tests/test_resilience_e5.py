"""E5.3 resilience tests for safe_poll failure handling (no external infra required)."""
from __future__ import annotations

import ssl

import httpx
import pytest

from sentinel.inventory.models import AppFile, Component
from sentinel.packs.base import safe_poll


def _make_app(app_id: str = "jenkins") -> AppFile:
    return AppFile(
        app=app_id,
        name=app_id.title(),
        owner_group="dev",
        snow_ci=f"CI-{app_id}",
        components=[
            Component(
                id="url",
                kind="url",
                name="URL",
                owner_group="dev",
                hosts=[f"https://{app_id}.local"],
            )
        ],
    )


def _assert_unhealthy_pack_down(samples, *, expected_state: str | None = None, reason_substr: str | None = None) -> None:
    assert len(samples) == 1
    s = samples[0]
    assert s.name == "pack_up"
    assert s.value == 0.0
    state = s.labels.get("state")
    assert state and state != "healthy"
    if expected_state is not None:
        assert state == expected_state
    assert s.labels.get("sentinel_app") == "jenkins"
    if reason_substr is not None:
        assert reason_substr in (s.reason or "")


def test_safe_poll_429_rate_limited() -> None:
    app = _make_app()
    req = httpx.Request("GET", "https://jenkins.local/api/json")
    resp = httpx.Response(429, request=req)

    def _boom():
        raise httpx.HTTPStatusError("Too Many Requests", request=req, response=resp)

    samples = safe_poll(app, "https://jenkins.local", _boom)
    _assert_unhealthy_pack_down(samples, expected_state="error", reason_substr="429")


def test_safe_poll_timeout() -> None:
    app = _make_app()
    req = httpx.Request("GET", "https://jenkins.local/api/json")

    def _boom():
        raise httpx.ReadTimeout("timed out after 5s", request=req)

    samples = safe_poll(app, "https://jenkins.local", _boom)
    _assert_unhealthy_pack_down(samples, expected_state="unreachable", reason_substr="timed out")


def test_safe_poll_connection_or_dns_failure() -> None:
    app = _make_app()
    req = httpx.Request("GET", "https://jenkins.local/api/json")

    def _boom():
        raise httpx.ConnectError("[Errno -2] Name or service not known", request=req)

    samples = safe_poll(app, "https://jenkins.local", _boom)
    _assert_unhealthy_pack_down(samples, expected_state="unreachable", reason_substr="Name or service not known")


@pytest.mark.parametrize(
    "exc_factory,expected_state",
    [
        (
            lambda: httpx.ConnectError(
                "SSL: CERTIFICATE_VERIFY_FAILED",
                request=httpx.Request("GET", "https://jenkins.local/api/json"),
            ),
            "unreachable",
        ),
        (
            lambda: ssl.SSLCertVerificationError(1, "certificate verify failed: self-signed certificate"),
            "error",
        ),
    ],
)
def test_safe_poll_bad_certificate(exc_factory, expected_state: str) -> None:
    app = _make_app()

    def _boom():
        raise exc_factory()

    samples = safe_poll(app, "https://jenkins.local", _boom)
    _assert_unhealthy_pack_down(samples, expected_state=expected_state)

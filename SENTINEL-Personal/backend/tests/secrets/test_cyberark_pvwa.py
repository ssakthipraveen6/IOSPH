from datetime import datetime, timezone

import httpx

from sentinel.api.licences import _CERT_SOURCES
from sentinel.inventory.models import AppFile, Credential
from sentinel.secrets.cyberark_pvwa import CyberArkPvwaClient, parse_credential_expiry


def test_pvwa_client_logon_search_logoff_and_never_retrieves():
    calls: list[tuple[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        if req.url.path == "/PasswordVault/API/Auth/CyberArk/Logon":
            return httpx.Response(200, json="pvwa-tok-123")
        if req.url.path == "/PasswordVault/API/Accounts":
            return httpx.Response(
                200,
                json={
                    "value": [
                        {
                            "name": "jenkins-oc-tls",
                            "safeName": "JENKINS-SAFE",
                            "platformAccountProperties": {"ExpirationDate": "2027-03-15"},
                            "secretManagement": {"automaticManagementEnabled": True, "status": "Success"},
                            "lastModifiedTime": 1700000000,
                        }
                    ]
                },
            )
        if req.url.path == "/PasswordVault/API/Auth/Logoff":
            return httpx.Response(200)
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        with CyberArkPvwaClient("https://pvwa.corp.local", "pvwa_ro", "pw", http=http) as pvwa:
            meta = pvwa.get_account_metadata("JENKINS-SAFE", "jenkins-oc-tls")

    assert meta is not None
    assert meta["platformAccountProperties"]["ExpirationDate"] == "2027-03-15"
    assert ("POST", "/PasswordVault/API/Auth/CyberArk/Logon") in calls
    assert ("GET", "/PasswordVault/API/Accounts") in calls
    assert ("POST", "/PasswordVault/API/Auth/Logoff") in calls
    assert not any("Retrieve" in p or "Password/Retrieve" in p for _, p in calls)

    now = datetime(2027, 3, 5, tzinfo=timezone.utc)
    days, rotation_ok = parse_credential_expiry(meta, "ExpirationDate", now=now)
    assert days == 10
    assert rotation_ok is True

    # Missing property returns None
    missing_days, _ = parse_credential_expiry(meta, "DoesNotExist", now=now)
    assert missing_days is None


def test_credential_model_and_cert_sources():
    app = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="devops",
        snow_ci="CI-JNK",
        credentials=[
            Credential(
                id="jenkins-oc-tls",
                kind="certificate",
                safe="JENKINS-SAFE",
                object="jenkins-oc-tls",
                used_by=["oc-01-url"],
                expires_from="cyberark",
                expiry_property="ExpirationDate",
                owner_group="devops",
            )
        ],
    )
    assert app.credentials[0].id == "jenkins-oc-tls"
    assert ("sentinel_credential_days_left", "cyberark") in _CERT_SOURCES

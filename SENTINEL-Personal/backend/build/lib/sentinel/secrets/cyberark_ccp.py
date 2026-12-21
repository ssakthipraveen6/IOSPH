import httpx

from sentinel.secrets import SecretBackendUnavailable, SecretMissing, SecretRef


class CyberArkCcpProvider:
    """CyberArk Central Credential Provider over mutual TLS."""

    def __init__(
        self,
        base_url: str,
        client_cert: str | None = None,
        client_key: str | None = None,
        ca_bundle: str | bool = True,
        http: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        if http is not None:
            self._http = http
        else:
            cert = (client_cert, client_key) if client_cert and client_key else None
            from sentinel.net import make_client

            self._http = make_client(cert=cert, verify=ca_bundle, timeout=10.0)

    def fetch(self, ref: SecretRef) -> str:
        try:
            resp = self._http.get(
                f"{self.base_url}/AIMWebService/api/Accounts",
                params={"AppID": ref.app_id, "Safe": ref.safe, "Object": ref.object},
            )
        except httpx.HTTPError as exc:
            raise SecretBackendUnavailable(str(exc)) from exc

        if resp.status_code == 404:
            raise SecretMissing(ref.object)
        if resp.status_code >= 500:
            raise SecretBackendUnavailable(f"CyberArk CCP returned {resp.status_code}")
        resp.raise_for_status()
        data = resp.json()
        if "Content" not in data:
            raise SecretMissing(ref.object)
        return str(data["Content"])

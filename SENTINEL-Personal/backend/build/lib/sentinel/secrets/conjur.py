from urllib.parse import quote
import httpx

from sentinel.secrets import SecretBackendUnavailable, SecretMissing, SecretRef


class ConjurProvider:
    """CyberArk Conjur REST secret provider."""

    def __init__(
        self,
        url: str,
        account: str,
        host_id: str,
        api_key: str,
        http: httpx.Client | None = None,
    ) -> None:
        self.url = url.rstrip("/")
        self.account = account
        self.host_id = host_id
        self.api_key = api_key
        from sentinel.net import make_client

        self._http = http or make_client(timeout=10.0)

    def _authenticate(self) -> str:
        encoded_host = quote(self.host_id, safe="")
        try:
            resp = self._http.post(
                f"{self.url}/authn/{self.account}/{encoded_host}/authenticate",
                content=self.api_key,
            )
        except httpx.HTTPError as exc:
            raise SecretBackendUnavailable(str(exc)) from exc
        if resp.status_code >= 500:
            raise SecretBackendUnavailable(f"Conjur auth returned {resp.status_code}")
        resp.raise_for_status()
        return resp.text.strip()

    def fetch(self, ref: SecretRef) -> str:
        token = self._authenticate()
        encoded_var = quote(ref.object, safe="")
        try:
            resp = self._http.get(
                f"{self.url}/secrets/{self.account}/variable/{encoded_var}",
                headers={"Authorization": f'Token token="{token}"'},
            )
        except httpx.HTTPError as exc:
            raise SecretBackendUnavailable(str(exc)) from exc
        if resp.status_code == 404:
            raise SecretMissing(ref.object)
        if resp.status_code >= 500:
            raise SecretBackendUnavailable(f"Conjur returned {resp.status_code}")
        resp.raise_for_status()
        return resp.text

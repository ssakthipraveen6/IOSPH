import os

from sentinel.secrets import SecretMissing, SecretRef


class EnvProvider:
    """Staging-only environment variable secret provider."""

    def __init__(self, environment: str) -> None:
        self.environment = environment

    def fetch(self, ref: SecretRef) -> str:
        if self.environment != "staging":
            raise PermissionError("EnvProvider is only allowed in staging")
        key = "SENTINEL_SECRET_" + ref.object.upper().replace("-", "_").replace("/", "_")
        val = os.environ.get(key)
        if val is None:
            raise SecretMissing(f"Missing env secret {key}")
        return val

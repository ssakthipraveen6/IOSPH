import os
from pathlib import Path

from sentinel.secrets import SecretMissing, SecretRef

_DEFAULT_LOCAL_SECRETS = Path(__file__).resolve().parents[3] / "config" / "secrets.local.env"


def _load_local_secrets_file() -> dict[str, str]:
    override = os.environ.get("SENTINEL_LOCAL_SECRETS_FILE")
    path = Path(override) if override else _DEFAULT_LOCAL_SECRETS
    if not path.exists() or not path.is_file():
        return {}
    out: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


class EnvProvider:
    """Staging-only environment & local-file secret provider (blocked in prod)."""

    def __init__(self, environment: str) -> None:
        self.environment = environment

    def fetch(self, ref: SecretRef) -> str:
        if self.environment != "staging":
            raise PermissionError("EnvProvider is only allowed in staging")
        key = "SENTINEL_SECRET_" + ref.object.upper().replace("-", "_").replace("/", "_")
        val = os.environ.get(key)
        if val is None or val == "":
            val = _load_local_secrets_file().get(key)
        from sentinel.setup_check import is_placeholder

        if val is None or val == "" or val.startswith("FILL-") or is_placeholder(val):
            raise SecretMissing(f"Missing env secret {key}")
        return val

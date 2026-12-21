from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import time
from typing import TYPE_CHECKING, Protocol
import yaml

if TYPE_CHECKING:
    from sentinel.config import Settings


class SecretMissing(KeyError):
    """Raised when a secret name or object does not exist."""


class SecretBackendUnavailable(RuntimeError):
    """Raised when the secret backend cannot be reached."""


@dataclass(frozen=True)
class SecretRef:
    """Reference to a secret in CyberArk CCP / Conjur."""

    app_id: str
    safe: str
    object: str


class SecretProvider(Protocol):
    """Protocol for secret backends."""

    def fetch(self, ref: SecretRef) -> str: ...


class SecretCache:
    """In-memory 10-minute cache with hourly audit callback."""

    def __init__(
        self,
        provider: SecretProvider,
        refs: dict[str, SecretRef],
        ttl_s: float = 600.0,
        clock: Callable[[], float] | None = None,
        on_audit: Callable[[str], None] | None = None,
        default_app_id: str = "",
        default_safe: str = "",
    ) -> None:
        self.provider = provider
        self.refs = refs
        # A name with no secrets.yaml entry is looked up as object=<name> in this safe,
        # so adding an app secret only needs the CyberArk object, not a YAML edit too.
        self.default_app_id = default_app_id
        self.default_safe = default_safe
        self.ttl_s = ttl_s
        self._clock = clock or time.monotonic
        self._on_audit = on_audit
        self._cache: dict[str, tuple[str, float]] = {}
        self._last_audit: dict[str, float] = {}

    def get(self, name: str) -> str:
        now = self._clock()
        if name in self._cache:
            val, exp = self._cache[name]
            if now < exp:
                return val

        ref = self.refs.get(name) or SecretRef(app_id=self.default_app_id, safe=self.default_safe, object=name)
        val = self.provider.fetch(ref)
        self._cache[name] = (val, now + self.ttl_s)

        if self._on_audit and (name not in self._last_audit or (now - self._last_audit[name]) >= 3600.0):
            self._last_audit[name] = now
            self._on_audit(name)

        return val


def load_secret_refs(path: Path) -> dict[str, SecretRef]:
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {
        name: SecretRef(
            app_id=str(item.get("app_id", "")),
            safe=str(item.get("safe", "")),
            object=str(item.get("object", name)),
        )
        for name, item in raw.items()
    }


def build_secret_provider(settings: "Settings") -> SecretProvider:
    """Build the configured SecretProvider from Settings."""
    if settings.secret_provider == "ccp":
        from sentinel.secrets.cyberark_ccp import CyberArkCcpProvider

        return CyberArkCcpProvider(
            base_url=settings.ccp_url,
            client_cert=settings.ccp_client_cert or None,
            client_key=settings.ccp_client_key or None,
            ca_bundle=settings.ccp_ca_bundle or True,
        )
    if settings.secret_provider == "conjur":
        from sentinel.secrets.conjur import ConjurProvider

        return ConjurProvider(
            url=settings.conjur_url,
            account=settings.conjur_account,
            host_id=settings.conjur_authn_login,
            api_key=settings.conjur_api_key,
        )
    from sentinel.secrets.env import EnvProvider

    return EnvProvider(settings.environment)


_DEFAULT_CACHE: SecretCache | None = None


def configure_secrets(
    settings: "Settings",
    on_audit: Callable[[str], None] | None = None,
    provider: SecretProvider | None = None,
) -> SecretCache:
    """Initialize the process-wide secret cache."""
    global _DEFAULT_CACHE
    prov = provider or build_secret_provider(settings)
    refs = load_secret_refs(settings.secrets_file)
    _DEFAULT_CACHE = SecretCache(
        prov, refs, on_audit=on_audit,
        default_app_id=getattr(settings, "ccp_default_app_id", ""),
        default_safe=getattr(settings, "ccp_default_safe", ""),
    )
    return _DEFAULT_CACHE


def reset_secrets() -> None:
    """Clear the configured secret cache (for tests)."""
    global _DEFAULT_CACHE
    _DEFAULT_CACHE = None


def get_secret(name: str) -> str:
    """Fetch a secret by logical name using the configured provider."""
    if _DEFAULT_CACHE is None:
        raise RuntimeError("secrets not configured")
    return _DEFAULT_CACHE.get(name)


def fetch_object(safe: str, obj: str) -> str:
    """Fetch one object from a given safe with the SENTINEL AppID, bypassing the cache.

    Used for certificate objects kept in each app's own safe (``expires_from: cyberark_file``):
    the value is returned to the caller only, never cached, logged or audited by name.
    """
    if _DEFAULT_CACHE is None:
        raise RuntimeError("secrets not configured")
    safe = safe or _DEFAULT_CACHE.default_safe
    return _DEFAULT_CACHE.provider.fetch(SecretRef(app_id=_DEFAULT_CACHE.default_app_id, safe=safe, object=obj))

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from sentinel.inventory.models import EnvName, Region, SlugId

SharedKind = Literal["avi_controller", "nas_filer", "db_cluster", "k8s_cluster", "sso", "ldap"]


class SharedItem(BaseModel):
    """Infrastructure item shared across multiple applications."""

    id: SlugId
    kind: SharedKind
    name: str
    owner_group: str
    snow_ci: str
    region: Region | None = None
    # "all" = used by prod and staging alike (for example the corporate LDAP).
    env: EnvName | Literal["all"] | None = None
    secret: str | None = None
    # Directory and SSO health checks (kind ldap / sso). Each item is checked on its
    # own host; nothing falls back to the sign-in LDAP URL.
    host: str | None = None
    port: int | None = None
    use_ssl: bool = True
    bind_dn: str | None = None
    base_dn: str | None = None
    metadata_url: str | None = None
    oidc_token_url: str | None = None
    oidc_client_id: str | None = None
    enabled: bool = True
    paused_until: datetime | None = None
    reason: str | None = None


class SharedFile(BaseModel):
    """Top-level shared.yaml schema."""

    items: list[SharedItem] = Field(default_factory=list)

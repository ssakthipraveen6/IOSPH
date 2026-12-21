import re
from fastapi import APIRouter, Depends, HTTPException, Request

from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.inventory.loader import InventoryStore

router = APIRouter(prefix="/api/inventory", tags=["inventory-view"])

_MASK_RE = re.compile(r"^(\s*(?:password|token)\s*:\s*)(.+)$", re.MULTILINE)


# Ansible-style host variables such as ansible_password=... or vault_token=...
_INI_MASK_RE = re.compile(r"(\b\w*(?:password|passwd|token|secret)\w*\s*=\s*)(\S+)", re.IGNORECASE)


def _mask_yaml(text: str) -> str:
    return _MASK_RE.sub(r"\1••••", text)


def _mask_ini(text: str) -> str:
    return _INI_MASK_RE.sub(r"\1••••", text)


@router.get("/files")
def list_inventory_files(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    errors_by_file = {e.file: e.message for e in request.app.state.inventory_errors}
    apps_dir = store.directory / "apps"
    hosts_dir = store.directory / "hosts"
    files = []
    if apps_dir.exists():
        for p in sorted(apps_dir.glob("*.yaml")):
            hp = hosts_dir / f"{p.stem}.ini"
            files.append(
                {
                    "app": p.stem,
                    "file": p.name,
                    "error": errors_by_file.get(str(p)),
                    "hosts_file": hp.name if hp.exists() else None,
                    "hosts_error": errors_by_file.get(str(hp)) if hp.exists() else None,
                }
            )
    return {"files": files}


@router.get("/files/{app_id}")
def get_inventory_file(
    app_id: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    path = store.directory / "apps" / f"{app_id}.yaml"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Inventory file not found")

    checks_dir = store.directory / "checks"
    checks = [p.name for p in sorted(checks_dir.glob("*.py"))] if checks_dir.exists() else []
    app_file = store.current.apps.get(app_id)
    fix_actions = (
        [{"id": f.id, "title": f.title, "type": f.type or "template", "risk": f.risk} for f in app_file.fix_actions]
        if app_file
        else []
    )
    hosts_path = store.directory / "hosts" / f"{app_id}.ini"
    return {
        "app": app_id,
        "content": _mask_yaml(path.read_text(encoding="utf-8")),
        "hosts_file": hosts_path.name if hosts_path.exists() else None,
        "hosts_content": _mask_ini(hosts_path.read_text(encoding="utf-8")) if hosts_path.exists() else None,
        "checks": checks,
        "fix_actions": fix_actions,
    }

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.demo.data import DEMO_DATA

router = APIRouter(prefix="/api/demo", tags=["demo"])


@router.get("/{view:path}")
def demo_get(
    view: str,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    if view not in DEMO_DATA:
        raise HTTPException(status_code=404, detail="Unknown demo view")
    extra = {"next_cursor": None} if view == "problems" else {}
    return {"demo": True, **DEMO_DATA[view], **extra}


@router.api_route("/{view:path}", methods=["POST", "PUT", "PATCH", "DELETE"])
def demo_write_forbidden(
    view: str,
    _user: SessionUser = Depends(require_role(Role.viewer)),
):
    return JSONResponse(status_code=403, content={"error": "Demo mode is read-only"})

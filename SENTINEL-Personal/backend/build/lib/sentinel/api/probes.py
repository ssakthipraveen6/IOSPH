from fastapi import APIRouter, Request, Response
from sqlalchemy import text

from sentinel.stores.metrics import StoreUnavailable

router = APIRouter(tags=["probes"])


@router.get("/livez")
def livez() -> dict:
    return {"status": "ok"}


@router.get("/readyz")
def readyz(request: Request, response: Response) -> dict:
    db_ok = False
    try:
        with request.app.state.session_factory() as s:
            s.execute(text("SELECT 1"))
            db_ok = True
    except Exception:
        db_ok = False

    vm_ok = False
    try:
        request.app.state.metrics.instant("up")
        vm_ok = True
    except StoreUnavailable:
        vm_ok = False

    ok = db_ok
    if not ok:
        response.status_code = 503
    return {"status": "ok" if ok else "not_ready", "db": db_ok, "metrics": vm_ok}

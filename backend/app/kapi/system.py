"""GET /system/status in main's shape (component names main's UI looks up)."""
import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request

from app.core.deps import get_ledger
from app.kapi.common import DB, ok
from app.ledger.port import LedgerPort

router = APIRouter(tags=["main API: system"])


@router.get("/system/status")
def status(request: Request, db: DB, ledger: LedgerPort = Depends(get_ledger)):
    try:
        db.execute(sa.text("SELECT 1"))
        database = "CONNECTED"
    except Exception:  # noqa: BLE001 - reported, never raised to the UI
        database = "UNAVAILABLE"
    health = ledger.health()
    gateway = health.get("status", "UNKNOWN")
    components = [
        {"name": "FastAPI", "status": "CONNECTED"},
        {"name": "Application database", "status": database},
        {"name": "Go gateway", "status": gateway, "detail": health.get("detail", "")},
        {"name": "DRUNIX network connectivity", "status": gateway},
        {"name": "DRUNIX transaction capability", "status": gateway},
        {"name": "Payment simulator", "status": "CONNECTED", "detail": "Simulated payments."},
        {"name": "Lender simulator", "status": "CONNECTED", "detail": "Simulated lending."},
    ]
    return ok(request, {"components": components, "last_ledger_operation": None})

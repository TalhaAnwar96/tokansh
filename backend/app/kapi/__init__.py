"""main's API contract (Kamlesh's frontend), served at /api/v1 on this backend.

Every response matches what main's frontend parsers accept (frontend/src/api/*.ts); the
logic runs on this backend's models and ledger executor. See docs/KAMLESH_UI_COMPAT.md.
"""
from fastapi import APIRouter

from app.kapi import auth, financing, marketplace, portfolio, properties, system, transfers

router = APIRouter(prefix="/api/v1")
for _module in (auth, system, properties, transfers, marketplace, portfolio, financing):
    router.include_router(_module.router)

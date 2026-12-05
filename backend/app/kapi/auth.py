"""POST /auth/login, GET /auth/me, POST /auth/logout in main's shape.

Shares this backend's session store, so the token also works on /api/core/v1.
Sign-in accepts the same accounts as before; admin and the non-login transfer
recipient cannot sign in here (main has no such identities).
"""
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core.auth import bearer_token, demo_auth_allowed, user_for_login
from app.core.errors import ApiError
from app.db.enums import UserRole
from app.kapi.common import DB, User, identity, ok

router = APIRouter(prefix="/auth", tags=["main API: authentication"])
NO_SIGN_IN = {"recipient"}


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: Annotated[str, Field(min_length=1, max_length=80)]
    password: Annotated[str, Field(min_length=1, max_length=256)]


@router.post("/login")
def login(command: LoginRequest, request: Request, db: DB):
    if not demo_auth_allowed(request):
        raise ApiError(503, "AUTH_NOT_CONFIGURED", "Sign-in is disabled in this environment.")
    user = user_for_login(db, command.username)
    if user is None or user.role == UserRole.ADMIN or (user.ledger_identity_ref or "") in NO_SIGN_IN:
        raise ApiError(401, "INVALID_CREDENTIALS", "The identity or password is invalid.")
    token = request.app.state.sessions.create(user.id)
    return ok(request, {"access_token": token, "token_type": "bearer", **identity(user)})


@router.get("/me")
def me(request: Request, user: User):
    return ok(request, identity(user))


@router.post("/logout")
def logout(request: Request):
    request.app.state.sessions.revoke(bearer_token(request))
    return ok(request, {"logged_out": True})

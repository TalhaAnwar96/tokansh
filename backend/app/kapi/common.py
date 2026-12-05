"""Shared helpers for main's API contract."""
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.core.deps import current_user, get_db
from app.core.errors import ApiError
from app.db import models as m
from app.db.enums import UserRole

Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")]
DB = Annotated[Session, Depends(get_db)]
User = Annotated[m.User, Depends(current_user)]


def ok(request: Request, data) -> dict:
    return {"data": data, "meta": {"correlation_id": getattr(request.state, "correlation_id", None)}}


def public_role(user: m.User) -> str:
    """main has two sign-in roles: lenders, and investors (issuers are investors there)."""
    return "LENDER" if user.role == UserRole.LENDER else "INVESTOR"


def identity(user: m.User) -> dict:
    lender = user.role == UserRole.LENDER
    return {"username": user.ledger_identity_ref if lender else user.full_name, "display_name": user.full_name,
            "role": public_role(user), "user_id": user.id,
            "organization_id": user.ledger_identity_ref if lender else None}


def investor(user: m.User) -> m.User:
    if public_role(user) != "INVESTOR":
        raise ApiError(403, "INSUFFICIENT_PERMISSIONS", "Only an authenticated investor may perform this action.")
    return user


def lender(user: m.User) -> m.User:
    if user.role != UserRole.LENDER:
        raise ApiError(403, "INSUFFICIENT_PERMISSIONS", "Only an authenticated lender may perform this action.")
    return user

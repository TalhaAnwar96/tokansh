"""main's /ansh/transfers and /ansh/balances contract on this backend's executor.

kind ACQUISITION: an investor takes units from the property's issuer inventory.
kind TRANSFER: the signed-in holder sends units to another holder.
A failed simulated payment never reaches the ledger (state PAYMENT_FAILED).
"""
import json
from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.core.deps import correlation_id, get_ledger, get_settings
from app.core.errors import ApiError
from app.core.idempotency import run_idempotent
from app.db import models as m
from app.db.enums import IssuanceStatus, UserRole
from app.kapi import ledger_view, reservations
from app.kapi.common import DB, User, ok
from app.ledger.port import LedgerPort, LedgerUnavailable
from app.modules.ledger_reads import ledger_position
from app.modules.marketplace import submit_transfer

router = APIRouter(prefix="/ansh", tags=["main API: transfers"])
UUID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"


class TransferRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    asset_id: Annotated[str, Field(pattern=UUID)]  # registered property UUID
    from_user_id: Annotated[str, Field(pattern=UUID)]
    to_user_id: Annotated[str, Field(pattern=UUID)]
    quantity: Annotated[int, Field(ge=1, le=9_007_199_254_740_991)]
    kind: Literal["ACQUISITION", "TRANSFER"] = "TRANSFER"
    payment_outcome: Literal["SUCCESS", "FAILED"] = "SUCCESS"


def result(db, rec: m.MainOperation) -> dict:
    op = db.get(m.LedgerOperation, rec.ledger_operation_id) if rec.ledger_operation_id else None
    data = json.loads(rec.data_json or "{}")
    st = ledger_view.state(op) if op is not None else rec.state
    return {"operation_id": rec.id, "state": st, "transaction_id": ledger_view.transaction_id(op),
            "request": json.loads(rec.request_json), "payment": {"simulated": True, "status": data.get("payment", "NOT_EXECUTED")},
            "commit": ledger_view.commit(op), "error_code": (op.error_code if op is not None else None) or rec.error_code,
            "status_source": "PERSISTED_WORKFLOW", "ownership_confirmed": st == "COMMITTED_VALID"}


def _record(db, rec_id: str, user: m.User) -> m.MainOperation:
    rec = db.get(m.MainOperation, rec_id)
    if rec is None or rec.kind != "ANSH_TRANSFER" or rec.actor_id != user.id:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Transfer was not found.")
    return rec


def start(db, ledger, settings, user: m.User, command: TransferRequest, corr, *, cost_minor: int | None = None,
          exclude_listing_id: str | None = None, seller_listing: m.MarketplaceListing | None = None) -> m.MainOperation:
    """Checks, then a TransferANSH through the executor. Shared with main's marketplace purchases."""
    if user.role not in (UserRole.INVESTOR, UserRole.ISSUER):
        raise ApiError(403, "INSUFFICIENT_PERMISSIONS", "Select an issuer or investor identity.")
    if command.from_user_id == command.to_user_id:
        raise ApiError(422, "INVALID_REQUEST", "Sender and recipient must differ.")
    if ((command.kind == "ACQUISITION" and command.to_user_id != user.id)
            or (command.kind == "TRANSFER" and command.from_user_id != user.id)):
        raise ApiError(403, "INSUFFICIENT_PERMISSIONS", "The signed-in identity does not match this transfer.")
    prop = db.get(m.Property, command.asset_id)
    iss = db.scalar(sa.select(m.AnshIssuance).filter_by(property_id=command.asset_id))
    if prop is None or iss is None or iss.issuance_status != IssuanceStatus.CONFIRMED:
        raise ApiError(409, "PROPERTY_NOT_ISSUED", "ANSH for this property has not been issued on DRUNIX.")
    if command.kind == "ACQUISITION" and seller_listing is None and command.from_user_id != prop.issuer_id:
        raise ApiError(409, "INVALID_SELLER", "Acquisition must use the registered issuer inventory.")
    sender, recipient = db.get(m.User, command.from_user_id), db.get(m.User, command.to_user_id)
    if sender is None or recipient is None:
        raise ApiError(422, "INVALID_REQUEST", "Unknown sender or recipient.")
    balance = ledger_position(db, ledger, iss, sender)  # GetBalance on DRUNIX
    free = balance["owned"] - balance["pledged"] - reservations.committed(db, sender.id, iss, exclude_listing_id)
    if command.quantity > free:
        raise ApiError(409, "INSUFFICIENT_BALANCE", "Sender has insufficient ANSH.",
                       {"available_quantity": max(free, 0), "requested_quantity": command.quantity})
    rec = m.MainOperation(kind="ANSH_TRANSFER", actor_id=user.id, property_id=prop.id, state="PREPARING",
                          request_json=json.dumps(command.model_dump()),
                          data_json=json.dumps({"payment": command.payment_outcome}))
    db.add(rec)
    db.flush()
    if command.payment_outcome == "FAILED":  # simulated payment declined: nothing is sent to DRUNIX
        rec.state = "PAYMENT_FAILED"
        db.commit()
        return rec
    if cost_minor is None:
        cost_minor = command.quantity * iss.issue_price_minor if command.kind == "ACQUISITION" else 0
    db.commit()
    op = submit_transfer(db, ledger, settings, issuance=iss, sender=sender, recipient=recipient,
                         quantity=command.quantity, cost_minor=cost_minor, corr=corr)
    rec.ledger_operation_id, rec.state = op.id, ledger_view.state(op)
    db.commit()
    return rec


@router.post("/transfers")
def create_transfer(command: TransferRequest, request: Request, db: DB, user: User,
                    ledger: LedgerPort = Depends(get_ledger), settings: Settings = Depends(get_settings)):
    def op(_key: str):
        rec = start(db, ledger, settings, user, command, correlation_id(request))
        res = result(db, rec)
        if res["state"] == "FAILED":
            raise ApiError(503 if (res["error_code"] or "").startswith("LEDGER_") else 409,
                           res["error_code"] or "LEDGER_SUBMISSION_FAILED", "The ledger did not accept the transfer.",
                           {"operation_id": rec.id})
        return ledger_view.http_status(res["state"]), res

    def now_(d):
        res = result(db, _record(db, d["operation_id"], user))
        return ledger_view.http_status(res["state"]), res

    return run_idempotent(request, db, f"POST /api/v1/ansh/transfers by {user.id}", {"user": user.id, **command.model_dump()}, op,
                          current=now_)


@router.get("/transfers/{operation_id}")
@router.get("/transfers/{operation_id}/status")
def transfer_status(operation_id: str, request: Request, db: DB, user: User):
    return ok(request, result(db, _record(db, operation_id, user)))


@router.post("/transfers/{operation_id}/reconcile")
def reconcile_transfer(operation_id: str, request: Request, db: DB, user: User,
                       ledger: LedgerPort = Depends(get_ledger), settings: Settings = Depends(get_settings)):
    rec = _record(db, operation_id, user)
    if rec.ledger_operation_id:
        op = ledger_view.reconcile(db, ledger, settings, db.get(m.LedgerOperation, rec.ledger_operation_id), user.id)
        rec.state = ledger_view.state(op)
        db.commit()
    return ok(request, result(db, rec))


@router.get("/balances/{property_id}/{holder_id}")
def balance(property_id: str, holder_id: str, request: Request, user: User, ledger: LedgerPort = Depends(get_ledger)):
    if holder_id != user.id:
        raise ApiError(403, "INSUFFICIENT_PERMISSIONS", "The session cannot read another holder balance.")
    try:
        owned = ledger.get_position(property_id, holder_id)["owned"]
    except LedgerUnavailable as exc:
        raise ApiError(503, "LEDGER_UNAVAILABLE", str(exc)) from None
    return ok(request, {"schema_version": 1, "property_id": property_id, "holder_id": holder_id, "quantity": owned,
                        "source": "DRUNIX_EVALUATE"})

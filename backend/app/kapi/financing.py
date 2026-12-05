"""main's /financing contract: simulated loans against ANSH, as on main.

Collateral is an off-chain reservation (main's M5 design): approval reserves the units, release
frees them; no on-chain pledge is created. Ownership is always re-read from DRUNIX before an
assessment, approval or disbursement. Disbursement credits and repayment debits the simulated wallet.
Records live in main_operations (kind FINANCING_APPLICATION) with main's exact record shape.
"""
import json
from datetime import datetime, timezone
from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core.deps import get_ledger
from app.core.errors import ApiError
from app.core.idempotency import run_idempotent
from app.db import models as m
from app.db.enums import UserRole, WalletEntryKind
from app.kapi import reservations
from app.kapi.common import DB, User, investor, ok
from app.ledger.port import LedgerPort, LedgerUnavailable
from app.modules import wallet
from app.modules.lenders import CATALOGUE, DEFAULT_LENDER

router = APIRouter(prefix="/financing", tags=["main API: simulated financing"])
UUID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
NAMES = {"axim-bank": "Axim Bank", "real-finance": "Real Finance", "horizon-credit": "Horizon Credit"}
TARGET = dict(assess="ASSESSED", approve="APPROVED", reject="REJECTED", disburse="DISBURSED", repay="REPAID",
              release="RELEASED")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def catalogue() -> list[dict]:
    return [{"id": lid, "name": NAMES[lid], "simulated": True,
             "offers": [{"id": o.id, "annual_rate_bps": o.annual_rate_bps, "max_ltv_percent": o.max_ltv_bps // 100,
                         "tenures_months": list(o.tenures_months)} for o in offers]}
            for lid, offers in CATALOGUE.items()]


class FinancingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    property_id: Annotated[str, Field(pattern=UUID)]
    asset_class: Literal["ANSH"] = "ANSH"
    lender_id: str = DEFAULT_LENDER
    offer_id: str = "axim-standard"
    quantity: Annotated[int, Field(ge=1, le=9_007_199_254_740_991)]
    unit_value_minor: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,11}$")] = "1000000"
    ltv_percent: Annotated[int, Field(ge=20, le=75)] = 60
    annual_rate_bps: Annotated[int, Field(ge=1, le=3000)] = 1000
    term_months: Annotated[int, Field(ge=1, le=36)] = 12


def quote(c: FinancingRequest) -> dict:
    collateral = c.quantity * int(c.unit_value_minor)
    principal = collateral * c.ltv_percent // 100
    if principal < 1:
        raise ApiError(422, "INVALID_REQUEST", "The illustrative loan must be at least one paise.")
    interest = (principal * c.annual_rate_bps * c.term_months + 60000) // 120000  # half-up simple interest
    return {"collateral_value_minor": str(collateral), "principal_minor": str(principal),
            "interest_minor": str(interest), "repayment_minor": str(principal + interest), "currency": "INR"}


def terms(c: FinancingRequest) -> dict:
    offer = next((o for o in CATALOGUE.get(c.lender_id, ()) if o.id == c.offer_id), None)
    if c.lender_id not in CATALOGUE:
        raise ApiError(422, "INVALID_LENDER", "Select a supported lender.")
    if (offer is None or c.annual_rate_bps != offer.annual_rate_bps or c.ltv_percent * 100 > offer.max_ltv_bps
            or c.term_months not in offer.tenures_months):
        raise ApiError(422, "INVALID_OFFER", "Select a listed lender offer, rate, supported tenure and LTV within its limit.")
    return {"catalogue_version": 1, "lender_id": c.lender_id, "lender_name": NAMES[c.lender_id],
            "offer": {"id": offer.id, "annual_rate_bps": offer.annual_rate_bps, "max_ltv_percent": offer.max_ltv_bps // 100,
                      "tenures_months": list(offer.tenures_months)},
            "ltv_percent": c.ltv_percent, "term_months": c.term_months, "unit_value_minor": c.unit_value_minor,
            "simulated": True}


def _owned(ledger: LedgerPort, property_id: str, holder_id: str) -> int:
    try:
        return ledger.get_position(property_id, holder_id)["owned"]  # GetBalance on DRUNIX
    except LedgerUnavailable as exc:
        raise ApiError(503, "LEDGER_UNAVAILABLE", str(exc)) from None


def _reserved(db, holder_id: str, property_id: str) -> int:
    iss = db.scalar(sa.select(m.AnshIssuance).filter_by(property_id=property_id))
    return reservations.committed(db, holder_id, iss) if iss is not None else reservations.financing(db, holder_id, property_id)


def _records(db, **filters) -> list[m.MainOperation]:
    return db.scalars(sa.select(m.MainOperation).filter_by(kind="FINANCING_APPLICATION", **filters)
                      .order_by(m.MainOperation.created_at.desc())).all()


def _load(rec: m.MainOperation) -> dict:
    return json.loads(rec.data_json)


def _save(rec: m.MainOperation, data: dict) -> None:
    rec.data_json, rec.state = json.dumps(data), data["state"]


def _event(data: dict, state: str, user: m.User) -> None:
    data["state"], data["updated_at"] = state, now()
    role = "LENDER" if user.role == UserRole.LENDER else "INVESTOR"
    data["timeline"].append({"state": state, "timestamp": data["updated_at"], "actor_role": role, "simulated": True})


@router.get("/lenders")
def lenders(request: Request, user: User):
    return ok(request, catalogue())


@router.get("/eligibility/{property_id}")
def eligibility(property_id: str, request: Request, db: DB, user: User, ledger: LedgerPort = Depends(get_ledger)):
    investor(user)
    owned, reserved = _owned(ledger, property_id, user.id), _reserved(db, user.id, property_id)
    return ok(request, {"property_id": property_id, "holder_id": user.id, "owned": owned,
                        "ownership_source": "DRUNIX_EVALUATE", "observed_at": now(), "reserved_simulated": reserved,
                        "eligible_simulated": max(0, owned - reserved), "reservation_shortfall": reserved > owned,
                        "on_chain_lock": False})


@router.get("/applications")
def list_applications(request: Request, db: DB, user: User, lender_id: str = DEFAULT_LENDER):
    if user.role == UserRole.LENDER:
        mine = user.ledger_identity_ref  # the signed-in institution is authoritative
        return ok(request, [d for r in _records(db) if (d := _load(r)).get("lender_id") == mine])
    investor(user)
    return ok(request, [_load(r) for r in _records(db, actor_id=user.id)])


@router.post("/applications", status_code=201)
def apply(command: FinancingRequest, request: Request, db: DB, user: User, ledger: LedgerPort = Depends(get_ledger)):
    investor(user)

    def op(_key: str):
        if db.get(m.Property, command.property_id) is None:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "Property not found.")
        snapshot, valuation = terms(command), quote(command)
        owned = _owned(ledger, command.property_id, user.id)
        if command.quantity > owned - _reserved(db, user.id, command.property_id):
            raise ApiError(409, "INSUFFICIENT_COLLATERAL", "Requested units exceed currently eligible simulated collateral.")
        rec = m.MainOperation(kind="FINANCING_APPLICATION", actor_id=user.id, property_id=command.property_id,
                              state="APPLIED", request_json=json.dumps(command.model_dump()))
        db.add(rec)
        db.flush()
        data = {"type": "SIMULATED_FINANCING", "id": rec.id, "borrower_id": user.id, "borrower_name": user.full_name,
                **command.model_dump(), **valuation, "simulated": True, "on_chain_lock": False,
                "reservation_active": False, "terms_snapshot": snapshot, "reviewer_context": None,
                "lender_name": snapshot["lender_name"], "assessment": None, "outstanding_principal_minor": "0",
                "amount_due_minor": "0", "created_at": now(), "timeline": []}
        _event(data, "APPLIED", user)
        _save(rec, data)
        db.commit()
        return 201, data

    def now_(d):
        rec = db.get(m.MainOperation, d["id"])
        return 201, _load(rec)

    return run_idempotent(request, db, f"POST /api/v1/financing/applications by {user.id}",
                          {"user": user.id, **command.model_dump()}, op, current=now_)


@router.post("/applications/{loan_id}/{action}")
def act(loan_id: str, action: str, request: Request, db: DB, user: User, ledger: LedgerPort = Depends(get_ledger),
        lender_id: str = DEFAULT_LENDER):
    if action not in TARGET:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Financing action was not found.")
    rec = db.get(m.MainOperation, loan_id)
    if rec is None or rec.kind != "FINANCING_APPLICATION":
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Financing application was not found.")
    data = _load(rec)
    if action == "repay":
        if user.id != data["borrower_id"]:
            raise ApiError(403, "INSUFFICIENT_PERMISSIONS", "The investor must confirm simulated repayment.")
    elif user.role != UserRole.LENDER:
        raise ApiError(403, "INSUFFICIENT_PERMISSIONS", "Lender decisions and release require the lender's role.")
    elif data.get("lender_id") != user.ledger_identity_ref:
        raise ApiError(403, "WRONG_LENDER", "Application is not assigned to this lender workspace.")
    target = TARGET[action]
    if data["state"] == target:
        return ok(request, data)  # repeating an action has no further effect
    previous = dict(assess="APPLIED", approve="ASSESSED", disburse="APPROVED", repay="DISBURSED", release="REPAID",
                    reject=data["state"] if data["state"] in ("APPLIED", "ASSESSED") else None)[action]
    if data["state"] != previous:
        raise ApiError(409, "INVALID_FINANCING_STATE", "This action does not follow the current financing stage.")
    if action in ("assess", "approve", "disburse"):  # ownership is re-read from DRUNIX every time
        owned = _owned(ledger, data["property_id"], data["borrower_id"])
        others = _reserved(db, data["borrower_id"], data["property_id"]) - (
            data["quantity"] if data["state"] in reservations.FINANCING_RESERVING else 0)
        enough = data["quantity"] <= owned - others
        data["assessment"] = {"simulated": True, "eligible": enough, "observed_owned": owned,
                              "ownership_source": "DRUNIX_EVALUATE", "observed_at": now(),
                              "risk_band": "MODERATE" if data["ltv_percent"] <= 60 else "ELEVATED",
                              "reason": "Illustrative policy met; no credit bureau or legal pledge verification." if enough
                              else "Current holdings or existing simulated reservations do not support this request."}
        if not enough:
            if data["reservation_active"]:
                raise ApiError(409, "HOLDINGS_CHANGED", "Current holdings no longer cover this reservation.")
            target = "REJECTED"
    if action == "release":
        repaid = db.scalar(sa.select(m.DemoCashEntry).filter_by(main_operation_id=rec.id, kind=WalletEntryKind.REPAYMENT))
        if data.get("amount_due_minor") != "0" or repaid is None:
            raise ApiError(409, "REPAYMENT_NOT_CONFIRMED", "Full repayment must be confirmed before collateral release.")
    if user.role == UserRole.LENDER:
        data["reviewer_context"] = {"actor_id": user.id, "actor_role": "LENDER", "lender_id": user.ledger_identity_ref,
                                    "reviewed_at": now(), "demo_identity": True}
    if target == "APPROVED":
        data["reservation_active"] = True
    if target == "DISBURSED":
        entry = wallet.move(db, data["borrower_id"], WalletEntryKind.DISBURSEMENT, int(data["principal_minor"]),
                            f"main-loan:{rec.id}:disburse", main_operation_id=rec.id)
        data.update(wallet_disbursement_entry_id=entry.id, outstanding_principal_minor=data["principal_minor"],
                    amount_due_minor=data["repayment_minor"], disbursed_at=now())
    if target == "REPAID":
        try:
            entry = wallet.move(db, data["borrower_id"], WalletEntryKind.REPAYMENT, int(data["amount_due_minor"]),
                                f"main-loan:{rec.id}:repay", main_operation_id=rec.id)
        except ApiError as exc:
            if exc.code == "INSUFFICIENT_DEMO_CASH":
                raise ApiError(409, "INSUFFICIENT_DEMO_FUNDS", "Add funds before this simulated repayment.") from None
            raise
        data.update(wallet_repayment_entry_id=entry.id, repaid_amount_minor=data["amount_due_minor"], repaid_at=now(),
                    outstanding_principal_minor="0", amount_due_minor="0")
    if target == "RELEASED":
        data["reservation_active"] = False
    _event(data, target, user)
    _save(rec, data)
    db.commit()
    return ok(request, data)

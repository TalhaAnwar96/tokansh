"""main's /properties and /ansh/issuances contract on this backend's property and issuance logic.

main has no approval screen: an investor creates a DRAFT property (becoming its issuer) and an
operator registers it on DRUNIX (here: scripts/register_property.py). Registered supply equals the
proposed supply, and issuance is one-time and full-supply at the registered price.
"""
import re
from decimal import Decimal
from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.core.audit import asset_event, audit
from app.core.config import Settings
from app.core.deps import correlation_id, get_ledger, get_settings
from app.core.errors import ApiError
from app.core.idempotency import run_idempotent
from app.db import models as m
from app.db.enums import EventSource, PropertyStatus, ValuationPurpose
from app.db.types import utcnow
from app.kapi import ledger_view
from app.kapi.common import DB, User, investor, ok
from app.ledger import executor
from app.ledger.port import LedgerPort, LedgerUnavailable
from app.modules import symbols
from app.modules.common import get_or_404
from app.modules.issuance import start_issuance
from app.modules.properties import registration_op

router = APIRouter(tags=["main API: properties and issuance"])
DEFAULT_PRICE_MINOR = 100_000  # main's default: INR 1,000 per ANSH
UUID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
Money = Annotated[str, StringConstraints(pattern=r"^(0|[1-9][0-9]{0,13})(\.[0-9]{1,2})?$")]


def _minor(value: str) -> int:
    return int(Decimal(value) * 100)


def _rupees(minor: int | None) -> str:
    return format(Decimal(minor or 0) / 100, ".2f")


def location(prop: m.Property) -> str:
    return prop.address if prop.city.lower() in prop.address.lower() else f"{prop.address}, {prop.city}"


def category(prop: m.Property) -> str:
    t = prop.property_type
    return t.replace("_", " ").capitalize() if re.fullmatch(r"[A-Z_]+", t) else t


def view(db, prop: m.Property) -> dict:
    registered = prop.approved_property_ref is not None
    return {"id": prop.id, "name": prop.property_name, "location": location(prop), "category": category(prop),
            "valuation": _rupees(prop.illustrative_valuation_minor), "proposed_supply": prop.proposed_supply,
            "approved_supply": prop.approved_supply if registered else 0,
            "unit_price": _rupees(prop.proposed_issue_price_minor), "currency": "INR", "issuer_id": prop.issuer_id,
            "ansh_symbol": symbols.display(prop), "size": prop.size_description, "description": prop.description,
            "risk_profile": prop.risk_profile, "status": "DRAFT", "verification_status": "NOT_VERIFIED",
            "ledger_registration_status": "REGISTERED" if registered else "NOT_REGISTERED",
            "ledger_transaction_id": prop.drunix_registration_transaction_id if registered else None,
            "created_at": prop.created_at.isoformat().replace("+00:00", "Z")}


class NewProperty(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=160)]
    location: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=255)]
    category: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    valuation: Money
    proposed_supply: Annotated[int, Field(strict=True, gt=0, le=9_007_199_254_740_991)]
    issue_price: Money | None = None
    currency: Literal["INR"]
    friendly_symbol: Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9-]{1,31}$")] | None = None
    size: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] | None = None
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None
    risk_profile: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)] | None = None

    @field_validator("valuation", "issue_price")
    @classmethod
    def positive(cls, value):
        if value is not None and Decimal(value) <= 0:
            raise ValueError("Monetary amounts must be positive")
        return value


@router.post("/properties", status_code=201)
def create_property(command: NewProperty, request: Request, db: DB, user: User):
    investor(user)

    def op(_key: str):
        valuation = _minor(command.valuation)
        price = _minor(command.issue_price) if command.issue_price else DEFAULT_PRICE_MINOR
        city = command.location.split(",")[-1].strip() or command.location
        prop = m.Property(property_name=command.name, property_type=command.category, description=command.description,
                          address=command.location, city=city[:80], country="India",
                          illustrative_valuation_minor=valuation, proposed_supply=command.proposed_supply,
                          proposed_issue_price_minor=price, issuer_id=user.id, is_synthetic=True,
                          friendly_symbol=symbols.allocate(db, command.name, command.friendly_symbol),
                          size_description=command.size, risk_profile=command.risk_profile)
        db.add(prop)
        db.flush()
        db.add(m.PropertyValuation(property_id=prop.id, purpose=ValuationPurpose.ILLUSTRATIVE_MARKET,
                                   property_value_minor=valuation, unit_value_minor=price, currency="INR",
                                   valuation_source="Issuer-declared illustrative valuation (synthetic)",
                                   is_simulated=True, observed_at=utcnow()))
        audit(db, entity_type="property", entity_id=prop.id, operation_type="PROPERTY_CREATED", actor_id=user.id,
              new_state=PropertyStatus.DRAFT, correlation_id=correlation_id(request))
        asset_event(db, event_type="PROPERTY_ONBOARDED", source=EventSource.APPLICATION, property_id=prop.id,
                    actor_id=user.id, description=f"{prop.property_name} created as a draft.")
        db.commit()
        return 201, view(db, prop)

    return run_idempotent(request, db, f"POST /api/v1/properties by {user.id}", {"user": user.id, **command.model_dump()}, op,
                          current=lambda d: (201, view(db, get_or_404(db, m.Property, d["id"], "Property"))))


@router.get("/properties")
def list_properties(request: Request, db: DB, user: User, page: Annotated[int, Query(ge=1)] = 1,
                    page_size: Annotated[int, Query(ge=1, le=100)] = 20, include_archived: bool = False):
    total = db.scalar(sa.select(sa.func.count()).select_from(m.Property)) or 0
    rows = db.scalars(sa.select(m.Property).order_by(m.Property.created_at, m.Property.id)
                      .offset((page - 1) * page_size).limit(page_size)).all()
    return ok(request, {"items": [view(db, p) for p in rows], "page": page, "page_size": page_size,
                        "total_items": total, "total_pages": (total + page_size - 1) // page_size})


@router.get("/properties/{property_id}")
def get_property(property_id: str, request: Request, db: DB, user: User):
    return ok(request, view(db, get_or_404(db, m.Property, property_id, "Property")))


@router.get("/properties/{property_id}/issuance-state")
def issuance_state(property_id: str, request: Request, db: DB, user: User, ledger: LedgerPort = Depends(get_ledger)):
    prop = get_or_404(db, m.Property, property_id, "Property")
    if prop.issuer_id != user.id:
        raise ApiError(403, "INSUFFICIENT_PERMISSIONS", "Only the authenticated property issuer may read issuance state.")
    if prop.approved_property_ref is None:
        raise ApiError(409, "PROPERTY_NOT_REGISTERED", "The property is not registered on DRUNIX.")
    try:
        s = ledger.get_issuance_state(prop.id)
    except LedgerUnavailable as exc:
        raise ApiError(503, "LEDGER_UNAVAILABLE", str(exc)) from None
    if s is None:
        raise ApiError(502, "INVALID_LEDGER_RESPONSE", "DRUNIX has no registration for this property.")
    return ok(request, {"property_id": prop.id, "approved_supply": prop.approved_supply, "issued_supply": s["issued"],
                        "remaining_supply": s["remaining"], "state": "ISSUED" if s["issued"] else "REGISTERED",
                        "source": "DRUNIX"})


# ---------------------------------------------------------------- issuance

class IssuanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    property_id: Annotated[str, Field(pattern=UUID)]
    quantity: Annotated[int, Field(strict=True, ge=1, le=9_007_199_254_740_991)]
    issue_price_minor: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,15}$")]
    currency: Literal["INR"]


def issuance_result(db, op: m.LedgerOperation) -> dict:
    iss = db.get(m.AnshIssuance, op.entity_id)
    st = ledger_view.state(op)
    request_echo = {"property_id": iss.property_id, "quantity": iss.requested_quantity,
                    "issue_price_minor": str(iss.issue_price_minor), "currency": "INR"}
    issuance = None
    if st == "COMMITTED_VALID":
        issuance = {"property_id": iss.property_id, "issuer_id": iss.issuer_id, "quantity": iss.issued_quantity,
                    "operation_id": op.id}
    return {"operation_id": op.id, "state": st, "transaction_id": ledger_view.transaction_id(op),
            "request": request_echo, "commit": ledger_view.commit(op), "issuance": issuance,
            "error_code": op.error_code, "status_source": "PERSISTED_WORKFLOW",
            "ownership_confirmed": st == "COMMITTED_VALID"}


def _issuance_op(db, operation_id: str, user: m.User) -> m.LedgerOperation:
    op = db.get(m.LedgerOperation, operation_id)
    iss = db.get(m.AnshIssuance, op.entity_id) if op is not None and op.entity_type == "issuance" else None
    if iss is None or iss.issuer_id != user.id:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Issuance was not found.")
    return op


@router.post("/ansh/issuances")
def create_issuance(command: IssuanceRequest, request: Request, db: DB, user: User,
                    ledger: LedgerPort = Depends(get_ledger), settings: Settings = Depends(get_settings)):
    investor(user)

    def op(_key: str):
        prop = get_or_404(db, m.Property, command.property_id, "Property")
        if prop.issuer_id != user.id:
            raise ApiError(403, "INSUFFICIENT_PERMISSIONS", "The session is not the registered property issuer.")
        if prop.approved_property_ref is None:
            raise ApiError(409, "PROPERTY_NOT_APPROVED", "Property approval and committed ledger registration are required.")
        price = int(command.issue_price_minor)
        if (command.quantity != prop.approved_supply or price != prop.proposed_issue_price_minor
                or command.quantity * price != prop.illustrative_valuation_minor):
            raise ApiError(422, "INCONSISTENT_ISSUANCE_ECONOMICS",
                           "Issuance must use the registered full supply and issue price, and supply x price must equal the valuation.")
        _iss, ledger_op = start_issuance(db, ledger, settings, prop, user, command.quantity, price, "INR",
                                         correlation_id(request))
        result = issuance_result(db, ledger_op)
        if result["state"] == "FAILED":
            code = ledger_op.error_code or "LEDGER_SUBMISSION_FAILED"
            status = 503 if code.startswith("LEDGER_UNAVAILABLE") or code == "LEDGER_FUNCTION_UNAVAILABLE" else 409
            raise ApiError(status, code, ledger_op.error_message or "The ledger did not accept the issuance.",
                           {"operation_id": ledger_op.id})
        return ledger_view.http_status(result["state"]), result

    def now_(d):
        res = issuance_result(db, _issuance_op(db, d["operation_id"], user))
        return ledger_view.http_status(res["state"]), res

    return run_idempotent(request, db, f"POST /api/v1/ansh/issuances by {user.id}", {"user": user.id, **command.model_dump()}, op,
                          current=now_)


@router.get("/ansh/issuances/{operation_id}")
@router.get("/ansh/issuances/{operation_id}/status")
def issuance_status(operation_id: str, request: Request, db: DB, user: User):
    return ok(request, issuance_result(db, _issuance_op(db, operation_id, user)))


@router.post("/ansh/issuances/{operation_id}/reconcile")
def reconcile_issuance(operation_id: str, request: Request, db: DB, user: User,
                       ledger: LedgerPort = Depends(get_ledger), settings: Settings = Depends(get_settings)):
    op = _issuance_op(db, operation_id, user)
    return ok(request, issuance_result(db, ledger_view.reconcile(db, ledger, settings, op, user.id)))

"""main's /marketplace (offerings, purchases) and /demo-wallet contract on this backend.

Offerings are our marketplace listings. A purchase reserves offering units and the buyer's cash,
transfers through the ledger executor, and settles (buyer debited, seller credited) only after the
DRUNIX commit; a definitive failure releases the reservation. Every read re-syncs a purchase from
its ledger operation, so a commit found by any reconcile path settles exactly once.
"""
import json
from datetime import timezone
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.core.deps import correlation_id, get_ledger, get_settings
from app.core.errors import ApiError
from app.core.idempotency import run_idempotent
from app.db import models as m
from app.db.enums import IssuanceStatus, ListingStatus, WalletEntryKind
from app.db.types import utcnow
from app.kapi import ledger_view, reservations
from app.kapi.common import DB, User, investor, ok
from app.kapi.transfers import TransferRequest, start as start_transfer
from app.ledger.port import LedgerPort
from app.modules import wallet
from app.modules.ledger_reads import ledger_position

router = APIRouter(tags=["main API: marketplace and wallet"])
UUID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
RESERVING = {"RESERVED", "PREPARING", "PREPARED", "SUBMISSION_PENDING", "SUBMITTED", "UNKNOWN",
             "COMMITTED_PENDING_SETTLEMENT", "RECONCILIATION_REQUIRED"}
STATUS = {ListingStatus.ACTIVE: "ACTIVE", ListingStatus.PARTIALLY_FILLED: "ACTIVE", ListingStatus.FILLED: "SOLD_OUT"}


def _iso(dt) -> str:
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()


def _purchases(db, **filters) -> list[m.MainOperation]:
    return db.scalars(sa.select(m.MainOperation).filter_by(kind="PURCHASE", **filters)).all()


def _pdata(rec: m.MainOperation) -> dict:
    return json.loads(rec.data_json)


def reserved_units(db, listing_id: str) -> int:
    return sum(_pdata(p)["quantity"] for p in _purchases(db) if p.state in RESERVING and _pdata(p)["listing_id"] == listing_id)


def reserved_cash(db, buyer_id: str, exclude: str | None = None) -> int:
    return sum(_pdata(p)["total_minor"] for p in _purchases(db, actor_id=buyer_id) if p.state in RESERVING and p.id != exclude)


# ---------------------------------------------------------------- offerings

def offering_view(db, lst: m.MarketplaceListing) -> dict:
    iss = db.get(m.AnshIssuance, lst.issuance_id)
    prop = db.get(m.Property, iss.property_id)
    reserved = reserved_units(db, lst.id)
    sold = lst.quantity - lst.remaining_quantity
    if lst.listing_status in (ListingStatus.CANCELLED, ListingStatus.EXPIRED, ListingStatus.DRAFT):
        status = "CLOSED"
    else:
        status = STATUS[lst.listing_status]
    seller = db.get(m.User, lst.seller_id)
    return {"id": lst.id, "property_id": prop.id, "issuer_id": lst.seller_id, "seller_id": lst.seller_id,
            "seller_name": seller.full_name, "sale_type": "PRIMARY" if lst.seller_id == prop.issuer_id else "SECONDARY",
            "offered_quantity": lst.quantity, "sold_quantity": sold, "reserved_quantity": reserved,
            "available_quantity": lst.quantity - sold - reserved, "price_minor": str(lst.unit_price_minor),
            "currency": "INR", "status": status, "created_at": _iso(lst.created_at), "updated_at": _iso(lst.updated_at)}


class OfferingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    property_id: Annotated[str, Field(pattern=UUID)]
    quantity: Annotated[int, Field(ge=1, le=9_007_199_254_740_991)]
    price_minor: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,15}$")


@router.post("/marketplace/offerings", status_code=201)
def create_offering(command: OfferingCreate, request: Request, db: DB, user: User,
                    ledger: LedgerPort = Depends(get_ledger)):
    investor(user)
    prop = db.get(m.Property, command.property_id)
    if prop is None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Property not found.")
    iss = db.scalar(sa.select(m.AnshIssuance).filter_by(property_id=prop.id))
    if prop.approved_property_ref is None or iss is None or iss.issuance_status != IssuanceStatus.CONFIRMED:
        raise ApiError(409, "PROPERTY_NOT_REGISTERED", "The property registration and issuance are not committed.")
    open_ = db.scalar(sa.select(m.MarketplaceListing).where(
        m.MarketplaceListing.seller_id == user.id, m.MarketplaceListing.issuance_id == iss.id,
        m.MarketplaceListing.listing_status.in_(reservations.OPEN_LISTING)))
    if open_ is not None:
        raise ApiError(409, "ACTIVE_OFFERING_EXISTS", "The seller already has an active offering for this property.")
    balance = ledger_position(db, ledger, iss, user)  # GetBalance on DRUNIX
    if command.quantity > balance["owned"] - balance["pledged"] - reservations.committed(db, user.id, iss):
        raise ApiError(409, "INSUFFICIENT_TRANSFERABLE_BALANCE", "The offering exceeds transferable holdings.")
    price = int(command.price_minor) if command.price_minor else prop.proposed_issue_price_minor
    lst = m.MarketplaceListing(seller_id=user.id, issuance_id=iss.id, quantity=command.quantity,
                               remaining_quantity=command.quantity, unit_price_minor=price, currency="INR",
                               listing_status=ListingStatus.ACTIVE)
    db.add(lst)
    db.commit()
    return ok(request, offering_view(db, lst))


@router.get("/marketplace/offerings")
def list_offerings(request: Request, db: DB, user: User, mine: bool = False, active_only: bool = True,
                   include_archived: bool = False):
    q = sa.select(m.MarketplaceListing).order_by(m.MarketplaceListing.created_at, m.MarketplaceListing.id)
    if mine:
        q = q.where(m.MarketplaceListing.seller_id == user.id)
    if active_only:
        q = q.where(m.MarketplaceListing.listing_status.in_(reservations.OPEN_LISTING))
    return ok(request, [offering_view(db, lst) for lst in db.scalars(q)])


def _listing(db, offering_id: str) -> m.MarketplaceListing:
    lst = db.get(m.MarketplaceListing, offering_id)
    if lst is None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Sale offering was not found.")
    return lst


@router.get("/marketplace/offerings/{offering_id}")
def get_offering(offering_id: str, request: Request, db: DB, user: User):
    return ok(request, offering_view(db, _listing(db, offering_id)))


@router.post("/marketplace/offerings/{offering_id}/close")
def close_offering(offering_id: str, request: Request, db: DB, user: User):
    lst = _listing(db, offering_id)
    if lst.seller_id != user.id:
        raise ApiError(403, "INSUFFICIENT_PERMISSIONS", "Only the offering seller may close it.")
    if reserved_units(db, lst.id):
        raise ApiError(409, "PURCHASE_RESERVATION_PENDING", "The offering has an unresolved purchase reservation.")
    if lst.listing_status in reservations.OPEN_LISTING:
        lst.listing_status = ListingStatus.CANCELLED
        db.commit()
    return ok(request, offering_view(db, lst))


# ---------------------------------------------------------------- purchases

class PurchaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    offering_id: Annotated[str, Field(pattern=UUID)]
    quantity: Annotated[int, Field(ge=1, le=9_007_199_254_740_991)]


def purchase_view(db, rec: m.MainOperation) -> dict:
    d = _pdata(rec)
    op = db.get(m.LedgerOperation, rec.ledger_operation_id) if rec.ledger_operation_id else None
    return {"operation_id": rec.id, "offering_id": d["listing_id"], "property_id": rec.property_id,
            "buyer_id": rec.actor_id, "seller_id": d["seller_id"], "quantity": d["quantity"],
            "price_minor": str(d["price_minor"]), "total_amount_minor": str(d["total_minor"]), "currency": "INR",
            "state": rec.state, "transfer_operation_id": d.get("transfer_id"),
            "transaction_id": ledger_view.transaction_id(op), "error_code": rec.error_code,
            "created_at": _iso(rec.created_at), "updated_at": _iso(rec.updated_at)}


def _settle(db, rec: m.MainOperation) -> None:
    d = _pdata(rec)
    lst = db.get(m.MarketplaceListing, d["listing_id"])
    wallet.move(db, rec.actor_id, WalletEntryKind.PURCHASE_PAYMENT, d["total_minor"], f"purchase:{rec.id}:debit")
    wallet.move(db, d["seller_id"], WalletEntryKind.SALE_PROCEEDS, d["total_minor"], f"purchase:{rec.id}:proceeds")
    lst.remaining_quantity -= d["quantity"]
    lst.listing_status = ListingStatus.FILLED if lst.remaining_quantity == 0 else ListingStatus.PARTIALLY_FILLED
    rec.state = "SETTLED"


def sync(db, rec: m.MainOperation) -> m.MainOperation:
    """Bring a purchase in line with its transfer's ledger outcome (settle once, or release)."""
    if rec.state in ("SETTLED", "FAILED", "COMMITTED_INVALID") or not rec.ledger_operation_id:
        return rec
    st = ledger_view.state(db.get(m.LedgerOperation, rec.ledger_operation_id))
    if st == "COMMITTED_VALID":
        _settle(db, rec)
    elif st in ("FAILED", "COMMITTED_INVALID"):
        rec.state, rec.error_code = st, db.get(m.LedgerOperation, rec.ledger_operation_id).error_code
    else:
        rec.state = st
    rec.updated_at = utcnow()
    db.commit()
    return rec


@router.post("/marketplace/purchases")
def create_purchase(command: PurchaseRequest, request: Request, db: DB, user: User,
                    ledger: LedgerPort = Depends(get_ledger), settings: Settings = Depends(get_settings)):
    investor(user)

    def op(_key: str):
        lst = db.get(m.MarketplaceListing, command.offering_id)
        if lst is None or lst.listing_status not in reservations.OPEN_LISTING:
            raise ApiError(409, "OFFERING_NOT_ACTIVE", "The sale offering is not active.")
        if lst.seller_id == user.id:
            raise ApiError(422, "SELF_PURCHASE_NOT_ALLOWED", "The seller cannot purchase from its own offering.")
        if command.quantity > offering_view(db, lst)["available_quantity"]:
            raise ApiError(409, "INSUFFICIENT_OFFERING_INVENTORY", "The requested quantity exceeds offering availability.")
        total = command.quantity * lst.unit_price_minor
        if wallet.balance(db, user.id) - reserved_cash(db, user.id) < total:
            raise ApiError(409, "INSUFFICIENT_AVAILABLE_CASH", "Available simulated cash is insufficient.")
        iss = db.get(m.AnshIssuance, lst.issuance_id)
        rec = m.MainOperation(kind="PURCHASE", actor_id=user.id, property_id=iss.property_id, state="RESERVED",
                              request_json=json.dumps(command.model_dump()),
                              data_json=json.dumps({"listing_id": lst.id, "seller_id": lst.seller_id,
                                                    "quantity": command.quantity, "price_minor": lst.unit_price_minor,
                                                    "total_minor": total}))
        db.add(rec)
        db.commit()  # the reservation is durable before any ledger call
        transfer = TransferRequest(asset_id=iss.property_id, from_user_id=lst.seller_id, to_user_id=user.id,
                                   quantity=command.quantity, kind="ACQUISITION", payment_outcome="SUCCESS")
        try:
            t = start_transfer(db, ledger, settings, user, transfer, correlation_id(request), cost_minor=total,
                               exclude_listing_id=lst.id, seller_listing=lst)
        except ApiError as exc:
            rec.state, rec.error_code = "FAILED", exc.code
            db.commit()
            raise ApiError(exc.status, exc.code, exc.message, {"operation_id": rec.id}) from None
        d = _pdata(rec)
        d["transfer_id"] = t.id
        rec.data_json, rec.ledger_operation_id = json.dumps(d), t.ledger_operation_id
        db.commit()
        sync(db, rec)
        return ledger_view.http_status(rec.state if rec.state != "SETTLED" else "COMMITTED_VALID"), purchase_view(db, rec)

    def now_(d):
        rec = sync(db, _purchase(db, d["operation_id"], user))
        return ledger_view.http_status(rec.state if rec.state != "SETTLED" else "COMMITTED_VALID"), purchase_view(db, rec)

    return run_idempotent(request, db, f"POST /api/v1/marketplace/purchases by {user.id}", {"user": user.id, **command.model_dump()}, op,
                          current=now_)


def _purchase(db, purchase_id: str, user: m.User) -> m.MainOperation:
    rec = db.get(m.MainOperation, purchase_id)
    if rec is None or rec.kind != "PURCHASE" or rec.actor_id != user.id:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Purchase was not found.")
    return rec


@router.get("/marketplace/purchases/{purchase_id}")
def get_purchase(purchase_id: str, request: Request, db: DB, user: User):
    return ok(request, purchase_view(db, sync(db, _purchase(db, purchase_id, user))))


@router.post("/marketplace/purchases/{purchase_id}/reconcile")
def reconcile_purchase(purchase_id: str, request: Request, db: DB, user: User,
                       ledger: LedgerPort = Depends(get_ledger), settings: Settings = Depends(get_settings)):
    rec = _purchase(db, purchase_id, user)
    if rec.ledger_operation_id and rec.state in RESERVING:
        ledger_view.reconcile(db, ledger, settings, db.get(m.LedgerOperation, rec.ledger_operation_id), user.id)
    return ok(request, purchase_view(db, sync(db, rec)))


# ---------------------------------------------------------------- wallet

KIND = {"PURCHASE_PAYMENT": "PURCHASE_DEBIT"}
ALLOWED = {"DEMO_FUNDS", "WITHDRAWAL", "DISBURSEMENT", "REPAYMENT", "PURCHASE_DEBIT", "SALE_PROCEEDS"}


def _purchase_ref(ref: str) -> str | None:
    parts = ref.split(":")
    return parts[1] if len(parts) == 3 and parts[0] in ("purchase", "order") else None


def entry_view(e: m.DemoCashEntry) -> dict:
    return {"id": e.id, "kind": KIND.get(e.kind.value, e.kind.value), "amount_minor": str(e.amount_minor),
            "balance_after_minor": str(e.balance_after_minor), "loan_id": e.loan_id or e.main_operation_id,
            "purchase_id": _purchase_ref(e.reference_key), "created_at": _iso(e.created_at), "currency": "INR",
            "simulated": True, "status": "SIMULATED_COMPLETED"}


@router.get("/demo-wallet")
def wallet_balance(request: Request, db: DB, user: User):
    investor(user)
    total, held = wallet.balance(db, user.id), reserved_cash(db, user.id)
    return ok(request, {"investor_id": user.id, "balance_minor": str(total), "reserved_minor": str(min(held, total)),
                        "available_minor": str(max(0, total - held)), "currency": "INR", "simulated": True})


@router.get("/demo-wallet/activity")
def wallet_activity(request: Request, db: DB, user: User):
    investor(user)
    acct = db.scalar(sa.select(m.DemoCashAccount).filter_by(user_id=user.id))
    if acct is None:
        return ok(request, [])
    rows = db.scalars(sa.select(m.DemoCashEntry).filter_by(account_id=acct.id)
                      .order_by(m.DemoCashEntry.created_at.desc(), m.DemoCashEntry.id)).all()
    # main has no refund entry: a refunded payment and its refund are left out together.
    refunded = {_purchase_ref(e.reference_key) for e in rows if e.kind == WalletEntryKind.PURCHASE_REFUND}
    return ok(request, [entry_view(e) for e in rows
                        if KIND.get(e.kind.value, e.kind.value) in ALLOWED and _purchase_ref(e.reference_key) not in refunded])


class CashRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    amount_minor: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,15}$")]


@router.post("/demo-wallet/{action}")
def cash_action(action: str, command: CashRequest, request: Request, db: DB, user: User):
    investor(user)
    if action not in ("fund", "withdraw"):
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Wallet action was not found.")
    amount = int(command.amount_minor)

    def op(key: str):
        if action == "withdraw" and wallet.balance(db, user.id) - reserved_cash(db, user.id) < amount:
            raise ApiError(409, "INSUFFICIENT_AVAILABLE_CASH", "Reserved purchase cash is not available for this debit.")
        try:
            entry = wallet.move(db, user.id, WalletEntryKind.DEMO_FUNDS if action == "fund" else WalletEntryKind.WITHDRAWAL,
                                amount, f"main:{user.id}:{action}:{key}")
        except ApiError as exc:
            if exc.code == "INSUFFICIENT_DEMO_CASH":
                raise ApiError(409, "INSUFFICIENT_DEMO_FUNDS", "Add funds before this simulated payment.") from None
            raise
        db.commit()
        return 200, entry_view(entry)

    return run_idempotent(request, db, f"POST /api/v1/demo-wallet/{action} by {user.id}", {"user": user.id, "amount": amount}, op)

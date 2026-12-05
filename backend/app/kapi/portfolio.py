"""main's GET /portfolio: registered properties with issued supply and the investor's balance read
live from DRUNIX, minus main's reservations (simulated financing and open offerings)."""
from datetime import datetime, timezone

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request

from app.core.deps import get_ledger
from app.db import models as m
from app.kapi import reservations
from app.kapi.common import DB, User, investor, ok
from app.kapi.properties import category, location
from app.ledger.port import LedgerPort, LedgerUnavailable
from app.modules import symbols

router = APIRouter(tags=["main API: portfolio"])


def read(db, ledger: LedgerPort, user: m.User) -> dict:
    props = db.scalars(sa.select(m.Property).where(m.Property.approved_property_ref.is_not(None))
                       .order_by(m.Property.created_at, m.Property.id)).all()
    items = []
    for prop in props:
        iss = db.scalar(sa.select(m.AnshIssuance).filter_by(property_id=prop.id))
        pledged = reservations.financing(db, user.id, prop.id)
        on_offer = reservations.listed(db, user.id, iss.id) if iss is not None else 0
        item = {"property_id": prop.id, "ansh_id": "ANSH-" + prop.id.lower(), "ansh_symbol": symbols.display(prop),
                "name": prop.property_name, "category": category(prop), "location": location(prop),
                "size": prop.size_description, "description": prop.description, "risk_profile": prop.risk_profile,
                "issuer_id": prop.issuer_id, "registration_status": "REGISTERED", "issuance_status": "UNAVAILABLE",
                "approved_valuation_minor": str(prop.illustrative_valuation_minor),
                "initial_issue_price_minor": str(prop.proposed_issue_price_minor), "currency": "INR",
                "approved_supply": prop.approved_supply, "issued_supply": None, "owned_units": None,
                "pledged_units": pledged, "offering_committed_units": on_offer, "transferable_units": None,
                "observation_status": "UNAVAILABLE", "source": "DRUNIX_EVALUATE", "observed_at": None,
                "error_code": None}
        try:
            state = ledger.get_issuance_state(prop.id)  # GetIssuanceState on DRUNIX
            owned = ledger.get_position(prop.id, user.id)["owned"]  # GetBalance on DRUNIX
        except LedgerUnavailable:
            item["error_code"] = "LEDGER_UNAVAILABLE"
            items.append(item)
            continue
        if state is None:
            item["error_code"] = "PROPERTY_NOT_REGISTERED"
            items.append(item)
            continue
        item.update({"issuance_status": "ISSUED" if state["issued"] else "REGISTERED", "issued_supply": state["issued"],
                     "owned_units": owned, "transferable_units": max(0, owned - pledged - on_offer),
                     "observation_status": "AVAILABLE", "observed_at": datetime.now(timezone.utc).isoformat()})
        items.append(item)
    unavailable = sum(1 for i in items if i["observation_status"] == "UNAVAILABLE")
    valued = [i for i in items if i["observation_status"] == "AVAILABLE" and i["issued_supply"]]
    status = "COMPLETE" if unavailable == 0 else "UNAVAILABLE" if unavailable == len(items) else "PARTIAL"
    total = sum(i["owned_units"] * int(i["initial_issue_price_minor"]) for i in valued)
    return {"investor_id": user.id, "currency": "INR", "items": items,
            "aggregate": {"status": status, "observed_property_count": len(valued) if status != "UNAVAILABLE" else 0,
                          "total_indicative_value_minor": str(total) if status == "COMPLETE" else None,
                          "valuation_basis": "INITIAL_ISSUE_PRICE" if status == "COMPLETE" and valued else None},
            "source": "DRUNIX_EVALUATE"}


@router.get("/portfolio")
def portfolio(request: Request, db: DB, user: User, include_archived: bool = False,
              ledger: LedgerPort = Depends(get_ledger)):
    investor(user)
    return ok(request, read(db, ledger, user))

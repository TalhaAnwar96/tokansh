"""Units an owner cannot move right now, beyond what DRUNIX shows (main's reservations).

Open marketplace listings (remaining quantity), main's simulated financing reservations
(applications approved or disbursed) and this backend's on-ledger pledges.
"""
import json

import sqlalchemy as sa

from app.db import models as m
from app.db.enums import ListingStatus

FINANCING_RESERVING = {"APPROVED", "DISBURSED", "REPAID"}  # held until the lender releases
OPEN_LISTING = (ListingStatus.ACTIVE, ListingStatus.PARTIALLY_FILLED)


def listed(db, seller_id: str, issuance_id: str, exclude_listing_id: str | None = None) -> int:
    q = sa.select(sa.func.coalesce(sa.func.sum(m.MarketplaceListing.remaining_quantity), 0)).where(
        m.MarketplaceListing.seller_id == seller_id, m.MarketplaceListing.issuance_id == issuance_id,
        m.MarketplaceListing.listing_status.in_(OPEN_LISTING))
    if exclude_listing_id:
        q = q.where(m.MarketplaceListing.id != exclude_listing_id)
    return int(db.scalar(q) or 0)


def financing(db, investor_id: str, property_id: str) -> int:
    rows = db.scalars(sa.select(m.MainOperation).filter_by(kind="FINANCING_APPLICATION", actor_id=investor_id,
                                                           property_id=property_id)).all()
    return sum(json.loads(r.request_json).get("quantity", 0) for r in rows if r.state in FINANCING_RESERVING)


def committed(db, owner_id: str, issuance: m.AnshIssuance, exclude_listing_id: str | None = None) -> int:
    return listed(db, owner_id, issuance.id, exclude_listing_id) + financing(db, owner_id, issuance.property_id)

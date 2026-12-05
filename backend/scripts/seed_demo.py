"""Seed synthetic demonstration data into the TokANSH application database.

    python -m scripts.seed_demo                  # users + simulated REIT holdings
    python -m scripts.seed_demo --with-property  # also TechPark One as a DRAFT property
    python -m scripts.seed_demo --with-showcase  # also the 8 showcase properties, awaiting review

Safe to run repeatedly: rows have fixed identifiers and are skipped when present.

Deliberately NOT seeded: issuances, ownership positions, pledges, listings and
anything else that is ledger-backed. Those rows may only appear after a genuine
DRUNIX commit (ADR-005, ADR-007); seeding them would fabricate ledger state.
"""
import argparse
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.db import models as m
from app.db.enums import DocumentType, PropertyStatus, UserRole, ValuationPurpose, WalletEntryKind
from app.db.session import init_engine
from app.modules import wallet

NS = uuid.UUID("6f1c2a54-0d7e-4a55-9a53-70b1c0a5e001")
INR = 100  # paise per rupee
CRORE = 10_000_000 * INR
OBSERVED = datetime(2026, 11, 16, 0, 0, tzinfo=timezone.utc)

# Illustrative figures from AGENTS.md section 8 and BUSINESS_RULES section 14.
TECHPARK_VALUATION = 100 * CRORE   # INR 100 crore
TECHPARK_SUPPLY = 100_000          # ANSH
TECHPARK_UNIT_VALUE = 10_000 * INR  # INR 10,000 per ANSH
# Opening SIMULATED demo cash, so Aarav can pay for 500 ANSH (INR 50 lakh) from the demo wallet.
OPENING_CASH = (("aarav", 1 * CRORE),) + tuple((k, 50 * 100_000 * INR) for k in ("rohan", "priya", "vikram", "ananya", "neha", "arjun"))


def sid(name: str) -> str:
    return str(uuid.uuid5(NS, name))


# Fixed user IDs shared with main's frontend (frontend/src/api/transfers.ts, auth on main).
# "recipient" is main's non-login transfer recipient; every holder must be a user here.
FIXED_USER_IDS = {
    "admin": "00000000-0000-4000-8000-000000000001", "recipient": "00000000-0000-4000-8000-000000000005",
    "aarav": "00000000-0000-4000-8000-000000000003", "meera": "00000000-0000-4000-8000-000000000006",
    "rohan": "00000000-0000-4000-8000-000000000007", "priya": "00000000-0000-4000-8000-000000000008",
    "vikram": "00000000-0000-4000-8000-000000000009", "ananya": "00000000-0000-4000-8000-000000000010",
    "neha": "00000000-0000-4000-8000-000000000011", "arjun": "00000000-0000-4000-8000-000000000012",
}


def user_id(key: str) -> str:
    return FIXED_USER_IDS.get(key) or sid(f"user:{key}")


# (seed key, display name, email, role, demo login username). Lenders are fictional institutions.
USERS = [
    ("meera", "Meera", "meera@demo.tokansh.example", UserRole.ISSUER, "meera"),
    ("admin", "Platform Admin", "admin@demo.tokansh.example", UserRole.ADMIN, "admin"),
    ("aarav", "Aarav", "aarav@demo.tokansh.example", UserRole.INVESTOR, "aarav"),
    ("lender", "Axim Bank", "axim-bank@demo.tokansh.example", UserRole.LENDER, "axim-bank"),
    ("real-finance", "Real Finance", "real-finance@demo.tokansh.example", UserRole.LENDER, "real-finance"),
    ("horizon-credit", "Horizon Credit", "horizon-credit@demo.tokansh.example", UserRole.LENDER, "horizon-credit"),
] + [("recipient", "Transfer recipient", "recipient@demo.tokansh.example", UserRole.INVESTOR, "recipient")] + [
    (key, key.title(), f"{key}@demo.tokansh.example", UserRole.INVESTOR, key)
     for key in ("rohan", "priya", "vikram", "ananya", "neha", "arjun")]  # showcase investors (from main)

# Showcase catalogue (adopted from main's seed_showcase.py). Synthetic properties at an illustrative
# INR 1,000 per ANSH, supply = valuation / 1,000. Seeded only as SUBMITTED application records:
# approval, DRUNIX registration, issuance and holdings happen through the API
# (scripts/provision_showcase.py), never by writing ledger-shaped rows here.
SHOWCASE_PRICE = 1_000 * INR
# (symbol, name, city, property type, size, valuation INR, description, risk note)
SHOWCASE = [
    ("OAK", "Silver Oak Residential Plot", "Wagholi, Pune", "RESIDENTIAL_PLOT", "2,400 sq. ft.", 6_000_000,
     "A compact residential land parcel for owner-led tokenization.", "Vacant land; no rental income assumption."),
    ("GREEN", "Green Acres Farmland", "Nashik", "AGRICULTURAL_LAND", "5 acres", 8_500_000,
     "A productive agricultural parcel illustrating a non-urban property owner journey.",
     "Agricultural use and weather exposure; no rental income assumption."),
    ("NEST", "Urban Nest Residences", "Kharadi, Pune", "RESIDENTIAL_APARTMENT", "1,450 sq. ft.", 12_000_000,
     "A residential unit positioned near a growing employment corridor.", "Residential vacancy and local market liquidity risk."),
    ("CORNER", "Cornerstone Retail", "Indore", "COMMERCIAL_RETAIL", "1,800 sq. ft.", 15_000_000,
     "A neighbourhood retail asset with a visible commercial use case.", "Tenant concentration and commercial vacancy risk."),
    ("HILL", "Hillcrest Boutique Retreat", "Lonavala", "HOSPITALITY", "12 rooms", 35_000_000,
     "A small hospitality asset demonstrating diversified property access.", "Seasonality and hospitality operating risk."),
    ("METRO", "Metro Logistics Hub", "Chakan, Pune", "WAREHOUSE", "8,000 sq. ft.", 24_000_000,
     "A logistics-oriented warehouse close to a major industrial corridor.", "Industrial tenant and logistics-cycle risk."),
    ("PALM", "Palm Haven Villa", "North Goa", "HOLIDAY_VILLA", "3,200 sq. ft.", 27_500_000,
     "A leisure property illustrating an owner-led hospitality opportunity.", "Seasonality and holiday-demand risk."),
    ("SUMMIT", "Summit Business Centre", "Bhopal", "COMMERCIAL_OFFICE", "6,000 sq. ft.", 45_000_000,
     "A larger commercial asset for demonstrating institutional-style property data.",
     "Commercial leasing and valuation uncertainty."),
]

# Synthetic REIT rows: invented names and values, labelled simulated (ADR-019).
REITS = [
    ("DEMO-REIT-A", "Demo Office REIT A", 400, 120_000 * INR, 131_200 * INR),
    ("DEMO-REIT-B", "Demo Retail REIT B", 250, 87_500 * INR, 84_750 * INR),
]


def _add(session: Session, model, pk: str, **values) -> bool:
    if session.get(model, pk) is not None:
        return False
    session.add(model(id=pk, **values))
    return True


def seed(session: Session, with_property: bool = False, with_showcase: bool = False) -> dict:
    created = {"users": 0, "reit_holdings": 0, "properties": 0}
    for key, name, email, role, username in USERS:
        created["users"] += _add(session, m.User, user_id(key), full_name=name, email=email,
                                 role=role, ledger_identity_ref=username)
    session.flush()
    for key, amount in OPENING_CASH:
        if session.scalar(sa.select(m.DemoCashEntry).filter_by(reference_key=f"seed:{key}")) is None:
            wallet.move(session, user_id(key), WalletEntryKind.DEMO_FUNDS, amount, f"seed:{key}")
    for ident, name, qty, cost, value in REITS:
        created["reit_holdings"] += _add(
            session, m.ReitHolding, sid(f"reit:aarav:{ident}"), investor_id=user_id("aarav"),
            reit_identifier=ident, reit_name=name, quantity=qty, purchase_value_minor=cost,
            illustrative_market_value_minor=value, data_source="TokANSH REIT simulator",
            is_simulated=True, observed_at=OBSERVED)
    if with_property:
        pid = sid("property:techpark-one")
        if _add(session, m.Property, pid, property_name="TechPark One", property_type="COMMERCIAL_OFFICE",
                description="Synthetic demonstration property.", address="Demo Address, Whitefield",
                city="Bengaluru", country="India", illustrative_valuation_minor=TECHPARK_VALUATION,
                proposed_supply=TECHPARK_SUPPLY, proposed_issue_price_minor=TECHPARK_UNIT_VALUE,
                issuer_id=user_id("meera"), approval_status=PropertyStatus.DRAFT, is_synthetic=True):
            created["properties"] += 1
            session.flush()
            for dtype, name in [(DocumentType.TITLE_DEED, "Title deed (synthetic)"),
                                (DocumentType.VALUATION_REPORT, "Valuation report (synthetic)"),
                                (DocumentType.LEASE_AGREEMENT, "Lease agreement (synthetic)")]:
                session.add(m.PropertyDocument(property_id=pid, document_type=dtype, document_name=name,
                                               document_reference=f"demo://techpark-one/{dtype.value.lower()}"))
            for purpose in (ValuationPurpose.ILLUSTRATIVE_MARKET, ValuationPurpose.COLLATERAL):
                session.add(m.PropertyValuation(
                    property_id=pid, purpose=purpose, property_value_minor=TECHPARK_VALUATION,
                    unit_value_minor=TECHPARK_UNIT_VALUE, valuation_source="TokANSH valuation simulator",
                    is_simulated=True, observed_at=OBSERVED))
    if with_showcase:
        session.flush()
        for symbol, name, city, ptype, size, value_inr, desc, risk in SHOWCASE:
            pid, valuation = sid(f"property:showcase:{symbol}"), value_inr * INR
            existing = session.get(m.Property, pid)
            if existing is not None and existing.size_description is None:  # rows seeded before 0007
                existing.size_description, existing.risk_profile, existing.description = size, risk, desc
            if not _add(session, m.Property, pid, property_name=name, property_type=ptype,
                        description=desc, size_description=size, risk_profile=risk,
                        address=f"Demo address, {city}", city=city.split(", ")[-1], country="India",
                        illustrative_valuation_minor=valuation, proposed_supply=valuation // SHOWCASE_PRICE,
                        proposed_issue_price_minor=SHOWCASE_PRICE, issuer_id=user_id("meera"),
                        approval_status=PropertyStatus.SUBMITTED, friendly_symbol=symbol, is_synthetic=True):
                continue
            created["properties"] += 1
            session.flush()
            for dtype, label in [(DocumentType.TITLE_DEED, "Title deed (synthetic)"),
                                 (DocumentType.VALUATION_REPORT, "Valuation report (synthetic)")]:
                session.add(m.PropertyDocument(property_id=pid, document_type=dtype, document_name=label,
                                               document_reference=f"demo://showcase/{symbol.lower()}/{dtype.value.lower()}"))
            for purpose in (ValuationPurpose.ILLUSTRATIVE_MARKET, ValuationPurpose.COLLATERAL):
                session.add(m.PropertyValuation(
                    property_id=pid, purpose=purpose, property_value_minor=valuation, unit_value_minor=SHOWCASE_PRICE,
                    valuation_source="TokANSH valuation simulator", is_simulated=True, observed_at=OBSERVED))
    session.commit()
    return created


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--with-property", action="store_true", help="also create TechPark One as a DRAFT property")
    parser.add_argument("--with-showcase", action="store_true",
                        help="also create the 8 showcase properties as SUBMITTED (awaiting review)")
    args = parser.parse_args()
    engine = init_engine()
    with Session(engine) as session:
        print("seeded:", seed(session, with_property=args.with_property, with_showcase=args.with_showcase))


if __name__ == "__main__":
    main()

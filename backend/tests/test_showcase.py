"""Showcase catalogue adopted from main: seeded as application records only, then taken
through the normal API (approval -> DRUNIX registration -> issuance -> purchase)."""
from sqlalchemy.orm import Session

from scripts.seed_demo import SHOWCASE, seed
from tests.conftest import Actor
from tests.test_api_demo_flow import P, data


def _seed_showcase(api):
    with Session(api.app.state.engine) as s:
        first = seed(s, with_showcase=True)
    with Session(api.app.state.engine) as s:
        again = seed(s, with_showcase=True)
    return first, again


def test_showcase_is_seeded_as_application_records_only(api, people, ledger):
    first, again = _seed_showcase(api)
    assert first["properties"] == 8 and again["properties"] == 0  # idempotent
    props = {p["ansh_symbol"]: p for p in data(people["meera"].get(f"{P}/properties", page_size=50))["items"]}
    assert {f"ANSH-{s[0]}" for s in SHOWCASE} <= set(props)
    oak = props["ANSH-OAK"]
    assert oak["approval_status"] == "SUBMITTED" and oak["ledger"]["registered"] is False and oak["issuance"] is None
    assert oak["issue_price"] == "1000.00" and oak["proposed_supply"] == 6000 and oak["is_synthetic"] is True
    assert not ledger.calls  # nothing was written to the ledger by seeding


def test_showcase_property_goes_through_the_normal_lifecycle(api, people, ledger):
    _seed_showcase(api)
    meera, rohan = people["meera"], Actor(api, "rohan")
    oak = next(p for p in data(meera.get(f"{P}/properties", page_size=50))["items"] if p["ansh_symbol"] == "ANSH-OAK")
    approved = data(meera.post(f"{P}/properties/{oak['id']}/approve", {}), 200)
    assert approved["ledger"]["registered"] is True and approved["approved_supply"] == 6000
    iss = data(meera.post(f"{P}/ansh/issuances", {"property_id": oak["id"], "quantity": 6000}), 201)
    listing = data(meera.post(f"{P}/marketplace/listings", {"issuance_id": iss["id"], "quantity": 600}), 201)
    order = data(rohan.post(f"{P}/marketplace/orders", {"listing_id": listing["id"], "quantity": 100}), 201)
    assert order["total_amount"] == "100000.00"
    done = data(rohan.post(f"{P}/payments/simulate", {"order_id": order["id"], "simulated_outcome": "SUCCESS"}), 200)
    assert done["status"] == "COMPLETED" and done["ansh_symbol"] == "ANSH-OAK"
    assert data(rohan.get(f"{P}/wallet"))["balance"] == "4900000.00"  # Rs 50 lakh opening demo cash - Rs 1 lakh


def test_property_metadata_and_holdings_history(api, people, ledger):
    _seed_showcase(api)
    meera, rohan = people["meera"], Actor(api, "rohan")
    props = {p["ansh_symbol"]: p for p in data(meera.get(f"{P}/properties", page_size=50))["items"]}
    oak = props["ANSH-OAK"]
    assert oak["size_description"] == "2,400 sq. ft." and oak["risk_profile"].startswith("Vacant land")
    meera.post(f"{P}/properties/{oak['id']}/approve", {})
    iss = data(meera.post(f"{P}/ansh/issuances", {"property_id": oak["id"], "quantity": 6000}), 201)
    listing = data(meera.post(f"{P}/marketplace/listings", {"issuance_id": iss["id"], "quantity": 600}), 201)
    assert listing["property"]["size_description"] == "2,400 sq. ft."
    for qty in (100, 50):
        order = data(rohan.post(f"{P}/marketplace/orders", {"listing_id": listing["id"], "quantity": qty}), 201)
        rohan.post(f"{P}/payments/simulate", {"order_id": order["id"], "simulated_outcome": "SUCCESS"})
    order = data(rohan.post(f"{P}/marketplace/orders", {"listing_id": listing["id"], "quantity": 25}), 201)
    rohan.post(f"{P}/payments/simulate", {"order_id": order["id"], "simulated_outcome": "FAILED"})  # no ledger op
    h = data(rohan.get(f"{P}/portfolios/{rohan.id}/history"))
    assert [p["owned_units"] for p in h["points"]] == [100, 150]
    assert [p["cost_basis"] for p in h["points"]] == ["100000.00", "150000.00"]
    assert h["points"][-1]["illustrative_value"] == "150000.00" and h["valuation_is_simulated"] is True
    assert all(p["transaction_id"].startswith("TEST-ONLY-") for p in h["points"])
    holding = data(rohan.get(f"{P}/portfolios/{rohan.id}"))["ansh"][0]
    assert holding["property_type"] == "RESIDENTIAL_PLOT" and holding["city"] == "Pune"
    assert rohan.get(f"{P}/portfolios/{people['aarav'].id}/history").status_code == 403  # own history only

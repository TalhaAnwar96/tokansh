"""main's API contract (Kamlesh's frontend) served by this backend; validated with main's own parsers."""
from tests.contract.frontend import parse, requires_node

V1 = "/api/v1"
pytestmark = requires_node


def login(client, username):
    r = client.post(f"{V1}/auth/login", json={"username": username, "password": "x"})
    assert r.status_code == 200, r.json()
    return r.json()["data"]


def test_login_me_logout_in_main_shape(api):
    meera = login(api, "meera")
    session = parse("auth", "parseAuthSession", meera)
    assert session["role"] == "INVESTOR" and session["user_id"] == "00000000-0000-4000-8000-000000000006"
    bank = parse("auth", "parseAuthSession", login(api, "axim-bank"))
    assert bank["role"] == "LENDER" and bank["organization_id"] == "axim-bank"
    auth = {"Authorization": "Bearer " + meera["access_token"]}
    me = api.get(f"{V1}/auth/me", headers=auth).json()["data"]
    parse("auth", "parseAuthSession", me, meera["access_token"])
    assert api.post(f"{V1}/auth/logout", headers=auth).json()["data"] == {"logged_out": True}
    assert api.get(f"{V1}/auth/me", headers=auth).status_code == 401
    for name in ("admin", "recipient", "nobody"):
        assert api.post(f"{V1}/auth/login", json={"username": name, "password": "x"}).status_code == 401
    assert api.post(f"{V1}/auth/login", json={"username": "meera", "password": "x", "extra": 1}).status_code == 422


def test_system_status_in_main_shape(api):
    data = api.get(f"{V1}/system/status").json()["data"]
    status = parse("systemStatus", "parseSystemStatus", data)
    assert {c["name"] for c in status["components"]} >= {"FastAPI", "Go gateway"}


# ---------------------------------------------------------------- properties and issuance

MEERA_ID = "00000000-0000-4000-8000-000000000006"
OAK = {"name": "Silver Oak Residential Plot", "location": "Wagholi, Pune", "category": "Residential plot",
       "valuation": "6000000", "proposed_supply": 6000, "currency": "INR", "size": "2,400 sq. ft.",
       "risk_profile": "Vacant land; no rental income assumption."}


class Client:
    """Signed-in caller of main's API with a fresh Idempotency-Key per write."""

    def __init__(self, api, username):
        self.api, self.session = api, login(api, username)
        self.auth = {"Authorization": "Bearer " + self.session["access_token"]}
        self.n = 0

    def get(self, path, **params):
        return self.api.get(V1 + path, headers=self.auth, params=params)

    def post(self, path, body=None, key=None):
        self.n += 1
        return self.api.post(V1 + path, json=body or {}, headers={**self.auth, "Idempotency-Key": key or f"k{self.n}"})


def register(api, property_id):
    """The operator step (scripts/register_property.py) against the test-only ledger."""
    from sqlalchemy.orm import Session
    from app.db import models as m
    from app.db.enums import PropertyStatus, UserRole
    from app.modules.properties import approve_and_register
    with Session(api.app.state.engine) as db:
        prop = db.get(m.Property, property_id)
        prop.approval_status = PropertyStatus.SUBMITTED
        db.commit()
        admin = db.query(m.User).filter_by(role=UserRole.ADMIN).first()
        return approve_and_register(db, api.app.state.ledger, api.app.state.settings, prop, admin).status.value


def issued_property(api, owner="meera", body=OAK):
    c = Client(api, owner)
    prop = c.post("/properties", body).json()["data"]
    assert register(api, prop["id"]) == "COMMITTED"
    r = c.post("/ansh/issuances", {"property_id": prop["id"], "quantity": prop["proposed_supply"],
                                   "issue_price_minor": "100000", "currency": "INR"})
    assert r.status_code == 200, r.json()
    return c, prop, r.json()["data"]


def test_property_create_list_and_registration(api, ledger):
    meera = Client(api, "meera")
    r = meera.post("/properties", OAK, key="p1")
    assert r.status_code == 201
    prop = parse("properties", "parseProperty", r.json()["data"])
    assert prop["issuer_id"] == MEERA_ID and prop["ansh_symbol"] == "ANSH-OAK" and prop["unit_price"] == "1000.00"
    assert prop["ledger_registration_status"] == "NOT_REGISTERED" and prop["approved_supply"] == 0
    assert meera.post("/properties", OAK, key="p1").json()["data"]["id"] == prop["id"]  # replay, not a duplicate
    page = parse("properties", "parsePropertyPage", meera.get("/properties").json()["data"])
    assert [p["id"] for p in page] == [prop["id"]]
    assert register(api, prop["id"]) == "COMMITTED"
    reg = parse("properties", "parseProperty", meera.get(f"/properties/{prop['id']}").json()["data"])
    assert reg["ledger_registration_status"] == "REGISTERED" and reg["approved_supply"] == 6000
    assert reg["ledger_transaction_id"].startswith("TEST-ONLY-")
    state = meera.get(f"/properties/{prop['id']}/issuance-state").json()["data"]
    parse("properties", "parsePropertyIssuanceState", state, prop["id"])
    assert (state["issued_supply"], state["remaining_supply"]) == (0, 6000)
    assert Client(api, "aarav").get(f"/properties/{prop['id']}/issuance-state").status_code == 403


def test_issuance_full_supply_with_commit_evidence(api, ledger):
    meera, prop, result = issued_property(api)
    issuance = parse("properties", "parseIssuance", result)
    assert issuance["state"] == "COMMITTED_VALID" and issuance["ownership_confirmed"] is True
    assert issuance["commit"]["successful"] is True and issuance["commit"]["transaction_id"] == issuance["transaction_id"]
    assert ledger.balance(prop["id"], MEERA_ID) == (6000, 0)
    status = meera.get(f"/ansh/issuances/{issuance['operation_id']}/status").json()["data"]
    assert parse("properties", "parseIssuance", status, issuance["operation_id"])["state"] == "COMMITTED_VALID"
    again = meera.post(f"/ansh/issuances/{issuance['operation_id']}/reconcile").json()["data"]
    assert again["state"] == "COMMITTED_VALID"  # reconcile of a final outcome just reports it
    state = meera.get(f"/properties/{prop['id']}/issuance-state").json()["data"]
    assert (state["issued_supply"], state["remaining_supply"], state["state"]) == (6000, 0, "ISSUED")


def test_issuance_rules(api, ledger):
    meera = Client(api, "meera")
    prop = meera.post("/properties", OAK).json()["data"]
    body = {"property_id": prop["id"], "quantity": 6000, "issue_price_minor": "100000", "currency": "INR"}
    assert meera.post("/ansh/issuances", body).json()["error"]["code"] == "PROPERTY_NOT_APPROVED"
    register(api, prop["id"])
    assert Client(api, "aarav").post("/ansh/issuances", body).status_code == 403  # not the issuer
    r = meera.post("/ansh/issuances", {**body, "quantity": 5999})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INCONSISTENT_ISSUANCE_ECONOMICS"
    ledger.next_outcome["issuance"] = "SUBMIT_UNKNOWN"
    r = meera.post("/ansh/issuances", body)
    assert r.status_code == 202
    pending = parse("properties", "parseIssuance", r.json()["data"])
    assert pending["state"] == "UNKNOWN" and pending["ownership_confirmed"] is False
    still = meera.post(f"/ansh/issuances/{pending['operation_id']}/reconcile").json()["data"]
    assert parse("properties", "parseIssuance", still)["state"] == "UNKNOWN"  # DRUNIX cannot tell yet
    ledger.hide_status = False  # the commit status becomes readable
    done = meera.post(f"/ansh/issuances/{pending['operation_id']}/reconcile").json()["data"]
    assert parse("properties", "parseIssuance", done)["state"] == "COMMITTED_VALID"
    assert len([c for c in ledger.calls if c == ("submit", "issuance")]) == 1  # reconciled, never resubmitted


# ---------------------------------------------------------------- transfers and balances

AARAV_ID = "00000000-0000-4000-8000-000000000003"
RECIPIENT_ID = "00000000-0000-4000-8000-000000000005"


def transfer_body(prop_id, frm, to, qty, kind="TRANSFER", outcome="SUCCESS"):
    return {"asset_id": prop_id, "from_user_id": frm, "to_user_id": to, "quantity": qty, "kind": kind,
            "payment_outcome": outcome}


def test_acquisition_transfer_balance_and_failed_payment(api, ledger):
    ledger.hex_tx = True  # main's UI accepts only 64-hex transaction ids
    _meera, prop, _ = issued_property(api)
    aarav = Client(api, "aarav")
    buy = transfer_body(prop["id"], MEERA_ID, AARAV_ID, 500, "ACQUISITION")
    r = aarav.post("/ansh/transfers", buy)
    assert r.status_code == 200, r.json()
    done = parse("transfers", "parseTransfer", r.json()["data"], buy)
    assert done["state"] == "COMMITTED_VALID" and done["payment"]["status"] == "SUCCESS" and done["ownership_confirmed"]
    bal = parse("transfers", "parseBalance", aarav.get(f"/ansh/balances/{prop['id']}/{AARAV_ID}").json()["data"],
                prop["id"], AARAV_ID)
    assert bal["quantity"] == 500
    assert aarav.get(f"/ansh/balances/{prop['id']}/{MEERA_ID}").status_code == 403  # only your own balance
    send = transfer_body(prop["id"], AARAV_ID, RECIPIENT_ID, 100)
    sent = parse("transfers", "parseTransfer", aarav.post("/ansh/transfers", send).json()["data"], send)
    assert sent["state"] == "COMMITTED_VALID" and ledger.balance(prop["id"], AARAV_ID) == (400, 0)
    status = aarav.get(f"/ansh/transfers/{sent['operation_id']}/status").json()["data"]
    assert parse("transfers", "parseTransfer", status, send, sent["operation_id"])["state"] == "COMMITTED_VALID"
    failed = transfer_body(prop["id"], AARAV_ID, RECIPIENT_ID, 50, outcome="FAILED")
    before = list(ledger.calls)
    res = parse("transfers", "parseTransfer", aarav.post("/ansh/transfers", failed).json()["data"], failed)
    assert res["state"] == "PAYMENT_FAILED" and res["transaction_id"] is None and ledger.calls == before  # no ledger call


def test_transfer_rules(api, ledger):
    ledger.hex_tx = True
    _meera, prop, _ = issued_property(api)
    aarav = Client(api, "aarav")
    too_many = transfer_body(prop["id"], MEERA_ID, AARAV_ID, 6001, "ACQUISITION")
    r = aarav.post("/ansh/transfers", too_many)
    assert r.status_code == 409 and r.json()["error"]["code"] == "INSUFFICIENT_BALANCE"
    not_mine = transfer_body(prop["id"], MEERA_ID, RECIPIENT_ID, 1)
    assert aarav.post("/ansh/transfers", not_mine).status_code == 403
    wrong_seller = transfer_body(prop["id"], RECIPIENT_ID, AARAV_ID, 1, "ACQUISITION")
    assert aarav.post("/ansh/transfers", wrong_seller).json()["error"]["code"] == "INVALID_SELLER"
    ledger.next_outcome["transfer"] = "SUBMIT_UNKNOWN"
    buy = transfer_body(prop["id"], MEERA_ID, AARAV_ID, 10, "ACQUISITION")
    r = aarav.post("/ansh/transfers", buy)
    pending = parse("transfers", "parseTransfer", r.json()["data"], buy)
    assert r.status_code == 202 and pending["state"] == "UNKNOWN"
    ledger.hide_status = False
    done = aarav.post(f"/ansh/transfers/{pending['operation_id']}/reconcile").json()["data"]
    assert parse("transfers", "parseTransfer", done, buy)["state"] == "COMMITTED_VALID"
    assert len([c for c in ledger.calls if c == ("submit", "transfer")]) == 1  # never resubmitted


# ---------------------------------------------------------------- marketplace and wallet

def fund(client, minor):
    r = client.post("/demo-wallet/fund", {"amount_minor": str(minor)})
    assert r.status_code == 200, r.json()
    return parse("demoFinance", "parseEntry", r.json()["data"])


def test_offering_purchase_settles_after_commit(api, ledger):
    ledger.hex_tx = True
    meera, prop, _ = issued_property(api)
    r = meera.post("/marketplace/offerings", {"property_id": prop["id"], "quantity": 1000})
    assert r.status_code == 201, r.json()
    offer = parse("marketplace", "parseOffering", r.json()["data"])
    assert offer["sale_type"] == "PRIMARY" and offer["available_quantity"] == 1000 and offer["price_minor"] == "100000"
    assert meera.post("/marketplace/offerings", {"property_id": prop["id"], "quantity": 1}).json()["error"]["code"] \
        == "ACTIVE_OFFERING_EXISTS"
    rohan = Client(api, "rohan")  # seeded with Rs 50 lakh of simulated cash
    listed = parse("marketplace", "parseOfferings", rohan.get("/marketplace/offerings").json()["data"])
    assert [o["id"] for o in listed] == [offer["id"]]
    r = rohan.post("/marketplace/purchases", {"offering_id": offer["id"], "quantity": 100})
    assert r.status_code == 200, r.json()
    bought = parse("marketplace", "parsePurchase", r.json()["data"])
    assert bought["state"] == "SETTLED" and bought["total_amount_minor"] == "10000000" and bought["transaction_id"]
    wallet = parse("marketplace", "parseWalletBalance", rohan.get("/demo-wallet").json()["data"],
                   "00000000-0000-4000-8000-000000000007")
    assert wallet["balance_minor"] == "490000000" and wallet["reserved_minor"] == "0"
    kinds = [parse("demoFinance", "parseEntry", e)["kind"] for e in rohan.get("/demo-wallet/activity").json()["data"]]
    assert kinds[0] == "PURCHASE_DEBIT"
    meera_kinds = [e["kind"] for e in meera.get("/demo-wallet/activity").json()["data"]]
    assert meera_kinds == ["SALE_PROCEEDS"]
    after = parse("marketplace", "parseOffering", meera.get(f"/marketplace/offerings/{offer['id']}").json()["data"])
    assert (after["sold_quantity"], after["available_quantity"]) == (100, 900)
    assert ledger.balance(prop["id"], "00000000-0000-4000-8000-000000000007") == (100, 0)
    closed = meera.post(f"/marketplace/offerings/{offer['id']}/close").json()["data"]
    assert parse("marketplace", "parseOffering", closed)["status"] == "CLOSED"


def test_purchase_holds_cash_until_the_outcome_is_known(api, ledger):
    ledger.hex_tx = True
    meera, prop, _ = issued_property(api)
    offer = meera.post("/marketplace/offerings", {"property_id": prop["id"], "quantity": 1000}).json()["data"]
    rohan = Client(api, "rohan")
    rohan.post("/demo-wallet/withdraw", {"amount_minor": "499000000"})  # leave Rs 10,000: 10 ANSH at Rs 1,000
    assert rohan.post("/marketplace/purchases", {"offering_id": offer["id"], "quantity": 11}).json()["error"]["code"] \
        == "INSUFFICIENT_AVAILABLE_CASH"
    ledger.next_outcome["transfer"] = "SUBMIT_UNKNOWN"
    r = rohan.post("/marketplace/purchases", {"offering_id": offer["id"], "quantity": 10})
    pending = parse("marketplace", "parsePurchase", r.json()["data"])
    assert r.status_code == 202 and pending["state"] == "UNKNOWN"
    held = rohan.get("/demo-wallet").json()["data"]
    assert (held["reserved_minor"], held["available_minor"]) == ("1000000", "0")
    assert rohan.post("/demo-wallet/withdraw", {"amount_minor": "1"}).json()["error"]["code"] \
        == "INSUFFICIENT_AVAILABLE_CASH"  # held for the unresolved purchase
    ledger.hide_status = False
    done = rohan.post(f"/marketplace/purchases/{pending['operation_id']}/reconcile").json()["data"]
    assert parse("marketplace", "parsePurchase", done)["state"] == "SETTLED"
    assert rohan.get("/demo-wallet").json()["data"]["balance_minor"] == "0"
    again = rohan.get(f"/marketplace/purchases/{pending['operation_id']}").json()["data"]
    assert again["state"] == "SETTLED" and [e["kind"] for e in rohan.get("/demo-wallet/activity").json()["data"]].count(
        "PURCHASE_DEBIT") == 1  # settled exactly once


def test_secondary_sale_and_wallet_actions(api, ledger):
    ledger.hex_tx = True
    meera, prop, _ = issued_property(api)
    offer = meera.post("/marketplace/offerings", {"property_id": prop["id"], "quantity": 1000}).json()["data"]
    rohan = Client(api, "rohan")
    rohan.post("/marketplace/purchases", {"offering_id": offer["id"], "quantity": 200})
    resale = rohan.post("/marketplace/offerings", {"property_id": prop["id"], "quantity": 150, "price_minor": "120000"})
    second = parse("marketplace", "parseOffering", resale.json()["data"])
    assert second["sale_type"] == "SECONDARY" and second["seller_name"] == "Rohan"
    r = rohan.post("/ansh/transfers", transfer_body(prop["id"], "00000000-0000-4000-8000-000000000007", RECIPIENT_ID, 51))
    assert r.json()["error"]["code"] == "INSUFFICIENT_BALANCE"  # 150 of 200 are on offer
    priya = Client(api, "priya")
    rp = priya.post("/marketplace/purchases", {"offering_id": second["id"], "quantity": 50})
    assert rp.status_code == 200, rp.json()
    bought = parse("marketplace", "parsePurchase", rp.json()["data"])
    assert bought["state"] == "SETTLED" and bought["seller_id"] == "00000000-0000-4000-8000-000000000007"
    assert ledger.balance(prop["id"], "00000000-0000-4000-8000-000000000007") == (150, 0)
    entry = fund(priya, 12345)
    assert entry["kind"] == "DEMO_FUNDS" and entry["amount_minor"] == "12345"
    replay = priya.post("/demo-wallet/fund", {"amount_minor": "12345"}, key="same")
    assert priya.post("/demo-wallet/fund", {"amount_minor": "12345"}, key="same").json()["data"] == replay.json()["data"]
    assert Client(api, "axim-bank").get("/demo-wallet").status_code == 403


# ---------------------------------------------------------------- portfolio

def test_portfolio_reads_drunix_and_reservations(api, ledger):
    ledger.hex_tx = True
    meera, prop, _ = issued_property(api)
    draft = meera.post("/properties", {**OAK, "name": "Green Acres Farmland", "valuation": "8500000",
                                       "proposed_supply": 8500}).json()["data"]  # not registered: not an asset yet
    offer = meera.post("/marketplace/offerings", {"property_id": prop["id"], "quantity": 1000}).json()["data"]
    rohan = Client(api, "rohan")
    rohan.post("/marketplace/purchases", {"offering_id": offer["id"], "quantity": 300})
    rohan.post("/marketplace/offerings", {"property_id": prop["id"], "quantity": 100})
    pf = parse("properties", "parsePortfolio", rohan.get("/portfolio").json()["data"], rohan.session["user_id"])
    assert [i["property_id"] for i in pf["items"]] == [prop["id"]] and draft["id"] not in str(pf)
    item = pf["items"][0]
    assert (item["owned_units"], item["offering_committed_units"], item["transferable_units"]) == (300, 100, 200)
    assert item["issuance_status"] == "ISSUED" and item["ansh_symbol"] == "ANSH-OAK"
    assert pf["aggregate"] == {"status": "COMPLETE", "observed_property_count": 1,
                               "total_indicative_value_minor": "30000000", "valuation_basis": "INITIAL_ISSUE_PRICE"}
    ledger.available = False  # DRUNIX down: reported as unavailable, never guessed
    down = parse("properties", "parsePortfolio", rohan.get("/portfolio").json()["data"], rohan.session["user_id"])
    assert down["aggregate"]["status"] == "UNAVAILABLE" and down["items"][0]["owned_units"] is None
    assert Client(api, "axim-bank").get("/portfolio").status_code == 403


# ---------------------------------------------------------------- financing

def test_financing_lifecycle_with_reservation(api, ledger):
    ledger.hex_tx = True
    meera, prop, _ = issued_property(api)
    offer = meera.post("/marketplace/offerings", {"property_id": prop["id"], "quantity": 1000}).json()["data"]
    rohan, bank = Client(api, "rohan"), Client(api, "axim-bank")
    rohan.post("/marketplace/purchases", {"offering_id": offer["id"], "quantity": 300})
    assert parse("demoFinance", "parseLenders", rohan.get("/financing/lenders").json()["data"])[0]["id"] == "axim-bank"
    elig = parse("financing", "parseEligibility", rohan.get(f"/financing/eligibility/{prop['id']}").json()["data"],
                 prop["id"], rohan.session["user_id"])
    assert (elig["owned"], elig["eligible_simulated"]) == (300, 300)
    body = {"property_id": prop["id"], "quantity": 200, "unit_value_minor": "100000", "ltv_percent": 60,
            "annual_rate_bps": 1000, "term_months": 12}
    r = rohan.post("/financing/applications", body)
    assert r.status_code == 201, r.json()
    loan = parse("financing", "parseLoan", r.json()["data"])
    assert (loan["state"], loan["principal_minor"], loan["repayment_minor"]) == ("APPLIED", "12000000", "13200000")
    assert rohan.post("/financing/applications", {**body, "quantity": 301}).json()["error"]["code"] == "INSUFFICIENT_COLLATERAL"
    assert Client(api, "real-finance").post(f"/financing/applications/{loan['id']}/assess").status_code == 403
    for action, state in (("assess", "ASSESSED"), ("approve", "APPROVED")):
        loan = parse("financing", "parseLoan", bank.post(f"/financing/applications/{loan['id']}/{action}").json()["data"])
        assert loan["state"] == state
    assert loan["reservation_active"] is True
    send = transfer_body(prop["id"], rohan.session["user_id"], RECIPIENT_ID, 101)
    assert rohan.post("/ansh/transfers", send).json()["error"]["code"] == "INSUFFICIENT_BALANCE"  # 200 reserved
    item = rohan.get("/portfolio").json()["data"]["items"][0]
    assert (item["pledged_units"], item["transferable_units"]) == (200, 100)
    assert bank.post(f"/financing/applications/{loan['id']}/release").json()["error"]["code"] == "INVALID_FINANCING_STATE"
    loan = parse("financing", "parseLoan", bank.post(f"/financing/applications/{loan['id']}/disburse").json()["data"])
    assert loan["state"] == "DISBURSED" and loan["amount_due_minor"] == "13200000"
    entries = rohan.get("/demo-wallet/activity").json()["data"]
    assert parse("demoFinance", "parseEntry", entries[0])["kind"] == "DISBURSEMENT" and entries[0]["loan_id"] == loan["id"]
    loan = parse("financing", "parseLoan", rohan.post(f"/financing/applications/{loan['id']}/repay").json()["data"])
    assert loan["state"] == "REPAID" and loan["reservation_active"] is True  # held until the lender releases
    loan = parse("financing", "parseLoan", bank.post(f"/financing/applications/{loan['id']}/release").json()["data"])
    assert loan["state"] == "RELEASED" and loan["reservation_active"] is False
    assert [l["id"] for l in bank.get("/financing/applications").json()["data"]] == [loan["id"]]
    assert Client(api, "real-finance").get("/financing/applications").json()["data"] == []
    assert parse("transfers", "parseTransfer", rohan.post("/ansh/transfers", send).json()["data"], send)["state"] \
        == "COMMITTED_VALID"  # released units move again


def test_replays_report_the_current_state_as_on_main(api, ledger):
    """main's API answers a repeated request with the original operation's current state."""
    ledger.hex_tx = True
    _meera, prop, _ = issued_property(api)
    rohan, bank = Client(api, "rohan"), Client(api, "axim-bank")
    rohan.post("/marketplace/purchases", {"offering_id": _meera.post(
        "/marketplace/offerings", {"property_id": prop["id"], "quantity": 1000}).json()["data"]["id"], "quantity": 10})
    body = {"property_id": prop["id"], "quantity": 1, "unit_value_minor": "100000", "ltv_percent": 60,
            "annual_rate_bps": 1000, "term_months": 12}
    first = rohan.post("/financing/applications", body, key="loan-1").json()["data"]
    bank.post(f"/financing/applications/{first['id']}/assess")
    again = rohan.post("/financing/applications", body, key="loan-1").json()
    assert again["data"]["id"] == first["id"] and again["data"]["state"] == "ASSESSED"  # current, not stored
    assert again["meta"]["idempotent_replay"] is True
    assert len(rohan.get("/financing/applications").json()["data"]) == 1  # no second application
    ledger.next_outcome["transfer"] = "SUBMIT_UNKNOWN"
    send = transfer_body(prop["id"], rohan.session["user_id"], RECIPIENT_ID, 1)
    assert rohan.post("/ansh/transfers", send, key="t-1").json()["data"]["state"] == "UNKNOWN"
    ledger.hide_status = False
    pending = rohan.post("/ansh/transfers", send, key="t-1").json()["data"]
    assert pending["state"] == "UNKNOWN"  # a replay reads; it never resubmits or reconciles by itself
    rohan.post(f"/ansh/transfers/{pending['operation_id']}/reconcile")
    assert rohan.post("/ansh/transfers", send, key="t-1").json()["data"]["state"] == "COMMITTED_VALID"
    assert len([c for c in ledger.calls if c == ("submit", "transfer")]) == 2  # the purchase + this one, once


def run_operator_script(api, ledger, monkeypatch, property_id):
    """scripts/register_property.py main() wired to the test database and the TEST-ONLY ledger."""
    import sys
    import scripts.register_property as script
    monkeypatch.setattr(script, "GatewayLedgerClient", lambda settings: ledger)
    monkeypatch.setattr(script, "init_engine", lambda url: api.app.state.engine)
    monkeypatch.setattr(sys, "argv", ["register_property", property_id])
    return script.main()


def test_operator_script_resumes_after_a_failed_or_unknown_registration(api, ledger, monkeypatch):
    meera = Client(api, "meera")
    prop = meera.post("/properties", OAK).json()["data"]
    ledger.available = False  # first run: gateway down, approved off-chain but not registered
    assert run_operator_script(api, ledger, monkeypatch, prop["id"]) == 1
    assert meera.get(f"/properties/{prop['id']}").json()["data"]["ledger_registration_status"] == "NOT_REGISTERED"
    ledger.available = True
    ledger.next_outcome["registration"] = "SUBMIT_UNKNOWN"  # second run: submitted, outcome unknown
    assert run_operator_script(api, ledger, monkeypatch, prop["id"]) == 1
    submitted = len(ledger.submitted)
    assert run_operator_script(api, ledger, monkeypatch, prop["id"]) == 1  # still unknown: kept, not resubmitted
    ledger.hide_status = False  # DRUNIX answers the commit-status query again
    # next run: the unknown outcome is read back from DRUNIX, never resubmitted
    assert run_operator_script(api, ledger, monkeypatch, prop["id"]) == 0
    assert len(ledger.submitted) == submitted
    assert meera.get(f"/properties/{prop['id']}").json()["data"]["ledger_registration_status"] == "REGISTERED"
    assert run_operator_script(api, ledger, monkeypatch, prop["id"]) == 0  # already registered: no-op

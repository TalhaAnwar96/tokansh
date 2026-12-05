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

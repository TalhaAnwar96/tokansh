"""Take the seeded showcase catalogue through the real TokANSH API (adopted from main's seed_showcase.py).

    python -m scripts.provision_showcase                      # dry run: print the plan only
    python -m scripts.provision_showcase --apply --allow-live-writes

With --apply, every step is an ordinary API call: approval (which registers the property on
DRUNIX), one-time full-supply issuance, a primary listing, and investor purchases paid from
simulated demo cash (each a DRUNIX TransferANSH). Nothing ledger-shaped is written directly.
Idempotency keys are deterministic, so a re-run replays completed steps instead of repeating
them. Any step that does not commit stops the run: reconcile it in the app before retrying.

Requires the API to be running with a DRUNIX gateway, and the showcase seeded first:
    python -m scripts.seed_demo --with-showcase
"""
import argparse
import json
import sys
import urllib.error
import urllib.request

# Synthetic holdings per symbol (from main's showcase), in ANSH.
ALLOCATIONS = {
    "OAK": {"aarav": 150, "priya": 100}, "GREEN": {"rohan": 1000, "priya": 500},
    "NEST": {"aarav": 250, "rohan": 750}, "CORNER": {"priya": 550},
    "HILL": {"aarav": 100, "vikram": 300}, "METRO": {"aarav": 200, "rohan": 800},
    "PALM": {"neha": 350}, "SUMMIT": {"aarav": 100, "arjun": 900},
}
OPEN_OFFERING = 1000  # ANSH left on each listing for live demo purchases


class Api:
    def __init__(self, base: str, username: str):
        self.base = base.rstrip("/") + "/api/core/v1"
        self.token = None
        self.token = self.call("POST", "/auth/login", {"username": username, "password": "showcase"})["access_token"]

    def call(self, method: str, path: str, body: dict | None = None, key: str | None = None, ok=(200, 201)):
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if key:
            headers["Idempotency-Key"] = key
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                status, payload = r.status, json.load(r)
        except urllib.error.HTTPError as e:
            status, payload = e.code, json.loads(e.read() or b"{}")
        except urllib.error.URLError as e:
            raise SystemExit(f"STOP: the TokANSH API at {self.base} is unreachable ({e.reason}).") from None
        if status not in ok:
            err = payload.get("error", {})
            raise SystemExit(f"STOP {method} {path}: HTTP {status} {err.get('code')} {err.get('message')}. "
                             "Nothing further was attempted; reconcile in the app, then re-run.")
        return payload["data"]


def plan(props: dict) -> list[str]:
    steps = []
    for symbol, holders in ALLOCATIONS.items():
        p = props.get(symbol)
        if p is None:
            steps.append(f"ANSH-{symbol}: not seeded (run seed_demo --with-showcase)")
            continue
        listed = sum(holders.values()) + OPEN_OFFERING
        steps.append(f"ANSH-{symbol}: approve+register ({p['approval_status']}), issue {p['proposed_supply']:,}, "
                     f"list {listed:,}, buy " + ", ".join(f"{u} {q}" for u, q in holders.items()))
    return steps


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--allow-live-writes", action="store_true")
    args = ap.parse_args()
    meera = Api(args.api, "meera")
    props = {p["ansh_symbol"].removeprefix("ANSH-"): p
             for p in meera.call("GET", "/properties?page_size=100")["items"] if p["ansh_symbol"]}
    print("\n".join(plan(props)))
    if not (args.apply and args.allow_live_writes):
        print("\nDry run only. Add --apply --allow-live-writes to submit these operations to DRUNIX.")
        return
    buyers = {}
    for symbol, holders in ALLOCATIONS.items():
        p = props.get(symbol)
        if p is None:
            continue
        key = f"showcase:{symbol}"
        if p["approval_status"] in ("SUBMITTED", "UNDER_REVIEW"):
            p = meera.call("POST", f"/properties/{p['id']}/approve", {"notes": "Synthetic showcase evidence"}, key + ":approve")
        if not p["ledger"]["registered"]:
            raise SystemExit(f"STOP ANSH-{symbol}: DRUNIX registration has not committed; reconcile first.")
        iss = p.get("issuance")
        if not iss or iss["status"] != "CONFIRMED":
            iss = meera.call("POST", "/ansh/issuances", {"property_id": p["id"], "quantity": p["approved_supply"]},
                             key + ":issue")
        listing = meera.call("POST", "/marketplace/listings",
                             {"issuance_id": iss["id"], "quantity": sum(holders.values()) + OPEN_OFFERING}, key + ":list")
        for user, qty in holders.items():
            buyer = buyers.setdefault(user, Api(args.api, user))
            order = buyer.call("POST", "/marketplace/orders", {"listing_id": listing["id"], "quantity": qty},
                               f"{key}:{user}:order")
            if order["status"] == "PAYMENT_PENDING":
                order = buyer.call("POST", "/payments/simulate", {"order_id": order["id"], "simulated_outcome": "SUCCESS"},
                                   f"{key}:{user}:pay")
            tx = (order.get("transfer") or {}).get("ledger_transaction_id")
            print(f"ANSH-{symbol}: {user} {qty} ANSH {order['status']} tx {tx}")
    print("Showcase provisioned through the API.")


if __name__ == "__main__":
    sys.exit(main())

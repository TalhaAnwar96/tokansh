"""HTTP client for the private TokANSH Go gateway (gateway/, contract in gateway/TRANSACTIONS.md).

The gateway exposes one typed route per chaincode function: no arbitrary invocation.
This client never fabricates transaction ids, blocks or commit evidence. It passes on
what the gateway reports and maps failures conservatively:

* not configured, or the connection could not be opened  -> LedgerUnavailable (nothing sent)
* endorsement refused by a chaincode business rule      -> LedgerRejected
* any other failure while submitting or reading status  -> LedgerOutcomeUnknown (reconcile)

Security boundary (same as the gateway's own Python client): loopback literal URL
only, no proxies, no redirects, bearer secret on every call, operator capability
on writes, bounded response size.
"""
import hashlib
import json
import logging
import re
import time
from typing import Any

import httpx

from app.core.config import Settings
from app.ledger.port import (FUNCTIONS, CommitStatus, LedgerOutcomeUnknown, LedgerRejected, LedgerUnavailable)

log = logging.getLogger("tokansh.ledger")

LOOPBACK = re.compile(r"http://(?:127\.0\.0\.1|\[::1\]):([0-9]{1,5})/?")
# Any other gateway: scheme, a bare host name and an optional port only (no path, credentials or query).
NAMED = re.compile(r"(https?)://([a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?)(?::([0-9]{1,5}))?/?")
SECRET = re.compile(r"[0-9a-fA-F]{64}")
MAX_BODY = 2 << 20

# kind -> (prepare, submit, commit-status) routes under /v1/tokansh/
ROUTES = {
    "registration": ("property-registrations/prepare", "property-registrations/submit", "commit-status"),
    "issuance": ("issuances/prepare", "issuances/submit", "issuances/commit-status"),
    "transfer": ("transfers/prepare", "transfers/submit", "transfers/commit-status"),
}
# Gateway business codes (HTTP status, code) -> TokANSH API error code.
BUSINESS = {
    "INSUFFICIENT_BALANCE": "INSUFFICIENT_AVAILABLE_ANSH",
    "ISSUANCE_LIMIT_EXCEEDED": "ISSUANCE_LIMIT_EXCEEDED",
    "INITIAL_ISSUANCE_MUST_MATCH_APPROVED_SUPPLY": "INITIAL_ISSUANCE_MUST_MATCH_APPROVED_SUPPLY",
    "ISSUANCE_ALREADY_COMPLETED": "ISSUANCE_ALREADY_COMPLETED",
    "IDEMPOTENCY_CONFLICT": "IDEMPOTENCY_CONFLICT",
    "PROPERTY_NOT_FOUND": "PROPERTY_NOT_APPROVED",
    "PROPERTY_ALREADY_REGISTERED": "INVALID_OPERATION_STATE",
    "UNAUTHORIZED": "LEDGER_UNAUTHORIZED",
    "INVALID_REQUEST": "INVALID_REQUEST",
}


def canonical(command: dict) -> str:
    """Compact JSON in field order, as the gateway digests it (Go json.Marshal of the struct)."""
    return json.dumps(command, separators=(",", ":"))


def _unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate JSON field")
        out[k] = v
    return out


CONNECT_TIMEOUT = 3.0  # seconds to open a connection; the overall timeout still applies
READ_COOLDOWN = 15.0  # seconds reads fail fast after the gateway was unreachable


class GatewayLedgerClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        t = settings.drunix_timeout_seconds
        self._client = httpx.Client(timeout=httpx.Timeout(t, connect=min(t, CONNECT_TIMEOUT)), transport=transport,
                                    trust_env=False, follow_redirects=False)
        self._reads_down_until = 0.0  # monotonic time; see _read
        self._reads_down_cause = ""

    # ------------------------------------------------------------ configuration
    def _config_problem(self) -> str | None:
        s = self.settings
        if not s.drunix_gateway_url:
            return "DRUNIX gateway is not configured (DRUNIX_GATEWAY_URL is empty)."
        m = LOOPBACK.fullmatch(s.drunix_gateway_url)
        named = NAMED.fullmatch(s.drunix_gateway_url.lower()) if m is None else None
        if m is not None:
            if not 1 <= int(m[1]) <= 65535:
                return "DRUNIX_GATEWAY_URL has an invalid port."
        elif named is None or named[2] not in s.drunix_gateway_hosts or (named[3] and not 1 <= int(named[3]) <= 65535):
            return ("DRUNIX_GATEWAY_URL must be loopback (http://127.0.0.1:8001) or a host listed in "
                    "DRUNIX_GATEWAY_ALLOWED_HOSTS, e.g. http://gateway:8001 or https://gateway.example.com.")
        if not SECRET.fullmatch(s.tokansh_gateway_secret or "") or not SECRET.fullmatch(s.tokansh_operator_secret or ""):
            return "TOKANSH_GATEWAY_SECRET and TOKANSH_OPERATOR_SECRET must be 64 hex characters."
        if s.tokansh_gateway_secret.lower() == s.tokansh_operator_secret.lower():
            return "TOKANSH_GATEWAY_SECRET and TOKANSH_OPERATOR_SECRET must differ."
        return None

    @property
    def configured(self) -> bool:
        return self._config_problem() is None

    def _require(self) -> None:
        problem = self._config_problem()
        if problem:
            raise LedgerUnavailable(problem, code="LEDGER_NOT_CONFIGURED")

    # ------------------------------------------------------------ transport
    def _call(self, method: str, path: str, payload: Any = None) -> tuple[int, dict]:
        """Returns (status, parsed body). Raises httpx errors and ValueError to the caller."""
        s = self.settings
        headers = {"Authorization": "Bearer " + s.tokansh_gateway_secret}
        if method == "POST":
            headers["X-Operator-Capability"] = s.tokansh_operator_secret
        url = s.drunix_gateway_url.rstrip("/") + "/v1/tokansh/" + path
        with self._client.stream(method, url, headers=headers, json=payload) as resp:
            body = bytearray()
            for chunk in resp.iter_bytes():
                body.extend(chunk)
                if len(body) > MAX_BODY:
                    raise ValueError("gateway response too large")
            if resp.headers.get("content-type", "").split(";")[0] != "application/json":
                raise ValueError("gateway response is not JSON")
            data = json.loads(body, object_pairs_hook=_unique)
            if not isinstance(data, dict):
                raise ValueError("gateway response is not an object")
            return resp.status_code, data

    def _read(self, path: str) -> tuple[int, dict]:
        """A read-only gateway call that fails fast while the gateway is known to be unreachable.

        One screen can need many reads (the portfolio reads every property), so after a network
        failure further reads are refused for READ_COOLDOWN seconds instead of each waiting for its
        own timeout. Only evaluate-style reads are short-circuited; writes always reach the gateway.
        """
        if time.monotonic() < self._reads_down_until:
            raise httpx.ConnectError(f"gateway unreachable moments ago ({self._reads_down_cause}); retrying shortly")
        try:
            result = self._call("GET", path)
        except httpx.TransportError as exc:
            self._reads_down_until = time.monotonic() + READ_COOLDOWN
            self._reads_down_cause = type(exc).__name__
            raise
        self._reads_down_until = 0.0
        return result

    # ------------------------------------------------------------ writes
    def prepare(self, kind: str, command: dict) -> dict:
        self._require()
        if kind not in ROUTES:
            raise LedgerUnavailable(f"{FUNCTIONS.get(kind, kind)} is not available in the deployed TokANSH chaincode yet.",
                                    code="LEDGER_FUNCTION_UNAVAILABLE")
        try:
            status, frame = self._call("POST", ROUTES[kind][0], command)
        except httpx.HTTPError as exc:  # endorsement only: no ledger effect either way
            raise LedgerUnavailable(f"DRUNIX gateway unreachable during preparation ({type(exc).__name__}).") from exc
        except ValueError as exc:
            raise LedgerUnavailable(f"Gateway returned an unsupported response: {exc}", code="GATEWAY_BAD_RESPONSE") from exc
        if status != 200:
            err = frame.get("error") if isinstance(frame.get("error"), dict) else {}
            code = err.get("code", "")
            if code in BUSINESS:
                raise LedgerRejected(BUSINESS[code], err.get("message") or "The chaincode refused the command.")
            if code == "ISSUANCE_POLICY_UNSUPPORTED":  # deployed chaincode is older than the gateway expects
                raise LedgerUnavailable("The deployed TokANSH chaincode does not prove one-time full-supply issuance.",
                                        code="LEDGER_FUNCTION_UNAVAILABLE")
            raise LedgerUnavailable(f"Gateway preparation failed (HTTP {status} {code or 'error'}).",
                                    code="LEDGER_TIMEOUT" if code == "LEDGER_TIMEOUT" else "LEDGER_UNAVAILABLE")
        artifact = frame.get("data")
        self._check_artifact(kind, command, artifact)
        return artifact

    def _check_artifact(self, kind: str, command: dict, a: Any) -> None:
        s = self.settings
        digest = hashlib.sha256(canonical(command).encode()).hexdigest()
        ok = (isinstance(a, dict) and a.get("version") == 1 and a.get("command") == command
              and a.get("request_digest") == digest and a.get("channel") == s.drunix_channel
              and a.get("chaincode") == s.drunix_chaincode
              and isinstance(a.get("transaction_id"), str) and a["transaction_id"]
              and all(isinstance(a.get(k), str) and a[k] for k in ("transaction", "creator", "mac", "signer"))
              and ("function" not in a or a["function"] == FUNCTIONS[kind])
              and (not s.drunix_signer or a.get("signer") == s.drunix_signer))
        if not ok:
            raise LedgerUnavailable("The prepared transaction does not match the request; nothing was submitted.",
                                    code="INVALID_ARTIFACT")

    def submit(self, kind: str, artifact: dict) -> None:
        self._require()
        try:
            status, frame = self._call("POST", ROUTES[kind][1], artifact)
        except httpx.ConnectError as exc:
            # The TCP connection never opened, so the artifact was not delivered.
            raise LedgerUnavailable(f"DRUNIX gateway unreachable; transaction not submitted ({exc}).") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise LedgerOutcomeUnknown(f"Submission outcome unknown ({type(exc).__name__}).") from exc
        expected = {"state": "SUBMITTED", "transaction_id": artifact["transaction_id"]}
        if status != 200 or frame.get("data") != expected:
            raise LedgerOutcomeUnknown(f"Submission outcome unknown (gateway HTTP {status}).")

    def commit_status(self, kind: str, artifact: dict) -> CommitStatus:
        self._require()
        try:
            status, frame = self._call("POST", ROUTES[kind][2], artifact)
        except httpx.ConnectError as exc:
            raise LedgerUnavailable(f"DRUNIX gateway unreachable ({exc}).") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise LedgerOutcomeUnknown(f"Commit status unavailable ({type(exc).__name__}).") from exc
        r = frame.get("data") if status == 200 else None
        if (not isinstance(r, dict) or set(r) != {"transaction_id", "code", "block_number", "successful"}
                or r["transaction_id"] != artifact["transaction_id"]
                or type(r["code"]) is not int or r["code"] < 0 or type(r["block_number"]) is not int
                or r["block_number"] < 0 or type(r["successful"]) is not bool or r["successful"] != (r["code"] == 0)):
            raise LedgerOutcomeUnknown(f"Commit status unavailable (gateway HTTP {status}).")
        return CommitStatus(r["transaction_id"], r["code"], r["block_number"], r["successful"])

    # ------------------------------------------------------------ reads
    def get_position(self, property_id: str, holder_id: str) -> dict[str, int]:
        """Owned units from GetBalance. The chaincode has no pledge records yet, so pledged is 0."""
        self._require()
        try:
            status, frame = self._read(f"balances/{property_id}/{holder_id}")
        except (httpx.HTTPError, ValueError) as exc:
            raise LedgerUnavailable(f"DRUNIX balance read failed ({type(exc).__name__}).") from exc
        if status == 404:
            return {"owned": 0, "pledged": 0}
        b = frame.get("data") if status == 200 else None
        if (not isinstance(b, dict) or b.get("property_id") != property_id or b.get("holder_id") != holder_id
                or type(b.get("quantity")) is not int or b["quantity"] < 0):
            code = (frame.get("error") or {}).get("code", "") if isinstance(frame.get("error"), dict) else ""
            raise LedgerUnavailable(f"DRUNIX balance read failed (HTTP {status} {code}).".strip())
        return {"owned": b["quantity"], "pledged": 0}

    def get_issuance_state(self, property_id: str) -> dict[str, int] | None:
        """GetIssuanceState through the gateway; None when the property is not registered on DRUNIX."""
        self._require()
        try:
            status, frame = self._read(f"issuance-state/{property_id}")
        except (httpx.HTTPError, ValueError) as exc:
            raise LedgerUnavailable(f"DRUNIX issuance-state read failed ({type(exc).__name__}).") from exc
        if status == 404:
            return None
        s = frame.get("data") if status == 200 else None
        keys = ("approved_supply", "cumulative_issued_supply", "remaining_issuance_capacity")
        if (not isinstance(s, dict) or s.get("property_id") != property_id
                or any(type(s.get(k)) is not int or s[k] < 0 for k in keys)):
            raise LedgerUnavailable(f"DRUNIX issuance-state read failed (HTTP {status}).")
        return {"approved_supply": s["approved_supply"], "issued": s["cumulative_issued_supply"],
                "remaining": s["remaining_issuance_capacity"]}

    def health(self) -> dict[str, Any]:
        problem = self._config_problem()
        if problem:
            return {"status": "UNAVAILABLE", "detail": problem}
        try:
            status, frame = self._read("contract-info")
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "UNAVAILABLE", "detail": f"Gateway unreachable ({type(exc).__name__})."}
        info = frame.get("data") if status == 200 else None
        if not isinstance(info, dict) or not isinstance(info.get("functions"), list):
            return {"status": "DEGRADED", "detail": f"Gateway answered HTTP {status} without contract information."}
        missing = [f for f in ("IssueANSH", "TransferANSH") if f not in info["functions"]]
        detail = f"DRUNIX evaluate ok: {info.get('contract', 'tokansh')} with {len(info['functions'])} functions"
        return {"status": "DEGRADED" if missing else "CONNECTED",
                "detail": detail + (f"; missing {', '.join(missing)}" if missing else "") + ". Pledges not on-chain yet."}

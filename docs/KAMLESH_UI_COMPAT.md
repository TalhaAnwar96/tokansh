# Kamlesh's frontend on the feature/db_schema backend

Decision (Talha, 5 Dec 2026): run `frontend/` exactly as on `main` (Kamlesh's UI) against this
branch's backend. The backend therefore also serves **main's API contract**: the paths, request
bodies and response shapes that main's frontend validates (it rejects any deviation as
`MALFORMED_RESPONSE`). The contract is defined by main's `frontend/src/api/*.ts` parsers and
main's `backend/app/*.py` routes.

The compatibility routes live in `backend/app/kapi/` and are built on this backend's own models
and ledger executor, so distributions, audit, reconciliation and PostgreSQL keep working on the
same data. Our own `/api/v1/...` routes stay available (Swagger, scripts, tests).

## Identities

| Main | Here |
|---|---|
| Fixed IDs: Aarav `…0003`, Meera `…0006`, showcase `…0007`–`…0012`, recipient `…0005` | Seeded with the same IDs |
| Two sign-in roles: `INVESTOR` (incl. Meera) and `LENDER` | `/auth/*` reports Meera (ISSUER internally) as `INVESTOR` |
| All lenders share user `…0004`, told apart by `organization_id` | Each lender is its own user; `organization_id` = its username (`axim-bank`, …) |
| Issuer = the investor who created the property | Same: `property.issuer_id`; checks use ownership, not role |

## Property lifecycle

Main has no approval screen: a property is created `DRAFT`, an **operator** registers it on DRUNIX
(`python -m app.registration_operator`), and registered supply = proposed supply.
Here: `python -m scripts.register_property <property_id>` approves (approved supply = proposed
supply) and runs the normal DRUNIX registration through the executor.

## Notes

- Migration 0008 (`main_operations`) holds main's records with no other home here (payment-failed
  transfers, simulated financing applications). The parked login branch `wip/login-auth` also has a
  0008; renumber it to 0009 when that work resumes.
- Contract tests (`backend/tests/test_kapi.py`) run main's own frontend parsers on every response.

## State vocabulary (ledger workflow)

| Our `OperationStatus` | Main's state |
|---|---|
| CREATED | PREPARING |
| VALIDATING (artifact saved) | PREPARED |
| SUBMITTED | SUBMITTED |
| COMMITTED | COMMITTED_VALID |
| FAILED with a commit status (code ≠ 0) | COMMITTED_INVALID |
| FAILED before submission | FAILED |
| UNKNOWN / RECONCILIATION_REQUIRED | UNKNOWN |

`commit` = `{transaction_id, code, block_number, successful}` from the stored commit status.

## Endpoint map (status: TODO / DONE)

| Main endpoint | Built on | Status |
|---|---|---|
| POST /auth/login, GET /auth/me, POST /auth/logout | core/auth session store | DONE |
| GET /api/v1/system/status | ledger health | DONE |
| GET/POST /properties, GET /properties/{id}, GET /properties/{id}/issuance-state | properties | DONE |
| POST /ansh/issuances, GET …/{id}[/status], POST …/{id}/reconcile | issuance + executor | DONE |
| POST /ansh/transfers, GET …/{id}[/status], POST …/{id}/reconcile, GET /ansh/balances/{p}/{h} | transfers + executor + main_operations | DONE |
| /demo-wallet, /demo-wallet/activity, /demo-wallet/{action} | wallet | DONE |
| /marketplace/offerings (+ /{id}, /{id}/close), /marketplace/purchases (+ /{id}, /reconcile) | listings + main_operations + executor | DONE |
| GET /portfolio | live DRUNIX reads + reservations | DONE |
| /financing/lenders, /eligibility/{p}, /applications, /applications/{id}/{action} | main_operations (off-chain reservations, as on main) + wallet | DONE |
| /distributions, /collateral/pledges, /marketplace/orders | only called by main's preview mode; not needed | n/a |

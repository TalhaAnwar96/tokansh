# TokANSH

**Unlocking Real Estate, One Ansh at a Time.**

TokANSH is an NPCI × Citi DRUNIX hackathon prototype for **fractional real-estate participation and programmable asset lifecycles**. It lets property owners represent eligible property interests as ANSH units, investors discover and trade those units, and lenders evaluate them in a simulated collateral-backed financing workflow.

**The idea:** Tokenization should do more than divide an asset. TokANSH connects issuance, ownership, secondary liquidity, portfolio visibility, and financing in one experience.

[Watch the introduction](https://www.youtube.com/watch?v=x6PWqTEKfZs) · [Explore the architecture](docs/ARCHITECTURE.md) · [Demo walkthrough](https://www.youtube.com/watch?v=wJvW7mqzGwE)

![TokANSH dashboard design preview](design-references/dashboard-approved.png)

*Dashboard design reference; not a live application screenshot. The application runs locally against the DRUNIX test network.*

## What it demonstrates

- **Owner-led tokenization:** An authenticated investor can initiate a property application and, after authorized registration, issue its approved ANSH supply.
- **Primary and secondary marketplace:** Property-specific offerings, controlled transfers, and seller inventory reservations.
- **Investor portfolio:** Holdings, available versus reserved ANSH, consolidated visibility, and property research.
- **Collateral-backed financing:** ANSH eligibility checks, lender review, approval, simulated disbursement, repayment, and lender-controlled release.
- **Auditable ownership:** Issuance and transfers rely on confirmed DRUNIX ledger operations; uncertain outcomes require reconciliation.

> **Prototype boundaries:** ANSH represents a modeled economic interest, **not automatic registered property title**. Demo Cash, loans, collateral reservations, income projections and related financial workflows are simulated. Collateral restrictions are enforced at the application layer; they are **not an on-chain lock or legal pledge**. The prototype is not a regulated investment, lending, or custody service.

## Architecture

```text
React + TypeScript (Vite)
           |
           v
      FastAPI (Python) -------- SQLite or PostgreSQL
           |
           v
    Go DRUNIX Gateway
           |
           v
   DRUNIX permissioned network
           |
           v
     TokANSH chaincode
```

| Layer | Stack |
| --- | --- |
| Frontend | React, TypeScript, Vite, Tailwind CSS, Recharts |
| API and workflows | Python, FastAPI, SQLAlchemy, Alembic |
| Ledger integration | Go, DRUNIX Gateway SDK |
| Ledger | DRUNIX with TokANSH chaincode |
| Application persistence | SQLite (local) or PostgreSQL (hosted) |

DRUNIX is the source of truth for committed ANSH issuance and ownership transfers. SQLite stores property applications, offerings, reservations, simulated cash and financing operations. A successful API response alone is not proof of ledger commitment.

## Run locally

**Prerequisites:** Linux/WSL2, Git, Docker and Docker Compose, Python **3.10+**, Node.js **24** with npm, Go **1.24+**, and a separately configured and running [DRUNIX test network](https://github.com/npci/drunix) with TokANSH chaincode deployed.

This is an **existing-environment startup guide**, not an automated fresh-install script. Initial DRUNIX deployment, identities, channel, secrets, and a migrated application database must be configured separately. See the [backend](backend/README.md), [gateway](gateway/README.md), and [DRUNIX integration guide](docs/DRUNIX_INTEGRATION.md) for the underlying setup.

```bash
git clone https://github.com/kshewani/tokansh.git
cd tokansh

# First-time application dependencies
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci

# Once DRUNIX, credentials and the application database are provisioned:
./scripts/tokansh-app.sh start
./scripts/tokansh-app.sh status
```

The launcher requires the private local profile at `~/.config/tokansh/local.env` (permissions `0600`) and the existing SQLite database at `~/.local/share/tokansh/tokansh.db` on migration **`0008`** (`cd backend && alembic upgrade head`). Refer to [backend/.env.example](backend/.env.example) and [gateway/.env.example](gateway/.env.example) for configuration names; never commit credentials or signing material. The launcher checks compatibility but **does not create, migrate, or reset** the database or start DRUNIX.

| Service | Local URL |
| --- | --- |
| Application | http://127.0.0.1:5173 |
| FastAPI documentation | http://127.0.0.1:8000/docs |
| Go gateway | http://127.0.0.1:8001 |

```bash
./scripts/tokansh-app.sh logs
./scripts/tokansh-app.sh restart
./scripts/tokansh-app.sh stop
```

The launcher only manages local application processes. Complete or reconcile in-flight ledger operations before restarting services.

### This branch: main's UI on the `feature/db_schema` backend

The frontend is main's, unchanged apart from a two-line TypeScript build fix. The backend serves main's
API at `/api/v1` (see [docs/KAMLESH_UI_COMPAT.md](docs/KAMLESH_UI_COMPAT.md)); its own API is at
`/api/core/v1`.

- Frontend settings: `VITE_API_MODE=real` and `VITE_API_BASE_URL=<backend URL>` (otherwise the UI runs
  in preview mode with scripted data).
  Optional `VITE_API_TIMEOUT_MS` (5000-120000, default 15000): e.g. `60000` lets the first request wait for a
  sleeping Render free instance to start instead of timing out.
- Register a created property on DRUNIX (main's operator step):
  `cd backend && python -m scripts.register_property <property_id>`.
- Issuance is not in main's UI: call `POST /api/v1/ansh/issuances` as the issuer (as main's scripts do).
- Optional showcase catalogue: `python -m scripts.seed_demo --with-showcase`, then
  `python -m scripts.seed_showcase --apply --allow-live-writes` (main's script) (fixed property IDs: use a ledger
  that has not registered them before).
  On Render (where only Render can reach the gateway), set `SEED_SHOWCASE_ON_START=1` for one deploy instead;
  the logs end with `SHOWCASE_SEED: DONE` or `SHOWCASE_SEED: FAILED`. Re-running resumes; nothing is duplicated.

## Explore the demo

The prototype has two login roles: **Investor** and **Lender**. An investor may also be a property issuer for properties they onboard; there is no separate issuer account.

1. **Meera** creates and tokenizes a property after the authorized approval/registration workflow, then lists ANSH for sale.
2. **Aarav** buys ANSH, reviews his property-specific holdings, and can list available units on the secondary marketplace.
3. **Axim Bank** reviews a simulated ANSH-backed loan; reserved units become unavailable for further offers or financing.
4. After repayment, the **lender** releases the reservation so the ANSH becomes available again.

This is a suggested narrative, not a claim that any legal title transfer, real payment, or real lending transaction occurs.

## Validate

```bash
backend/.venv/bin/python -m pytest -q backend/tests
npm --prefix frontend run check
npm --prefix frontend run build
npm --prefix frontend test
```

Automated tests cover application logic and contracts; live DRUNIX transaction readiness must be verified separately.

## Project resources

- [Architecture](docs/ARCHITECTURE.md) · [Business rules](docs/BUSINESS_RULES.md) · [API contracts](docs/API_CONTRACTS.md)
- [DRUNIX integration](docs/DRUNIX_INTEGRATION.md) · [Demo script](docs/DEMO_SCRIPT.md)
- [Development guidance](AGENTS.md) · [Frontend](frontend/README.md) · [Backend](backend/README.md)

## License

**No license has been declared for this repository.** The source is publicly visible, but that does not automatically grant permission to reuse, modify, or redistribute it. A license should be selected and added as a `LICENSE` file by the repository owner; third-party DRUNIX and dependency licenses remain separate.

---

*Built for the NPCI × Citi DRUNIX Hackathon 2026.*

"""Operator step (main's registration_operator): approve a DRAFT property and register it on DRUNIX.

    python -m scripts.register_property <property_id>

main's UI has no approval screen: an investor creates the property, then an operator registers it.
Approved supply = proposed supply. Requires supply x issue price = valuation, as on main.
Runs the normal DRUNIX registration through the executor; prints the outcome only.
Re-running it resumes safely: an approved property whose last registration failed definitively is
registered again; one whose outcome is unknown is reconciled (read back), never resubmitted.
"""
import argparse
import sys

from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.config import Settings
from app.core.errors import ApiError
from app.db import models as m
from app.db.enums import OperationStatus, PropertyStatus, UserRole
from app.db.session import init_engine
from app.ledger import executor
from app.ledger.gateway_client import GatewayLedgerClient
from app.modules.properties import _register_on_ledger, approve_and_register, registration_op


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("property_id")
    args = parser.parse_args()
    settings = Settings.from_env()
    with Session(init_engine(settings.database_url)) as db:
        prop = db.get(m.Property, args.property_id)
        if prop is None:
            print("Property not found.", file=sys.stderr)
            return 2
        if prop.approved_property_ref:
            print(f"Already registered: tx {prop.drunix_registration_transaction_id}")
            return 0
        if prop.proposed_supply * prop.proposed_issue_price_minor != prop.illustrative_valuation_minor:
            print("Refused: proposed supply x issue price must equal the valuation.", file=sys.stderr)
            return 2
        operator = db.query(m.User).filter_by(role=UserRole.ADMIN).first()
        if prop.approval_status == PropertyStatus.DRAFT:
            prop.approval_status = PropertyStatus.SUBMITTED
            audit(db, entity_type="property", entity_id=prop.id, operation_type="PROPERTY_SUBMITTED",
                  actor_id=operator.id, previous_state=PropertyStatus.DRAFT, new_state=PropertyStatus.SUBMITTED)
            db.commit()
        ledger = GatewayLedgerClient(settings)
        if prop.approval_status == PropertyStatus.APPROVED:  # a previous run approved it; registration did not commit
            last = registration_op(db, prop)
            if last is not None and last.status in executor.PENDING:
                try:
                    op = executor.reconcile(db, ledger, settings, last, operator.id)
                except ApiError as exc:  # still unknown on DRUNIX: keep the record, never resubmit
                    print(f"Registration outcome still unknown ({exc.code}); tx {last.transaction_id or '-'}. "
                          "Run again later to reconcile.", file=sys.stderr)
                    return 1
            else:
                op = _register_on_ledger(db, ledger, settings, prop, None)
        else:
            op = approve_and_register(db, ledger, settings, prop, operator,
                                      notes="Registered by operator (scripts/register_property.py)")
        print(f"Registration {op.status.value}; tx {op.transaction_id or '-'}; block {op.block_number or '-'}"
              + (f"; error {op.error_code}" if op.error_code else ""))
        return 0 if op.status == OperationStatus.COMMITTED else 1


if __name__ == "__main__":
    sys.exit(main())

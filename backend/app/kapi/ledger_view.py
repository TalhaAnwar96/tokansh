"""Our ledger operation lifecycle expressed in main's state vocabulary (docs/KAMLESH_UI_COMPAT.md)."""
from app.db import models as m
from app.db.enums import OperationStatus as S

PENDING = {"PREPARING", "PREPARED", "SUBMISSION_PENDING", "SUBMITTED", "UNKNOWN"}


def state(op: m.LedgerOperation | None) -> str:
    if op is None:
        return "PREPARING"
    if op.status == S.CREATED:
        return "PREPARING"
    if op.status == S.VALIDATING:
        return "PREPARED"
    if op.status == S.SUBMITTED:
        return "SUBMITTED"
    if op.status == S.COMMITTED:
        return "COMMITTED_VALID"
    if op.status == S.FAILED:
        # A commit status with a non-zero validation code means DRUNIX committed the block but rejected the tx.
        return "COMMITTED_INVALID" if op.validation_code not in (None, "0") and op.block_number is not None else "FAILED"
    return "UNKNOWN"  # UNKNOWN / RECONCILIATION_REQUIRED: never resubmit, reconcile from commit status


def commit(op: m.LedgerOperation | None) -> dict | None:
    """Commit evidence exactly as stored from DRUNIX's commit status; None until committed."""
    if op is None or state(op) not in ("COMMITTED_VALID", "COMMITTED_INVALID"):
        return None
    code = int(op.validation_code)
    return {"transaction_id": op.transaction_id, "code": code, "block_number": int(op.block_number),
            "successful": code == 0}


def transaction_id(op: m.LedgerOperation | None) -> str | None:
    """Only a transaction that was actually prepared or submitted has an id worth showing."""
    if op is None or op.status == S.CREATED:
        return None
    return op.transaction_id


def http_status(result_state: str) -> int:
    return 202 if result_state in PENDING else 200


def reconcile(db, ledger, settings, op: m.LedgerOperation, actor_id: str) -> m.LedgerOperation:
    """main's reconcile: read DRUNIX commit status (never resubmit); an outcome that is still unknown
    is reported as state UNKNOWN rather than as an error."""
    from app.core.errors import ApiError
    from app.ledger import executor
    if state(op) not in PENDING:
        return op
    try:
        return executor.reconcile(db, ledger, settings, op, actor_id)
    except ApiError as exc:
        if exc.code != "RECONCILIATION_REQUIRED":
            raise
        db.rollback()
        db.refresh(op)
        return op

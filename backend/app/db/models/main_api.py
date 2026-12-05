import sqlalchemy as sa

from app.db.base import Base, created_at, fk, text, updated_at, uuid_pk


class MainOperation(Base):
    """An operation of main's API (Kamlesh's frontend) that has no equivalent record here.

    E.g. a transfer whose simulated payment failed (no ledger operation is ever created) or a
    simulated financing application. Ledger work still goes through ledger_operations.
    """

    __tablename__ = "main_operations"
    __table_args__ = (sa.Index("ix_main_operations_actor_kind", "actor_id", "kind"),)

    id = uuid_pk()
    kind = text(40)  # ANSH_TRANSFER | FINANCING_APPLICATION
    actor_id = fk("users.id", index=False)
    property_id = fk("properties.id", nullable=True)
    state = text(40)
    request_json = sa.orm.mapped_column(sa.Text, nullable=False)
    data_json = sa.orm.mapped_column(sa.Text, nullable=True)
    ledger_operation_id = fk("ledger_operations.id", nullable=True)
    error_code = text(64, nullable=True)
    created_at = created_at()
    updated_at = updated_at()

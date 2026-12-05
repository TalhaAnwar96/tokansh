"""main_operations: records for main's API (Kamlesh's frontend) with no other home here

Payment-failed transfers (never reach the ledger) and simulated financing applications.
Ledger work still goes through ledger_operations.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-05
"""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

OLD_CHECK = "kind NOT IN ('DISBURSEMENT','REPAYMENT') OR loan_id IS NOT NULL"
NEW_CHECK = "kind NOT IN ('DISBURSEMENT','REPAYMENT') OR loan_id IS NOT NULL OR main_operation_id IS NOT NULL"


def upgrade() -> None:
    op.create_table(
        "main_operations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("property_id", sa.String(36), sa.ForeignKey("properties.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("state", sa.String(40), nullable=False),
        sa.Column("request_json", sa.Text(), nullable=False),
        sa.Column("data_json", sa.Text(), nullable=True),
        sa.Column("ledger_operation_id", sa.String(36), sa.ForeignKey("ledger_operations.id", ondelete="RESTRICT"),
                  nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_main_operations_actor_kind", "main_operations", ["actor_id", "kind"])
    op.create_index("ix_main_operations_property_id", "main_operations", ["property_id"])
    op.create_index("ix_main_operations_ledger_operation_id", "main_operations", ["ledger_operation_id"])
    # main's simulated loans live in main_operations: their wallet entries reference that record.
    with op.batch_alter_table("demo_cash_entries") as batch:
        batch.add_column(sa.Column("main_operation_id", sa.String(36), nullable=True))
        batch.create_foreign_key("main_operation_id_main_operations", "main_operations", ["main_operation_id"], ["id"],
                                 ondelete="RESTRICT")
        batch.drop_constraint("loan_entries_need_loan", type_="check")
        batch.create_check_constraint("loan_entries_need_loan", NEW_CHECK)
    op.create_index("ix_demo_cash_entries_main_operation_id", "demo_cash_entries", ["main_operation_id"])


def downgrade() -> None:
    op.drop_index("ix_demo_cash_entries_main_operation_id", table_name="demo_cash_entries")
    op.execute("DELETE FROM demo_cash_entries WHERE main_operation_id IS NOT NULL")
    with op.batch_alter_table("demo_cash_entries") as batch:
        batch.drop_constraint("loan_entries_need_loan", type_="check")
        batch.create_check_constraint("loan_entries_need_loan", OLD_CHECK)
        batch.drop_constraint("main_operation_id_main_operations", type_="foreignkey")
        batch.drop_column("main_operation_id")
    op.drop_index("ix_main_operations_ledger_operation_id", table_name="main_operations")
    op.drop_index("ix_main_operations_property_id", table_name="main_operations")
    op.drop_index("ix_main_operations_actor_kind", table_name="main_operations")
    op.drop_table("main_operations")

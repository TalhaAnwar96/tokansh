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


def downgrade() -> None:
    op.drop_index("ix_main_operations_ledger_operation_id", table_name="main_operations")
    op.drop_index("ix_main_operations_property_id", table_name="main_operations")
    op.drop_index("ix_main_operations_actor_kind", table_name="main_operations")
    op.drop_table("main_operations")

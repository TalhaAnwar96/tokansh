"""property size and risk metadata (adopted from main's showcase)

Presentation metadata for investors: a size description and a plain-language risk note.
Off-chain application data only; nothing here is registered on DRUNIX.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("properties") as batch:
        batch.add_column(sa.Column("size_description", sa.String(120), nullable=True))
        batch.add_column(sa.Column("risk_profile", sa.String(240), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("properties") as batch:
        batch.drop_column("risk_profile")
        batch.drop_column("size_description")

"""Allow one active secondary offering per seller and property."""
from alembic import op
import sqlalchemy as sa

revision = "0006_secondary_offerings"
down_revision = "0005_showcase_metadata"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_index("uq_sale_offerings_active_property", table_name="sale_offerings")
    op.create_index(
        "uq_sale_offerings_active_seller_property",
        "sale_offerings",
        ["issuer_id", "property_id"],
        unique=True,
        sqlite_where=sa.text("status = 'ACTIVE'"),
    )


def downgrade():
    op.drop_index("uq_sale_offerings_active_seller_property", table_name="sale_offerings")
    op.create_index(
        "uq_sale_offerings_active_property",
        "sale_offerings",
        ["property_id"],
        unique=True,
        sqlite_where=sa.text("status = 'ACTIVE'"),
    )

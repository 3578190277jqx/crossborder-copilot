"""Persist marketplace delivery reason codes without rewriting historical audits."""

from alembic import op
import sqlalchemy as sa


revision = "5f6a321c83d4"
down_revision = "d1b7936eb51f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "listing_exports",
        sa.Column("delivery_reason", sa.String(40), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("listing_exports", "delivery_reason")

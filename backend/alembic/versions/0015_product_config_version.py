"""Add a monotonic configuration version for product optimistic locking.

Revision ID: 0015_product_config_version
Revises: 0014_asset_ownership_scope
"""

import sqlalchemy as sa

from alembic import op

revision = "0015_product_config_version"
down_revision = "0014_asset_ownership_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "product",
        sa.Column(
            "configuration_version",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )
    op.create_check_constraint(
        "ck_product_configuration_version_positive",
        "product",
        "configuration_version > 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_product_configuration_version_positive", "product", type_="check"
    )
    op.drop_column("product", "configuration_version")

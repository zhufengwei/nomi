"""Add a monotonic configuration version for product optimistic locking.

Revision ID: 0022_product_config_version
Revises: 0021_product_image_asset
"""

import sqlalchemy as sa

from alembic import op

revision = "0022_product_config_version"
down_revision = "0021_product_image_asset"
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
    raise RuntimeError(
        "Product configuration versioning is forward-only. Restore a verified "
        "backup or create a reviewed forward repair migration."
    )

"""Allow explicitly shared enterprise files for partner read access.

Revision ID: 0023_file_visibility_shared
Revises: 0022_product_config_version
"""

import sqlalchemy as sa

from alembic import op

revision = "0023_file_visibility_shared"
down_revision = "0022_product_config_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    constraint_names = bind.execute(
        sa.text(
            """
            SELECT conname
            FROM pg_constraint
            WHERE conrelid = 'file_asset'::regclass
              AND contype = 'c'
              AND pg_get_constraintdef(oid) ILIKE '%visibility%'
            """
        )
    ).scalars().all()
    for constraint_name in constraint_names:
        op.drop_constraint(constraint_name, "file_asset", type_="check")
    op.create_check_constraint(
        "ck_file_asset_visibility",
        "file_asset",
        "visibility IN ('private', 'restricted', 'shared', "
        "'shared_with_operator', 'public')",
    )


def downgrade() -> None:
    raise RuntimeError(
        "Enterprise file shared visibility is forward-only. Restore a verified "
        "backup or create a reviewed forward repair migration."
    )

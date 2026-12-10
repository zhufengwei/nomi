"""Allow private applicant-owned uploads while preserving enterprise ownership scopes.

Revision ID: 0014_asset_ownership_scope
Revises: 0013_group_production
"""

from alembic import op

revision = "0014_asset_ownership_scope"
down_revision = "0013_group_production"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "file_asset_ownership_scope_check",
        "file_asset",
        type_="check",
    )
    op.create_check_constraint(
        "ck_file_asset_ownership_scope",
        "file_asset",
        "ownership_scope IN "
        "('enterprise_owned', 'applicant_owned', 'operator_private', "
        "'platform_managed', 'sourced_external')",
    )


def downgrade() -> None:
    raise RuntimeError(
        "Asset ownership scope is forward-only. Restore a verified backup "
        "or create a reviewed forward repair migration."
    )

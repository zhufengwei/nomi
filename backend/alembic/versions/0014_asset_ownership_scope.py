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
    op.execute(
        """
        DO $
        DECLARE constraint_name text;
        BEGIN
            FOR constraint_name IN
                SELECT conname
                FROM pg_constraint
                WHERE conrelid = 'file_asset'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%ownership_scope%'
            LOOP
                EXECUTE format('ALTER TABLE file_asset DROP CONSTRAINT %I', constraint_name);
            END LOOP;
        END
        $;
        """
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

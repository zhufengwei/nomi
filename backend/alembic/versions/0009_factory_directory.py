"""Add opt-in internal enterprise directory visibility and partner bookmarks.

Revision ID: 0009_factory_directory
Revises: 0008_scan_dispatch_leases

Directory visibility is private by default. Only explicitly platform-listed
enterprise data may appear in cross-enterprise search.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0009_factory_directory"
down_revision = "0008_scan_dispatch_leases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "enterprise_directory_profile",
        sa.Column(
            "enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "visibility_scope",
            sa.String(length=16),
            nullable=False,
            server_default="private",
        ),
        sa.Column(
            "searchable_fields",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("""'["name"]'::jsonb"""),
        ),
        sa.Column(
            "updated_by_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "visibility_scope IN ('private', 'platform')",
            name="ck_enterprise_directory_visibility_scope",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(searchable_fields) = 'array'",
            name="ck_enterprise_directory_searchable_fields_array",
        ),
    )
    op.create_index(
        "ix_enterprise_directory_visible",
        "enterprise_directory_profile",
        ["visibility_scope", "updated_at"],
        postgresql_where=sa.text("visibility_scope = 'platform'"),
    )

    op.create_table(
        "enterprise_partner_bookmark",
        sa.Column(
            "owner_enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "target_enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "created_by_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "owner_enterprise_id <> target_enterprise_id",
            name="ck_enterprise_partner_not_self",
        ),
    )
    op.create_index(
        "ix_enterprise_partner_bookmark_target",
        "enterprise_partner_bookmark",
        ["target_enterprise_id", "created_at"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "Factory directory and partner records are forward-only. "
        "Use a reviewed forward repair migration; do not destructively downgrade."
    )

"""Add accepted enterprise cooperation relationships.

Revision ID: 0012_cooperation_relationships
Revises: 0011_product_factory_workbench
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0012_cooperation_relationships"
down_revision = "0011_product_factory_workbench"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "enterprise_cooperation_relationship",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "initiator_enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "recipient_enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "source_conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("platform_conversation.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column("relationship_type", sa.String(length=40), nullable=False),
        sa.Column("relationship_status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column(
            "accepted_by_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column(
            "ended_by_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_reason", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "initiator_enterprise_id <> recipient_enterprise_id",
            name="ck_enterprise_cooperation_not_self",
        ),
        sa.CheckConstraint(
            "relationship_type IN ('cooperation_request', 'purchase_inquiry', "
            "'sourcing_request', 'group_production_invitation')",
            name="ck_enterprise_cooperation_type",
        ),
        sa.CheckConstraint(
            "relationship_status IN ('active', 'ended')",
            name="ck_enterprise_cooperation_status",
        ),
        sa.CheckConstraint(
            "(relationship_status = 'active' AND ended_at IS NULL AND ended_by_account_id IS NULL) "
            "OR (relationship_status = 'ended' AND ended_at IS NOT NULL AND ended_by_account_id IS NOT NULL)",
            name="ck_enterprise_cooperation_end_state",
        ),
    )
    op.create_index(
        "ix_enterprise_cooperation_initiator",
        "enterprise_cooperation_relationship",
        ["initiator_enterprise_id", "relationship_status", "accepted_at"],
    )
    op.create_index(
        "ix_enterprise_cooperation_recipient",
        "enterprise_cooperation_relationship",
        ["recipient_enterprise_id", "relationship_status", "accepted_at"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "Accepted cooperation relationship history is forward-only. "
        "Use a reviewed forward repair migration; do not destructively downgrade."
    )

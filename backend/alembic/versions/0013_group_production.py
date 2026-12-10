"""Add first-stage same-product group production collaboration.

Revision ID: 0013_group_production
Revises: 0012_cooperation_relationships
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0013_group_production"
down_revision = "0012_cooperation_relationships"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "group_production",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "factory_profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("factory_profile.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("model_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("variant_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("product_name_snapshot", sa.String(length=300), nullable=False),
        sa.Column("model_code_snapshot", sa.String(length=160), nullable=True),
        sa.Column("variant_name_snapshot", sa.String(length=240), nullable=True),
        sa.Column("target_quantity", sa.Numeric(20, 6), nullable=False),
        sa.Column("minimum_quantity", sa.Numeric(20, 6), nullable=False),
        sa.Column("quantity_unit", sa.String(length=48), nullable=False),
        sa.Column("visibility_scope", sa.String(length=16), nullable=False, server_default="platform"),
        sa.Column("cutoff_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expected_delivery_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="open"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_by_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("target_quantity > 0", name="ck_group_production_target_quantity"),
        sa.CheckConstraint(
            "minimum_quantity > 0 AND minimum_quantity <= target_quantity",
            name="ck_group_production_minimum_quantity",
        ),
        sa.CheckConstraint(
            "visibility_scope IN ('private', 'platform')",
            name="ck_group_production_visibility",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'open', 'target_reached', 'confirmed', "
            "'in_production', 'completed', 'cancelled', 'expired')",
            name="ck_group_production_status",
        ),
        sa.CheckConstraint(
            "length(btrim(title)) BETWEEN 1 AND 240",
            name="ck_group_production_title",
        ),
        sa.ForeignKeyConstraint(
            ["model_id", "product_id"],
            ["product_model.id", "product_model.product_id"],
            ondelete="RESTRICT",
            name="fk_group_production_model_product",
        ),
        sa.ForeignKeyConstraint(
            ["variant_id", "model_id"],
            ["product_variant.id", "product_variant.model_id"],
            ondelete="RESTRICT",
            name="fk_group_production_variant_model",
        ),
    )
    op.create_index(
        "ix_group_production_enterprise_status",
        "group_production",
        ["enterprise_id", "status", "created_at"],
    )
    op.create_index(
        "ix_group_production_factory_status",
        "group_production",
        ["factory_profile_id", "status", "created_at"],
    )
    op.create_index(
        "ix_group_production_open",
        "group_production",
        ["status", "cutoff_at"],
        postgresql_where=sa.text("visibility_scope = 'platform' AND status = 'open'"),
    )

    op.create_table(
        "group_production_participant",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "group_production_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("group_production.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "buyer_enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("requested_quantity", sa.Numeric(20, 6), nullable=False),
        sa.Column("quantity_unit", sa.String(length=48), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column(
            "created_by_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("requested_quantity > 0", name="ck_group_production_participant_quantity"),
        sa.CheckConstraint(
            "status IN ('pending', 'confirmed', 'rejected', 'withdrawn')",
            name="ck_group_production_participant_status",
        ),
        sa.UniqueConstraint(
            "group_production_id",
            "buyer_enterprise_id",
            name="uq_group_production_participant_enterprise",
        ),
    )
    op.create_index(
        "ix_group_production_participant_buyer",
        "group_production_participant",
        ["buyer_enterprise_id", "status", "created_at"],
    )

    op.create_table(
        "group_production_order",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "group_production_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("group_production.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "participant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("group_production_participant.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "buyer_enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("order_quantity", sa.Numeric(20, 6), nullable=False),
        sa.Column("quantity_unit", sa.String(length=48), nullable=False),
        sa.Column("order_status", sa.String(length=24), nullable=False, server_default="pending_confirmation"),
        sa.Column(
            "terms_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("order_quantity > 0", name="ck_group_production_order_quantity"),
        sa.CheckConstraint(
            "order_status IN ('pending_confirmation', 'confirmed', 'cancelled', 'completed')",
            name="ck_group_production_order_status",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(terms_snapshot) = 'object'",
            name="ck_group_production_order_terms_object",
        ),
    )
    op.create_index(
        "ix_group_production_order_buyer",
        "group_production_order",
        ["buyer_enterprise_id", "order_status", "created_at"],
    )

    op.create_table(
        "group_production_progress",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "group_production_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("group_production.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("progress_code", sa.String(length=32), nullable=False),
        sa.Column("quantity_completed", sa.Numeric(20, 6), nullable=True),
        sa.Column("quantity_unit", sa.String(length=48), nullable=True),
        sa.Column("note", sa.String(length=2000), nullable=True),
        sa.Column(
            "recorded_by_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "progress_code IN ('planning', 'material_preparation', 'production', "
            "'quality_check', 'ready_to_ship', 'shipped', 'completed')",
            name="ck_group_production_progress_code",
        ),
        sa.CheckConstraint(
            "quantity_completed IS NULL OR quantity_completed >= 0",
            name="ck_group_production_progress_quantity",
        ),
    )
    op.create_index(
        "ix_group_production_progress_group",
        "group_production_progress",
        ["group_production_id", "created_at"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "Group production and separate participant order history are forward-only. "
        "Use a reviewed forward repair migration; do not destructively downgrade."
    )

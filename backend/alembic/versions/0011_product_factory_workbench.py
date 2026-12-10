"""Extend product detail/price tiers and factory equipment descriptors.

Revision ID: 0011_product_factory_workbench
Revises: 0010_platform_messages
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0011_product_factory_workbench"
down_revision = "0010_platform_messages"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("product", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("product", sa.Column("material", sa.String(length=240), nullable=True))
    op.add_column("product", sa.Column("brand_name", sa.String(length=240), nullable=True))

    op.add_column(
        "factory_equipment_profile",
        sa.Column("brand", sa.String(length=160), nullable=True),
    )
    op.add_column(
        "factory_equipment_profile",
        sa.Column("model", sa.String(length=160), nullable=True),
    )

    op.create_index(
        "uq_enterprise_product_category_name",
        "enterprise_product_category",
        ["enterprise_id", sa.text("lower(category_name)")],
        unique=True,
    )

    op.create_table(
        "product_price_tier",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "product_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("model_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("variant_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("minimum_quantity", sa.Numeric(20, 6), nullable=False),
        sa.Column("maximum_quantity", sa.Numeric(20, 6), nullable=True),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column("price_amount", sa.Numeric(20, 6), nullable=False),
        sa.Column("price_unit_code", sa.String(length=48), nullable=False),
        sa.Column("visibility_scope", sa.String(length=24), nullable=False, server_default="private"),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("minimum_quantity > 0", name="ck_product_price_tier_minimum"),
        sa.CheckConstraint(
            "maximum_quantity IS NULL OR maximum_quantity >= minimum_quantity",
            name="ck_product_price_tier_range",
        ),
        sa.CheckConstraint("price_amount > 0", name="ck_product_price_tier_amount"),
        sa.CheckConstraint("currency_code ~ '^[A-Z]{3}$'", name="ck_product_price_tier_currency"),
        sa.CheckConstraint(
            "visibility_scope IN ('private', 'platform', 'selected_partners')",
            name="ck_product_price_tier_visibility",
        ),
        sa.CheckConstraint(
            "valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from",
            name="ck_product_price_tier_validity",
        ),
        sa.CheckConstraint(
            "variant_id IS NULL OR model_id IS NOT NULL",
            name="ck_product_price_tier_variant_model",
        ),
        sa.ForeignKeyConstraint(
            ["model_id", "product_id"],
            ["product_model.id", "product_model.product_id"],
            ondelete="RESTRICT",
            name="fk_product_price_tier_model_product",
        ),
        sa.ForeignKeyConstraint(
            ["variant_id", "model_id"],
            ["product_variant.id", "product_variant.model_id"],
            ondelete="RESTRICT",
            name="fk_product_price_tier_variant_model",
        ),
    )
    op.create_index(
        "ix_product_price_tier_lookup",
        "product_price_tier",
        ["product_id", "model_id", "variant_id", "minimum_quantity"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "Product price and factory descriptor data are forward-only. "
        "Use a reviewed forward repair migration; do not destructively downgrade."
    )

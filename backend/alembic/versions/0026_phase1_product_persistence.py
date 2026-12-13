"""Add product attribute values, attribute templates and structured materials.

Revision ID: 0026_phase1_product_persistence
Revises: 0025_nomi_product_taxonomy_v1

This revision only adds new tables. It does not seed taxonomy categories or
attribute templates and does not backfill product rows. The legacy
``product.material`` text column is preserved unchanged; structured materials
live in ``product_material``.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0026_phase1_product_persistence"
down_revision = "0025_nomi_product_taxonomy_v1"
branch_labels = None
depends_on = None

ATTRIBUTE_DATA_TYPES = (
    "text",
    "decimal",
    "integer",
    "boolean",
    "single_select",
    "multi_select",
    "measurement",
    "range",
    "structured",
)


def upgrade() -> None:
    op.create_table(
        "product_attribute_definition",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("attribute_code", sa.String(length=80), nullable=False, unique=True),
        sa.Column("data_type", sa.String(length=24), nullable=False),
        sa.Column("default_label", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("unit_dimension", sa.String(length=40), nullable=True),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("TRUE"),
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
            "attribute_code ~ '^[a-z][a-z0-9_]*$'",
            name="ck_product_attribute_definition_code",
        ),
        sa.CheckConstraint(
            "data_type IN (" + ", ".join(repr(value) for value in ATTRIBUTE_DATA_TYPES) + ")",
            name="ck_product_attribute_definition_data_type",
        ),
    )

    op.create_table(
        "product_category_attribute",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "category_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("gnb_product_category.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "attribute_definition_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_attribute_definition.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("template_version", sa.Integer(), nullable=False),
        sa.Column(
            "is_required",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "is_searchable",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "is_filterable",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "sort_order",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "validation_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("default_unit_code", sa.String(length=48), nullable=True),
        sa.Column(
            "is_variant_level",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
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
        sa.UniqueConstraint(
            "category_id",
            "attribute_definition_id",
            "template_version",
            name="uq_product_category_attribute_template",
        ),
        sa.CheckConstraint(
            "template_version > 0",
            name="ck_product_category_attribute_version_positive",
        ),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from",
            name="ck_product_category_attribute_validity",
        ),
    )
    op.create_index(
        "ix_product_category_attribute_lookup",
        "product_category_attribute",
        ["category_id", "template_version", "sort_order"],
    )

    op.create_table(
        "product_attribute_option",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "attribute_definition_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_attribute_definition.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("option_code", sa.String(length=80), nullable=False),
        sa.Column("default_label", sa.String(length=160), nullable=False),
        sa.Column(
            "sort_order",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("TRUE"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "attribute_definition_id",
            "option_code",
            name="uq_product_attribute_option_code",
        ),
        sa.CheckConstraint(
            "option_code <> ''",
            name="ck_product_attribute_option_code",
        ),
    )

    op.create_table(
        "product_attribute_value",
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
        sa.Column(
            "attribute_definition_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_attribute_definition.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("template_version", sa.Integer(), nullable=False),
        sa.Column("value_text", sa.Text(), nullable=True),
        sa.Column("value_numeric", sa.Numeric(20, 6), nullable=True),
        sa.Column("value_boolean", sa.Boolean(), nullable=True),
        sa.Column("value_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("unit_code", sa.String(length=48), nullable=True),
        sa.Column(
            "source_kind",
            sa.String(length=24),
            nullable=False,
            server_default="enterprise_entered",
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
            "variant_id IS NULL OR model_id IS NOT NULL",
            name="ck_product_attribute_value_variant_model",
        ),
        sa.CheckConstraint(
            "num_nonnulls(value_text, value_numeric, value_boolean, value_json) <= 1",
            name="ck_product_attribute_value_single_column",
        ),
        sa.CheckConstraint(
            "template_version > 0",
            name="ck_product_attribute_value_template_version",
        ),
        sa.CheckConstraint(
            "source_kind IN ('enterprise_entered', 'imported', 'derived')",
            name="ck_product_attribute_value_source_kind",
        ),
        sa.ForeignKeyConstraint(
            ["model_id", "product_id"],
            ["product_model.id", "product_model.product_id"],
            ondelete="RESTRICT",
            name="fk_product_attribute_value_model_product",
        ),
        sa.ForeignKeyConstraint(
            ["variant_id", "model_id"],
            ["product_variant.id", "product_variant.model_id"],
            ondelete="RESTRICT",
            name="fk_product_attribute_value_variant_model",
        ),
    )
    op.create_index(
        "uq_product_attribute_value_product",
        "product_attribute_value",
        ["product_id", "attribute_definition_id"],
        unique=True,
        postgresql_where=sa.text("model_id IS NULL AND variant_id IS NULL"),
    )
    op.create_index(
        "uq_product_attribute_value_model",
        "product_attribute_value",
        ["model_id", "attribute_definition_id"],
        unique=True,
        postgresql_where=sa.text("model_id IS NOT NULL AND variant_id IS NULL"),
    )
    op.create_index(
        "uq_product_attribute_value_variant",
        "product_attribute_value",
        ["variant_id", "attribute_definition_id"],
        unique=True,
        postgresql_where=sa.text("variant_id IS NOT NULL"),
    )

    op.create_table(
        "product_material",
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
        sa.Column("material_name", sa.String(length=160), nullable=False),
        sa.Column("material_role", sa.String(length=16), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column(
            "sort_order",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "source_kind",
            sa.String(length=24),
            nullable=False,
            server_default="enterprise_entered",
        ),
        sa.Column(
            "disclosure_scope",
            sa.String(length=24),
            nullable=False,
            server_default="private",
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
            "material_name <> ''",
            name="ck_product_material_name",
        ),
        sa.CheckConstraint(
            "material_role IN ('main', 'auxiliary')",
            name="ck_product_material_role",
        ),
        sa.CheckConstraint(
            "source_kind IN ('enterprise_entered', 'imported', 'derived')",
            name="ck_product_material_source_kind",
        ),
        sa.CheckConstraint(
            "disclosure_scope IN ('private', 'restricted', 'shared')",
            name="ck_product_material_disclosure_scope",
        ),
    )
    op.create_index(
        "ix_product_material_product",
        "product_material",
        ["product_id", "sort_order"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    for table in (
        "product_material",
        "product_attribute_value",
        "product_attribute_option",
        "product_category_attribute",
        "product_attribute_definition",
    ):
        count = bind.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one()
        if count:
            raise RuntimeError(
                "Product attributes and structured materials are forward-only once "
                f"{table} contains rows. Restore a verified backup or create a "
                "reviewed forward repair migration."
            )
    op.drop_table("product_material")
    op.drop_table("product_attribute_value")
    op.drop_table("product_attribute_option")
    op.drop_table("product_category_attribute")
    op.drop_table("product_attribute_definition")

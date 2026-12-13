"""Add factory-level OEM/ODM capability declarations.

A factory can self-declare that it offers OEM and/or ODM production. This is a
factory capability label: it is independent from an enterprise's business
roles and from the per-product production relation, and it is not a NOMI
certification. Declarations are attributed to the enterprise that filed them
so shared factories never mix authorship.

Revision ID: 0028_factory_oem_capability
Revises: 0027_nomi_phase1_merge_heads
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0028_factory_oem_capability"
down_revision = "0027_nomi_phase1_merge_heads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ``uq_enterprise_factory_relation_identity`` (0015) already lets the
    # declaration table prove that the relation, the declaring enterprise and
    # the factory all belong together.
    op.create_table(
        "factory_capability_declaration",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "factory_profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("factory_profile.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("capability_code", sa.String(length=16), nullable=False),
        sa.Column(
            "declaring_enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "enterprise_factory_relation_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "declaration_status",
            sa.String(length=16),
            nullable=False,
            server_default="active",
        ),
        sa.Column(
            "source_kind",
            sa.String(length=24),
            nullable=False,
            server_default="self_declared",
        ),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column(
            "declared_by_account_id",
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
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "capability_code IN ('oem', 'odm')",
            name="ck_factory_capability_code",
        ),
        sa.CheckConstraint(
            "declaration_status IN ('active', 'withdrawn')",
            name="ck_factory_capability_status",
        ),
        sa.CheckConstraint(
            "source_kind IN ('self_declared')",
            name="ck_factory_capability_source",
        ),
        sa.UniqueConstraint(
            "factory_profile_id",
            "capability_code",
            "declaring_enterprise_id",
            name="uq_factory_capability_identity",
        ),
        sa.ForeignKeyConstraint(
            [
                "enterprise_factory_relation_id",
                "declaring_enterprise_id",
                "factory_profile_id",
            ],
            [
                "enterprise_factory_relation.id",
                "enterprise_factory_relation.enterprise_id",
                "enterprise_factory_relation.factory_profile_id",
            ],
            ondelete="RESTRICT",
            name="fk_factory_capability_relation_identity",
        ),
    )
    op.create_index(
        "ix_factory_capability_active",
        "factory_capability_declaration",
        ["factory_profile_id", "capability_code"],
        postgresql_where=sa.text("declaration_status = 'active'"),
    )
    op.create_index(
        "ix_factory_capability_enterprise",
        "factory_capability_declaration",
        ["declaring_enterprise_id", "declaration_status"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    declarations = bind.execute(
        sa.text("SELECT count(*) FROM factory_capability_declaration")
    ).scalar_one()
    if declarations:
        raise RuntimeError(
            "Cannot downgrade while factory capability declarations exist: "
            f"{declarations} row(s). "
            "Restore a verified backup or write a reviewed forward repair migration."
        )

    op.drop_index(
        "ix_factory_capability_enterprise",
        table_name="factory_capability_declaration",
    )
    op.drop_index(
        "ix_factory_capability_active",
        table_name="factory_capability_declaration",
    )
    op.drop_table("factory_capability_declaration")

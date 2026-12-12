"""Add archive state to factory equipment and capacity records.

Equipment and capacity rows are production history: they must be retired by
archiving, never by physical deletion. This migration adds the lifecycle
columns (and the missing updated_at on capacity) that the maintenance API
uses for archive and optimistic locking.

Revision ID: 0026_factory_asset_maintenance
Revises: 0025_nomi_product_taxonomy_v1
"""

import sqlalchemy as sa

from alembic import op

revision = "0026_factory_asset_maintenance"
down_revision = "0025_nomi_product_taxonomy_v1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "factory_equipment_profile",
        sa.Column(
            "record_status",
            sa.String(length=24),
            nullable=False,
            server_default="active",
        ),
    )
    op.add_column(
        "factory_equipment_profile",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_factory_equipment_record_status",
        "factory_equipment_profile",
        "record_status IN ('active', 'archived')",
    )
    op.create_index(
        "ix_factory_equipment_active",
        "factory_equipment_profile",
        ["factory_profile_id"],
        postgresql_where=sa.text("record_status = 'active'"),
    )

    op.add_column(
        "factory_capacity_record",
        sa.Column(
            "record_status",
            sa.String(length=24),
            nullable=False,
            server_default="active",
        ),
    )
    op.add_column(
        "factory_capacity_record",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "factory_capacity_record",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_check_constraint(
        "ck_factory_capacity_record_status",
        "factory_capacity_record",
        "record_status IN ('active', 'archived')",
    )
    op.create_index(
        "ix_factory_capacity_active",
        "factory_capacity_record",
        ["factory_profile_id"],
        postgresql_where=sa.text("record_status = 'active'"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    archived_equipment = bind.execute(
        sa.text(
            "SELECT count(*) FROM factory_equipment_profile "
            "WHERE record_status = 'archived'"
        )
    ).scalar_one()
    archived_capacity = bind.execute(
        sa.text(
            "SELECT count(*) FROM factory_capacity_record "
            "WHERE record_status = 'archived'"
        )
    ).scalar_one()
    if archived_equipment or archived_capacity:
        raise RuntimeError(
            "Cannot downgrade while archived factory assets exist: "
            f"{archived_equipment} equipment row(s), "
            f"{archived_capacity} capacity row(s). "
            "Restore a verified backup or write a reviewed forward repair migration."
        )

    op.drop_index("ix_factory_capacity_active", table_name="factory_capacity_record")
    op.drop_constraint(
        "ck_factory_capacity_record_status",
        "factory_capacity_record",
        type_="check",
    )
    op.drop_column("factory_capacity_record", "updated_at")
    op.drop_column("factory_capacity_record", "archived_at")
    op.drop_column("factory_capacity_record", "record_status")

    op.drop_index(
        "ix_factory_equipment_active",
        table_name="factory_equipment_profile",
    )
    op.drop_constraint(
        "ck_factory_equipment_record_status",
        "factory_equipment_profile",
        type_="check",
    )
    op.drop_column("factory_equipment_profile", "archived_at")
    op.drop_column("factory_equipment_profile", "record_status")

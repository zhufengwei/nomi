"""Enforce factory asset ownership across facilities, processes and capacity.

Revision ID: 0017_factory_assets
Revises: 0016_message_identity

The initial schema linked equipment, production lines, process-equipment
bridges and capacity records to factories with independent foreign keys. That
allowed direct SQL to attach a facility, equipment item, line or product to a
different factory than the one the parent record belonged to.

This migration adds composite keys and foreign keys so each child record carries
the same factory identity as its parent. Active/current status remains a service
layer concern; constraints guarantee ownership identity, not operational state.
"""

import sqlalchemy as sa

from alembic import op

revision = "0017_factory_assets"
down_revision = "0016_message_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    duplicate_facilities = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM (
                SELECT factory_profile_id, facility_id
                FROM factory_profile_facility
                GROUP BY factory_profile_id, facility_id
                HAVING count(*) > 1
            ) AS duplicates
            """
        )
    ).scalar_one()
    if duplicate_facilities:
        raise RuntimeError(
            "Cannot add factory/facility unique identity: "
            f"{duplicate_facilities} pair(s) have multiple relation rows. "
            "Run backend/scripts/audit_factory_asset_identity.sql and reconcile."
        )

    unlinked_equipment_facilities = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM factory_equipment_profile AS equipment
            WHERE equipment.facility_id IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM factory_profile_facility AS link
                  WHERE link.factory_profile_id = equipment.factory_profile_id
                    AND link.facility_id = equipment.facility_id
              )
            """
        )
    ).scalar_one()
    unlinked_line_facilities = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM factory_production_line AS line
            WHERE line.facility_id IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM factory_profile_facility AS link
                  WHERE link.factory_profile_id = line.factory_profile_id
                    AND link.facility_id = line.facility_id
              )
            """
        )
    ).scalar_one()
    if unlinked_equipment_facilities or unlinked_line_facilities:
        raise RuntimeError(
            "Cannot enforce factory/facility identity: "
            f"{unlinked_equipment_facilities} equipment row(s) and "
            f"{unlinked_line_facilities} production line row(s) reference an "
            "unlinked facility. Run backend/scripts/audit_factory_asset_identity.sql."
        )

    op.create_unique_constraint(
        "uq_factory_profile_facility_pair",
        "factory_profile_facility",
        ["factory_profile_id", "facility_id"],
    )
    op.create_unique_constraint(
        "uq_factory_equipment_identity",
        "factory_equipment_profile",
        ["id", "factory_profile_id"],
    )
    op.create_unique_constraint(
        "uq_factory_process_capability_identity",
        "factory_process_capability",
        ["id", "factory_profile_id"],
    )
    op.create_unique_constraint(
        "uq_factory_production_line_identity",
        "factory_production_line",
        ["id", "factory_profile_id"],
    )
    op.create_unique_constraint(
        "uq_product_factory_relation_factory_identity",
        "product_factory_relation",
        ["id", "product_id", "factory_profile_id"],
    )
    op.create_foreign_key(
        "fk_factory_equipment_facility",
        "factory_equipment_profile",
        "factory_profile_facility",
        ["factory_profile_id", "facility_id"],
        ["factory_profile_id", "facility_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_factory_production_line_facility",
        "factory_production_line",
        "factory_profile_facility",
        ["factory_profile_id", "facility_id"],
        ["factory_profile_id", "facility_id"],
        ondelete="RESTRICT",
    )

    op.add_column(
        "factory_process_equipment",
        sa.Column("factory_profile_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE factory_process_equipment AS fpe
            SET factory_profile_id = fpc.factory_profile_id
            FROM factory_process_capability AS fpc
            WHERE fpc.id = fpe.process_capability_id
            """
        )
    )
    process_mismatches = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM factory_process_equipment AS fpe
            JOIN factory_equipment_profile AS fep
              ON fep.id = fpe.equipment_profile_id
            WHERE fpe.factory_profile_id IS NULL
               OR fep.factory_profile_id <> fpe.factory_profile_id
            """
        )
    ).scalar_one()
    if process_mismatches:
        raise RuntimeError(
            "Cannot enforce process-equipment factory identity: "
            f"{process_mismatches} bridge row(s) cross factories or lack a capability. "
            "Run backend/scripts/audit_factory_asset_identity.sql and reconcile."
        )
    op.alter_column("factory_process_equipment", "factory_profile_id", nullable=False)
    op.create_foreign_key(
        "fk_process_equipment_capability_factory",
        "factory_process_equipment",
        "factory_process_capability",
        ["process_capability_id", "factory_profile_id"],
        ["id", "factory_profile_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_process_equipment_equipment_factory",
        "factory_process_equipment",
        "factory_equipment_profile",
        ["equipment_profile_id", "factory_profile_id"],
        ["id", "factory_profile_id"],
        ondelete="RESTRICT",
    )

    op.add_column(
        "factory_capacity_record",
        sa.Column("product_factory_relation_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE factory_capacity_record AS cr
            SET product_factory_relation_id = (
                SELECT pfr.id
                FROM product_factory_relation AS pfr
                WHERE pfr.product_id = cr.product_id
                  AND pfr.factory_profile_id = cr.factory_profile_id
                ORDER BY pfr.created_at, pfr.id
                LIMIT 1
            )
            WHERE cr.product_id IS NOT NULL
            """
        )
    )
    capacity_mismatches = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM factory_capacity_record
            WHERE product_id IS NOT NULL
              AND product_factory_relation_id IS NULL
            """
        )
    ).scalar_one()
    if capacity_mismatches:
        raise RuntimeError(
            "Cannot enforce capacity product/factory identity: "
            f"{capacity_mismatches} capacity row(s) have no matching product factory relation. "
            "Run backend/scripts/audit_factory_asset_identity.sql and reconcile."
        )
    capacity_line_mismatches = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM factory_capacity_record AS cr
            JOIN factory_production_line AS line ON line.id = cr.production_line_id
            WHERE line.factory_profile_id <> cr.factory_profile_id
            """
        )
    ).scalar_one()
    if capacity_line_mismatches:
        raise RuntimeError(
            "Cannot enforce capacity line/factory identity: "
            f"{capacity_line_mismatches} capacity row(s) reference a line from another factory. "
            "Run backend/scripts/audit_factory_asset_identity.sql and reconcile."
        )
    op.create_check_constraint(
        "ck_factory_capacity_product_relation_pair",
        "factory_capacity_record",
        "(product_id IS NULL AND product_factory_relation_id IS NULL) "
        "OR (product_id IS NOT NULL AND product_factory_relation_id IS NOT NULL)",
    )
    op.create_foreign_key(
        "fk_factory_capacity_product_relation",
        "factory_capacity_record",
        "product_factory_relation",
        ["product_factory_relation_id", "product_id", "factory_profile_id"],
        ["id", "product_id", "factory_profile_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_factory_capacity_production_line",
        "factory_capacity_record",
        "factory_production_line",
        ["production_line_id", "factory_profile_id"],
        ["id", "factory_profile_id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_factory_capacity_product_relation",
        "factory_capacity_record",
        ["product_factory_relation_id"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "Factory asset identity is forward-only. Restore a verified backup or "
        "create a reviewed forward repair migration."
    )

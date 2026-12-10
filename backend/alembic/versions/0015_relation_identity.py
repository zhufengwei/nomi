"""Persist enterprise and factory-relation identity for product and group production.

Revision ID: 0015_relation_identity
Revises: 0014_asset_ownership_scope

The initial catalog stored product_factory_relation as a product/factory pair
without the enterprise or the specific enterprise_factory_relation that
authorized it. group_production likewise stored only the product/factory pair.
That allowed direct SQL to create combinations the API would never create and
left historical group productions without a traceable relation identity.

This migration is additive. It backfills exactly one deterministic relation
identity when one exists, refuses to guess when the historical row is
ambiguous or orphaned, then enforces the identity with composite foreign keys.
"""

import sqlalchemy as sa

from alembic import op

revision = "0015_relation_identity"
down_revision = "0014_asset_ownership_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    op.add_column(
        "product_factory_relation",
        sa.Column("enterprise_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "product_factory_relation",
        sa.Column("enterprise_factory_relation_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE product_factory_relation AS pfr
            SET enterprise_id = p.enterprise_id
            FROM product AS p
            WHERE p.id = pfr.product_id
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE product_factory_relation AS pfr
            SET enterprise_factory_relation_id = (
                SELECT efr.id
                FROM enterprise_factory_relation AS efr
                WHERE efr.enterprise_id = pfr.enterprise_id
                  AND efr.factory_profile_id = pfr.factory_profile_id
                ORDER BY efr.created_at, efr.id
                LIMIT 1
            )
            """
        )
    )

    relation_orphans = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM product_factory_relation
            WHERE enterprise_id IS NULL
               OR enterprise_factory_relation_id IS NULL
            """
        )
    ).scalar_one()
    if relation_orphans:
        raise RuntimeError(
            "Cannot enforce product_factory_relation identity: "
            f"{relation_orphans} row(s) have no matching enterprise factory relation. "
            "Run backend/scripts/audit_relation_identity.sql and reconcile before retrying."
        )

    op.alter_column("product_factory_relation", "enterprise_id", nullable=False)
    op.alter_column(
        "product_factory_relation",
        "enterprise_factory_relation_id",
        nullable=False,
    )
    op.create_unique_constraint(
        "uq_enterprise_factory_relation_identity",
        "enterprise_factory_relation",
        ["id", "enterprise_id", "factory_profile_id"],
    )
    op.create_unique_constraint(
        "uq_product_factory_relation_identity",
        "product_factory_relation",
        ["id", "product_id", "factory_profile_id", "enterprise_id"],
    )
    op.create_foreign_key(
        "fk_product_factory_relation_product_enterprise",
        "product_factory_relation",
        "product",
        ["product_id", "enterprise_id"],
        ["id", "enterprise_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_product_factory_relation_enterprise_relation",
        "product_factory_relation",
        "enterprise_factory_relation",
        ["enterprise_factory_relation_id", "enterprise_id", "factory_profile_id"],
        ["id", "enterprise_id", "factory_profile_id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_product_factory_relation_enterprise",
        "product_factory_relation",
        ["enterprise_id", "relation_status"],
    )

    op.add_column(
        "group_production",
        sa.Column("product_factory_relation_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE group_production AS gp
            SET product_factory_relation_id = (
                SELECT pfr.id
                FROM product_factory_relation AS pfr
                WHERE pfr.product_id = gp.product_id
                  AND pfr.factory_profile_id = gp.factory_profile_id
                  AND pfr.enterprise_id = gp.enterprise_id
                ORDER BY pfr.created_at, pfr.id
                LIMIT 1
            )
            """
        )
    )
    group_orphans = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM group_production
            WHERE product_factory_relation_id IS NULL
            """
        )
    ).scalar_one()
    if group_orphans:
        raise RuntimeError(
            "Cannot enforce group_production relation identity: "
            f"{group_orphans} row(s) have no matching product factory relation. "
            "Run backend/scripts/audit_relation_identity.sql and reconcile before retrying."
        )

    op.alter_column("group_production", "product_factory_relation_id", nullable=False)
    op.create_foreign_key(
        "fk_group_production_product_factory_relation",
        "group_production",
        "product_factory_relation",
        [
            "product_factory_relation_id",
            "product_id",
            "factory_profile_id",
            "enterprise_id",
        ],
        ["id", "product_id", "factory_profile_id", "enterprise_id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_group_production_product_factory_relation",
        "group_production",
        ["product_factory_relation_id"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "Relation identity is forward-only. Restore a verified backup or create "
        "a reviewed forward repair migration."
    )

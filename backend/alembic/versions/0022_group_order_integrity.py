"""Enforce group production order participant/group/buyer identity.

Revision ID: 0022_group_order_integrity
Revises: 0021_product_image_asset
"""

import sqlalchemy as sa

from alembic import op

revision = "0022_group_order_integrity"
down_revision = "0021_product_image_asset"
branch_labels = None
depends_on = None


_PRECHECK_SQL = """
SELECT o.id::text AS order_id,
       o.participant_id::text AS participant_id,
       o.group_production_id::text AS order_group_id,
       p.group_production_id::text AS participant_group_id,
       o.buyer_enterprise_id::text AS order_buyer_id,
       p.buyer_enterprise_id::text AS participant_buyer_id
FROM group_production_order AS o
JOIN group_production_participant AS p ON p.id = o.participant_id
WHERE o.group_production_id IS DISTINCT FROM p.group_production_id
   OR o.buyer_enterprise_id IS DISTINCT FROM p.buyer_enterprise_id
ORDER BY o.id
"""


def _assert_order_participant_consistency(bind: sa.Connection) -> None:
    rows = bind.execute(sa.text(_PRECHECK_SQL)).mappings().all()
    if not rows:
        return
    details = "; ".join(
        "order={order_id} participant={participant_id} "
        "order_group={order_group_id} participant_group={participant_group_id} "
        "order_buyer={order_buyer_id} participant_buyer={participant_buyer_id}".format(
            **row
        )
        for row in rows[:50]
    )
    suffix = "" if len(rows) <= 50 else f" (showing first 50 of {len(rows)})"
    raise RuntimeError(
        f"Cannot enforce group production order identity: {len(rows)} order(s) have "
        "participant/group/buyer mismatches. The migration will not guess a repair; "
        f"resolve these rows explicitly before retrying. Conflicts: {details}{suffix}"
    )


def upgrade() -> None:
    bind = op.get_bind()
    _assert_order_participant_consistency(bind)
    op.create_unique_constraint(
        "uq_group_production_participant_order_identity",
        "group_production_participant",
        ["id", "group_production_id", "buyer_enterprise_id"],
    )
    op.create_foreign_key(
        "fk_group_production_order_participant_identity",
        "group_production_order",
        "group_production_participant",
        ["participant_id", "group_production_id", "buyer_enterprise_id"],
        ["id", "group_production_id", "buyer_enterprise_id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    raise RuntimeError(
        "Group production order identity is forward-only. Restore a verified "
        "backup or create a reviewed forward repair migration."
    )

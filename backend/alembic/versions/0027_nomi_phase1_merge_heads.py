"""Reconcile the two Phase 1 0026 heads into a single migration head.

PR #21 (``0026_phase1_product_persistence``) and PR #24
(``0026_factory_asset_maintenance``) both branch from
``0025_nomi_product_taxonomy_v1``. Each is valid on its own branch, but
applying both leaves Alembic with two heads and ``upgrade head`` fails.

This merge revision is intentionally empty: it adds no schema of its own and
only joins the two independent 0026 branches. The original migrations are not
rewritten, so both delivered branches stay reproducible.

Revision ID: 0027_nomi_phase1_merge_heads
Revises: 0026_phase1_product_persistence, 0026_factory_asset_maintenance
"""

revision = "0027_nomi_phase1_merge_heads"
down_revision = (
    "0026_phase1_product_persistence",
    "0026_factory_asset_maintenance",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Both parent revisions are applied before this point."""


def downgrade() -> None:
    """Unmerging simply lets each parent downgrade its own schema."""

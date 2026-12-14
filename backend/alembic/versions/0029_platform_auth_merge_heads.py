"""Reconcile the PR #48 platform-admin migration with the Logto/workbench chain.

PR #48 adds ``0014_platform_admin_console`` as a sibling of the workbench
branch's ``0014_asset_ownership_scope`` and its descendants through
``0028_factory_oem_capability``. Applying both branches without a merge
revision leaves Alembic with two heads and breaks ``alembic upgrade head``.

This merge revision is intentionally empty: it adds no schema of its own and
only joins the two independent heads. Neither branch's migrations are
rewritten or renumbered, so both delivered branches stay reproducible.

Revision ID: 0029_platform_auth_merge_heads
Revises: 0028_factory_oem_capability, 0014_platform_admin_console
"""

revision = "0029_platform_auth_merge_heads"
down_revision = (
    "0028_factory_oem_capability",
    "0014_platform_admin_console",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Both parent revisions are applied before this point."""


def downgrade() -> None:
    """Unmerging simply lets each parent downgrade its own schema."""

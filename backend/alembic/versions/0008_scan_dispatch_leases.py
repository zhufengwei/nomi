"""Add bounded dispatch leases for durable scanner delivery retries.

Revision ID: 0008_scan_dispatch_leases
Revises: 0007_scan_job_verdict

The same scan attempt retains its idempotency key across delivery retries.
Expired leases can be reclaimed after worker crashes without creating a
second scan attempt or allowing an expired callback to approve an attachment.
"""

import sqlalchemy as sa

from alembic import op

revision = "0008_scan_dispatch_leases"
down_revision = "0007_scan_job_verdict"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "supplier_attachment_scan_job",
        sa.Column("dispatch_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "supplier_attachment_scan_job",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "supplier_attachment_scan_job",
        sa.Column("last_dispatch_error", sa.String(length=240), nullable=True),
    )
    # Legacy submitted rows have no lease and must be safely redelivered.
    op.execute(
        """
        UPDATE supplier_attachment_scan_job
        SET status = 'queued', lease_expires_at = NULL, updated_at = now()
        WHERE status = 'submitted'
        """
    )
    op.create_check_constraint(
        "ck_supplier_scan_job_dispatch_attempts",
        "supplier_attachment_scan_job",
        "dispatch_attempts >= 0",
    )
    op.create_check_constraint(
        "ck_supplier_scan_job_submitted_lease",
        "supplier_attachment_scan_job",
        "(status = 'submitted' AND lease_expires_at IS NOT NULL) "
        "OR (status <> 'submitted' AND lease_expires_at IS NULL)",
    )
    op.create_index(
        "ix_supplier_scan_job_lease_expiry",
        "supplier_attachment_scan_job",
        ["lease_expires_at", "created_at"],
        postgresql_where=sa.text("status = 'submitted'"),
    )


def downgrade() -> None:
    raise RuntimeError(
        "Scanner dispatch leases are forward-only because they govern durable "
        "delivery and retry evidence. Restore a verified backup or use a "
        "reviewed forward repair migration."
    )

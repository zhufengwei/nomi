"""Add immutable file-asset links and verification metadata to application attachments.

Revision ID: 0003_attachment_metadata
Revises: 0002_platform_ops_auth

Forward-only: existing attachment rows are preserved and marked legacy_unverified.
No object-storage provider or upload endpoint is introduced by this migration.
"""

import sqlalchemy as sa

from alembic import op

revision = "0003_attachment_metadata"
down_revision = "0002_platform_ops_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "supplier_application_attachment",
        sa.Column("file_asset_id", sa.UUID(), nullable=True),
    )
    op.add_column(
        "supplier_application_attachment",
        sa.Column("file_asset_version_id", sa.UUID(), nullable=True),
    )
    op.add_column(
        "supplier_application_attachment",
        sa.Column(
            "attachment_category",
            sa.String(length=40),
            nullable=False,
            server_default="legacy_unknown",
        ),
    )
    op.add_column(
        "supplier_application_attachment",
        sa.Column(
            "attachment_status",
            sa.String(length=24),
            nullable=False,
            server_default="legacy_unverified",
        ),
    )
    op.add_column(
        "supplier_application_attachment",
        sa.Column("declared_mime_type", sa.String(length=160), nullable=True),
    )
    op.add_column(
        "supplier_application_attachment",
        sa.Column("detected_mime_type", sa.String(length=160), nullable=True),
    )
    op.add_column(
        "supplier_application_attachment",
        sa.Column("sha256", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "supplier_application_attachment",
        sa.Column(
            "scan_status",
            sa.String(length=20),
            nullable=False,
            server_default="unknown",
        ),
    )
    op.add_column(
        "supplier_application_attachment",
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "supplier_application_attachment",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "supplier_application_attachment",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_foreign_key(
        "fk_supplier_attachment_file_asset",
        "supplier_application_attachment",
        "file_asset",
        ["file_asset_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_supplier_attachment_file_asset_version",
        "supplier_application_attachment",
        "file_asset_version",
        ["file_asset_version_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    # A version must belong to the same asset linked by the attachment.
    # The two nullable IDs alone are not sufficient: independent foreign keys
    # would otherwise permit an attachment to pair asset A with version of B.
    op.create_unique_constraint(
        "uq_file_asset_version_id_asset",
        "file_asset_version",
        ["id", "file_asset_id"],
    )
    op.create_foreign_key(
        "fk_supplier_attachment_asset_version_pair",
        "supplier_application_attachment",
        "file_asset_version",
        ["file_asset_version_id", "file_asset_id"],
        ["id", "file_asset_id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_supplier_attachment_asset_version_pair",
        "supplier_application_attachment",
        "(file_asset_id IS NULL) = (file_asset_version_id IS NULL)",
    )
    op.create_check_constraint(
        "ck_supplier_attachment_status",
        "supplier_application_attachment",
        "attachment_status IN "
        "('pending_validation', 'available', 'quarantined', 'rejected', "
        "'deleted', 'legacy_unverified')",
    )
    op.create_check_constraint(
        "ck_supplier_attachment_scan_status",
        "supplier_application_attachment",
        "scan_status IN "
        "('not_scanned', 'pending', 'clean', 'infected', 'error', 'unknown')",
    )
    op.create_check_constraint(
        "ck_supplier_attachment_sha256",
        "supplier_application_attachment",
        "sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$'",
    )
    op.create_check_constraint(
        "ck_supplier_attachment_expiry",
        "supplier_application_attachment",
        "expires_at IS NULL OR expires_at >= created_at",
    )

    op.create_index(
        "ix_supplier_attachment_file_asset",
        "supplier_application_attachment",
        ["file_asset_id", "file_asset_version_id"],
    )
    op.create_index(
        "ix_supplier_attachment_status",
        "supplier_application_attachment",
        ["attachment_status", "scan_status", "created_at"],
    )

    # Preserve legacy meaning for rows already present. New application code
    # must explicitly set category/status when creating a new attachment.
    op.alter_column(
        "supplier_application_attachment",
        "attachment_category",
        server_default="general",
    )
    op.alter_column(
        "supplier_application_attachment",
        "attachment_status",
        server_default="pending_validation",
    )
    op.alter_column(
        "supplier_application_attachment",
        "scan_status",
        server_default="pending",
    )


def downgrade() -> None:
    raise RuntimeError(
        "Attachment metadata is forward-only. Restore a verified backup "
        "or create a reviewed forward repair migration."
    )

"""Add short-lived, single-use supplier attachment upload intents.

Revision ID: 0004_supplier_upload_intents
Revises: 0003_attachment_metadata

The table stores only a SHA-256 hash of the bearer upload token. The raw token
is returned once by the future API and must never be persisted or logged.
"""

import sqlalchemy as sa

from alembic import op

revision = "0004_supplier_upload_intents"
down_revision = "0003_attachment_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "file_asset_ownership_scope_check",
        "file_asset",
        type_="check",
    )
    op.create_check_constraint(
        "ck_file_asset_ownership_scope",
        "file_asset",
        "ownership_scope IN ('enterprise_owned', 'applicant_owned', 'operator_private', "
        "'platform_managed', 'sourced_external')",
    )
    op.create_table(
        "supplier_attachment_upload_intent",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("application_id", sa.UUID(), nullable=False),
        sa.Column("created_by_account_id", sa.UUID(), nullable=False),
        sa.Column("step_code", sa.String(length=32), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("token_sha256", sa.String(length=64), nullable=False),
        sa.Column("original_filename", sa.String(length=500), nullable=False),
        sa.Column("declared_mime_type", sa.String(length=160), nullable=False),
        sa.Column("expected_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("expected_sha256", sa.String(length=64), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "step_code IN ('enterprise', 'factory', 'products', "
            "'equipment_capacity', 'quality_qualification', 'site_media')",
            name="ck_supplier_upload_intent_step",
        ),
        sa.CheckConstraint(
            "storage_key <> '' AND storage_key !~ '(^/|\\\\|(^|/)\\.\\.?(/|$))'",
            name="ck_supplier_upload_intent_storage_key",
        ),
        sa.CheckConstraint(
            "token_sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_supplier_upload_intent_token_hash",
        ),
        sa.CheckConstraint(
            "expected_sha256 IS NULL OR expected_sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_supplier_upload_intent_expected_hash",
        ),
        sa.CheckConstraint(
            "expected_size_bytes > 0",
            name="ck_supplier_upload_intent_expected_size",
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_supplier_upload_intent_expiry",
        ),
        sa.CheckConstraint(
            "consumed_at IS NULL OR revoked_at IS NULL",
            name="ck_supplier_upload_intent_single_terminal_state",
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["supplier_application.id"],
            name="fk_supplier_upload_intent_application",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_account_id"],
            ["user_account.id"],
            name="fk_supplier_upload_intent_creator",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_supplier_attachment_upload_intent"),
        sa.UniqueConstraint("storage_key", name="uq_supplier_upload_intent_storage_key"),
        sa.UniqueConstraint("token_sha256", name="uq_supplier_upload_intent_token_hash"),
    )
    op.create_index(
        "ix_supplier_upload_intent_application",
        "supplier_attachment_upload_intent",
        ["application_id", "created_at"],
    )
    op.create_index(
        "ix_supplier_upload_intent_expiry",
        "supplier_attachment_upload_intent",
        ["expires_at"],
        postgresql_where=sa.text("consumed_at IS NULL AND revoked_at IS NULL"),
    )


def downgrade() -> None:
    raise RuntimeError(
        "Upload intents are security evidence and this migration is forward-only. "
        "Restore a verified backup or create a reviewed forward repair migration."
    )

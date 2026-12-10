"""Add durable malware scan job and callback replay ledger.

Revision ID: 0006_attachment_scan_jobs
Revises: 0005_upload_intent_link

The ledger binds every provider verdict to one immutable attachment version
and checksum. It records callback event IDs durably so a future endpoint can
reject replayed callbacks. This migration does not enable scanning or mark
existing attachments clean.
"""

import sqlalchemy as sa

from alembic import op

revision = "0006_attachment_scan_jobs"
down_revision = "0005_upload_intent_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_supplier_attachment_id_asset_version",
        "supplier_application_attachment",
        ["id", "file_asset_version_id"],
    )
    op.create_table(
        "supplier_attachment_scan_job",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("attachment_id", sa.UUID(), nullable=False),
        sa.Column("file_asset_version_id", sa.UUID(), nullable=False),
        sa.Column("object_sha256", sa.String(length=64), nullable=False),
        sa.Column("provider_id", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="queued"),
        sa.Column("attempt_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column("callback_event_id", sa.String(length=160), nullable=True),
        sa.Column("callback_received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("callback_timestamp", sa.BigInteger(), nullable=True),
        sa.Column("callback_body_sha256", sa.String(length=64), nullable=True),
        sa.Column("verdict", sa.String(length=20), nullable=True),
        sa.Column("failure_code", sa.String(length=80), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "object_sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_supplier_scan_job_object_sha256",
        ),
        sa.CheckConstraint(
            "callback_body_sha256 IS NULL OR callback_body_sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_supplier_scan_job_callback_sha256",
        ),
        sa.CheckConstraint(
            "provider_id <> '' AND idempotency_key <> ''",
            name="ck_supplier_scan_job_identity",
        ),
        sa.CheckConstraint(
            "attempt_number > 0",
            name="ck_supplier_scan_job_attempt",
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'submitted', 'clean', 'infected', 'error', 'cancelled')",
            name="ck_supplier_scan_job_status",
        ),
        sa.CheckConstraint(
            "verdict IS NULL OR verdict IN ('clean', 'malicious', 'error')",
            name="ck_supplier_scan_job_verdict",
        ),
        sa.CheckConstraint(
            "(status = 'clean' AND verdict = 'clean') OR "
            "(status = 'infected' AND verdict = 'malicious') OR "
            "(status NOT IN ('clean', 'infected'))",
            name="ck_supplier_scan_job_terminal_verdict",
        ),
        sa.CheckConstraint(
            "(callback_event_id IS NULL AND callback_received_at IS NULL "
            "AND callback_timestamp IS NULL AND callback_body_sha256 IS NULL) OR "
            "(callback_event_id IS NOT NULL AND callback_received_at IS NOT NULL "
            "AND callback_timestamp IS NOT NULL AND callback_body_sha256 IS NOT NULL)",
            name="ck_supplier_scan_job_callback_evidence",
        ),
        sa.ForeignKeyConstraint(
            ["attachment_id", "file_asset_version_id"],
            ["supplier_application_attachment.id", "supplier_application_attachment.file_asset_version_id"],
            name="fk_supplier_scan_job_attachment_version_pair",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_supplier_attachment_scan_job"),
        sa.UniqueConstraint("idempotency_key", name="uq_supplier_scan_job_idempotency"),
        sa.UniqueConstraint("callback_event_id", name="uq_supplier_scan_job_callback_event"),
        sa.UniqueConstraint(
            "attachment_id",
            "file_asset_version_id",
            "attempt_number",
            name="uq_supplier_scan_job_attachment_attempt",
        ),
    )
    op.create_index(
        "ix_supplier_scan_job_dispatch",
        "supplier_attachment_scan_job",
        ["status", "created_at"],
        postgresql_where=sa.text("status IN ('queued', 'error')"),
    )
    op.create_index(
        "ix_supplier_scan_job_attachment",
        "supplier_attachment_scan_job",
        ["attachment_id", "file_asset_version_id", "created_at"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "Scan jobs and callback replay evidence are forward-only. Restore a "
        "verified backup or create a reviewed forward repair migration."
    )

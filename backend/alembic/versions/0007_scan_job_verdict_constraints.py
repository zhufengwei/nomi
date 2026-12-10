"""Tighten scan-job identity and terminal verdict consistency.

Revision ID: 0007_scan_job_verdict
Revises: 0006_attachment_scan_jobs

This is a forward schema hardening migration. It rejects blank provider and
idempotency identities, contradictory verdict/status pairs, and terminal
results that lack durable callback evidence.
"""

from alembic import op

revision = "0007_scan_job_verdict"
down_revision = "0006_attachment_scan_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_supplier_scan_job_identity",
        "supplier_attachment_scan_job",
        type_="check",
    )
    op.create_check_constraint(
        "ck_supplier_scan_job_identity",
        "supplier_attachment_scan_job",
        "length(btrim(provider_id)) > 0 "
        "AND length(btrim(idempotency_key)) > 0 "
        "AND (callback_event_id IS NULL OR length(btrim(callback_event_id)) > 0)",
    )
    op.drop_constraint(
        "ck_supplier_scan_job_terminal_verdict",
        "supplier_attachment_scan_job",
        type_="check",
    )
    op.create_check_constraint(
        "ck_supplier_scan_job_terminal_verdict",
        "supplier_attachment_scan_job",
        "("
        "status = 'clean' AND verdict = 'clean' "
        "AND callback_event_id IS NOT NULL"
        ") OR ("
        "status = 'infected' AND verdict = 'malicious' "
        "AND callback_event_id IS NOT NULL"
        ") OR ("
        "status IN ('queued', 'submitted', 'cancelled') AND verdict IS NULL"
        ") OR ("
        "status = 'error' AND verdict IN ('error', NULL)"
        ")",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_supplier_scan_job_terminal_verdict",
        "supplier_attachment_scan_job",
        type_="check",
    )
    op.create_check_constraint(
        "ck_supplier_scan_job_terminal_verdict",
        "supplier_attachment_scan_job",
        "(status = 'clean' AND verdict = 'clean') OR "
        "(status = 'infected' AND verdict = 'malicious') OR "
        "(status NOT IN ('clean', 'infected'))",
    )
    op.drop_constraint(
        "ck_supplier_scan_job_identity",
        "supplier_attachment_scan_job",
        type_="check",
    )
    op.create_check_constraint(
        "ck_supplier_scan_job_identity",
        "supplier_attachment_scan_job",
        "provider_id <> '' AND idempotency_key <> ''",
    )

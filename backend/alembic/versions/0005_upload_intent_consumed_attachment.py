"""Link consumed upload intents to their single created attachment.

Revision ID: 0005_upload_intent_link
Revises: 0004_supplier_upload_intents
"""

import sqlalchemy as sa

from alembic import op

revision = "0005_upload_intent_link"
down_revision = "0004_supplier_upload_intents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "supplier_attachment_upload_intent",
        sa.Column("consumed_attachment_id", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        "fk_supplier_upload_intent_consumed_attachment",
        "supplier_attachment_upload_intent",
        "supplier_application_attachment",
        ["consumed_attachment_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_supplier_upload_intent_consumed_attachment",
        "supplier_attachment_upload_intent",
        ["consumed_attachment_id"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "Consumed upload-intent links are security evidence and this migration "
        "is forward-only. Restore a verified backup or create a reviewed "
        "forward repair migration."
    )

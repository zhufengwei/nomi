"""Add platform-internal cooperation conversations and inbox read state.

Revision ID: 0010_platform_messages
Revises: 0009_factory_directory

Conversation records are platform-internal business messages. External web-search
findings and AI-inferred intentions are not stored as conversations.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0010_platform_messages"
down_revision = "0009_factory_directory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_conversation",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("conversation_type", sa.String(length=40), nullable=False),
        sa.Column("subject", sa.String(length=240), nullable=False),
        sa.Column(
            "initiator_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "initiator_enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "recipient_enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default="open",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "conversation_type IN ('cooperation_request', 'purchase_inquiry', "
            "'sourcing_request', 'group_production_invitation', 'system_notification')",
            name="ck_platform_conversation_type",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'accepted', 'declined', 'closed')",
            name="ck_platform_conversation_status",
        ),
        sa.CheckConstraint(
            "length(btrim(subject)) BETWEEN 1 AND 240",
            name="ck_platform_conversation_subject_length",
        ),
        sa.CheckConstraint(
            "(conversation_type = 'system_notification' "
            "AND initiator_account_id IS NULL AND initiator_enterprise_id IS NULL) "
            "OR (conversation_type <> 'system_notification' "
            "AND initiator_account_id IS NOT NULL AND initiator_enterprise_id IS NOT NULL)",
            name="ck_platform_conversation_initiator",
        ),
        sa.CheckConstraint(
            "initiator_enterprise_id IS NULL "
            "OR initiator_enterprise_id <> recipient_enterprise_id",
            name="ck_platform_conversation_not_self",
        ),
    )
    op.create_index(
        "ix_platform_conversation_recipient",
        "platform_conversation",
        ["recipient_enterprise_id", "updated_at"],
    )
    op.create_index(
        "ix_platform_conversation_initiator",
        "platform_conversation",
        ["initiator_enterprise_id", "updated_at"],
    )

    op.create_table(
        "platform_message",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("platform_conversation.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("sender_kind", sa.String(length=12), nullable=False),
        sa.Column(
            "sender_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "sender_enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("system_source", sa.String(length=80), nullable=True),
        sa.Column("message_type", sa.String(length=40), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "sender_kind IN ('user', 'system')",
            name="ck_platform_message_sender_kind",
        ),
        sa.CheckConstraint(
            "(sender_kind = 'user' AND sender_account_id IS NOT NULL "
            "AND sender_enterprise_id IS NOT NULL AND system_source IS NULL) "
            "OR (sender_kind = 'system' AND sender_account_id IS NULL "
            "AND sender_enterprise_id IS NULL AND system_source IS NOT NULL)",
            name="ck_platform_message_sender_identity",
        ),
        sa.CheckConstraint(
            "message_type IN ('cooperation_request', 'purchase_inquiry', "
            "'sourcing_request', 'group_production_invitation', 'text', 'system_notice')",
            name="ck_platform_message_type",
        ),
        sa.CheckConstraint(
            "length(btrim(body)) BETWEEN 1 AND 10000",
            name="ck_platform_message_body_length",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(payload) = 'object'",
            name="ck_platform_message_payload_object",
        ),
    )
    op.create_index(
        "ix_platform_message_conversation_created",
        "platform_message",
        ["conversation_id", "created_at"],
    )

    op.create_table(
        "platform_conversation_read_state",
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("platform_conversation.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "last_read_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_platform_conversation_read_account",
        "platform_conversation_read_state",
        ["account_id", "last_read_at"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "Platform conversation history is forward-only. "
        "Use a reviewed forward repair migration; do not delete message history."
    )

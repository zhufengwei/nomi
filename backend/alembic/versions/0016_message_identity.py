"""Persist membership and conversation-party identity for messages and cooperation.

Revision ID: 0016_message_identity
Revises: 0015_relation_identity

platform_conversation, platform_message, read state and cooperation rows stored
account and enterprise identifiers as independent foreign keys. That allowed a
message to claim an enterprise the sender did not belong to, a read marker for
a non-participant, or a cooperation row whose parties did not match its source
conversation.

This migration adds verifiable membership identities, a conversation participant
ledger, and composite foreign keys. Membership active status is still checked by
the service layer at write time; foreign keys guarantee identity, not ongoing
employment status.
"""

import sqlalchemy as sa

from alembic import op

revision = "0016_message_identity"
down_revision = "0015_relation_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    op.create_unique_constraint(
        "uq_enterprise_membership_identity",
        "enterprise_membership",
        ["id", "user_account_id", "enterprise_id"],
    )

    op.add_column(
        "platform_conversation",
        sa.Column("initiator_membership_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE platform_conversation AS c
            SET initiator_membership_id = (
                SELECT (array_agg(em.id))[1]
                FROM enterprise_membership AS em
                WHERE em.user_account_id = c.initiator_account_id
                  AND em.enterprise_id = c.initiator_enterprise_id
                  AND em.joined_at IS NOT NULL
                  AND em.joined_at <= c.created_at
                  AND (em.ended_at IS NULL OR em.ended_at > c.created_at)
                HAVING count(*) = 1
            )
            """
        )
    )
    ambiguous_initiators = bind.execute(
        sa.text(
            """
            SELECT
                count(*) FILTER (WHERE candidate_count = 0) AS no_candidate,
                count(*) FILTER (WHERE candidate_count > 1) AS multiple_candidates
            FROM (
                SELECT c.id,
                       count(em.id) AS candidate_count
                FROM platform_conversation AS c
                LEFT JOIN enterprise_membership AS em
                  ON em.user_account_id = c.initiator_account_id
                 AND em.enterprise_id = c.initiator_enterprise_id
                 AND em.joined_at IS NOT NULL
                 AND em.joined_at <= c.created_at
                 AND (em.ended_at IS NULL OR em.ended_at > c.created_at)
                WHERE c.conversation_type <> 'system_notification'
                GROUP BY c.id
            ) AS candidates
            WHERE candidate_count <> 1
            """
        )
    ).mappings().one()
    if ambiguous_initiators["no_candidate"] or ambiguous_initiators["multiple_candidates"]:
        raise RuntimeError(
            "Cannot enforce conversation initiator identity: "
            f"{ambiguous_initiators['no_candidate']} conversation(s) have no membership "
            f"episode valid at creation and {ambiguous_initiators['multiple_candidates']} "
            "have more than one. The migration will not pick one silently. Run "
            "backend/scripts/audit_message_cooperation_identity.sql and reconcile."
        )
    op.create_check_constraint(
        "ck_platform_conversation_initiator_membership",
        "platform_conversation",
        "(conversation_type = 'system_notification' AND initiator_membership_id IS NULL) "
        "OR (conversation_type <> 'system_notification' AND initiator_membership_id IS NOT NULL)",
    )
    op.create_foreign_key(
        "fk_platform_conversation_initiator_membership",
        "platform_conversation",
        "enterprise_membership",
        ["initiator_membership_id", "initiator_account_id", "initiator_enterprise_id"],
        ["id", "user_account_id", "enterprise_id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_platform_conversation_parties",
        "platform_conversation",
        ["id", "initiator_enterprise_id", "recipient_enterprise_id"],
    )

    op.create_table(
        "platform_conversation_participant",
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("platform_conversation.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "enterprise_id",
            sa.Uuid(),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("party_role", sa.String(length=16), nullable=False),
        sa.PrimaryKeyConstraint("conversation_id", "enterprise_id"),
        sa.CheckConstraint(
            "party_role IN ('initiator', 'recipient')",
            name="ck_platform_conversation_participant_role",
        ),
    )
    op.execute(
        sa.text(
            """
            INSERT INTO platform_conversation_participant
                (conversation_id, enterprise_id, party_role)
            SELECT id, initiator_enterprise_id, 'initiator'
            FROM platform_conversation
            WHERE initiator_enterprise_id IS NOT NULL
            ON CONFLICT DO NOTHING
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO platform_conversation_participant
                (conversation_id, enterprise_id, party_role)
            SELECT id, recipient_enterprise_id, 'recipient'
            FROM platform_conversation
            ON CONFLICT DO NOTHING
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION nomi_seed_conversation_participant()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF NEW.initiator_enterprise_id IS NOT NULL THEN
                    INSERT INTO platform_conversation_participant
                        (conversation_id, enterprise_id, party_role)
                    VALUES (NEW.id, NEW.initiator_enterprise_id, 'initiator')
                    ON CONFLICT DO NOTHING;
                END IF;
                INSERT INTO platform_conversation_participant
                    (conversation_id, enterprise_id, party_role)
                VALUES (NEW.id, NEW.recipient_enterprise_id, 'recipient')
                ON CONFLICT DO NOTHING;
                RETURN NEW;
            END;
            $$
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_seed_conversation_participant
            AFTER INSERT ON platform_conversation
            FOR EACH ROW EXECUTE FUNCTION nomi_seed_conversation_participant()
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION nomi_validate_conversation_participant()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1
                    FROM platform_conversation c
                    WHERE c.id = NEW.conversation_id
                      AND NEW.enterprise_id IN (
                          c.initiator_enterprise_id,
                          c.recipient_enterprise_id
                      )
                ) THEN
                    RAISE EXCEPTION
                        'Enterprise % is not a participant of conversation %',
                        NEW.enterprise_id, NEW.conversation_id;
                END IF;
                RETURN NEW;
            END;
            $$
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_validate_conversation_participant
            BEFORE INSERT OR UPDATE ON platform_conversation_participant
            FOR EACH ROW EXECUTE FUNCTION nomi_validate_conversation_participant()
            """
        )
    )

    op.add_column(
        "platform_message",
        sa.Column("sender_membership_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE platform_message AS m
            SET sender_membership_id = (
                SELECT (array_agg(em.id))[1]
                FROM enterprise_membership AS em
                WHERE em.user_account_id = m.sender_account_id
                  AND em.enterprise_id = m.sender_enterprise_id
                  AND em.joined_at IS NOT NULL
                  AND em.joined_at <= m.created_at
                  AND (em.ended_at IS NULL OR em.ended_at > m.created_at)
                HAVING count(*) = 1
            )
            """
        )
    )
    ambiguous_senders = bind.execute(
        sa.text(
            """
            SELECT
                count(*) FILTER (WHERE candidate_count = 0) AS no_candidate,
                count(*) FILTER (WHERE candidate_count > 1) AS multiple_candidates
            FROM (
                SELECT m.id,
                       count(em.id) AS candidate_count
                FROM platform_message AS m
                LEFT JOIN enterprise_membership AS em
                  ON em.user_account_id = m.sender_account_id
                 AND em.enterprise_id = m.sender_enterprise_id
                 AND em.joined_at IS NOT NULL
                 AND em.joined_at <= m.created_at
                 AND (em.ended_at IS NULL OR em.ended_at > m.created_at)
                WHERE m.sender_kind = 'user'
                GROUP BY m.id
            ) AS candidates
            WHERE candidate_count <> 1
            """
        )
    ).mappings().one()
    if ambiguous_senders["no_candidate"] or ambiguous_senders["multiple_candidates"]:
        raise RuntimeError(
            "Cannot enforce message sender identity: "
            f"{ambiguous_senders['no_candidate']} user message(s) have no membership "
            f"episode valid at send time and {ambiguous_senders['multiple_candidates']} "
            "have more than one. The migration will not pick one silently. Run "
            "backend/scripts/audit_message_cooperation_identity.sql and reconcile."
        )
    op.create_check_constraint(
        "ck_platform_message_sender_membership",
        "platform_message",
        "(sender_kind = 'system' AND sender_membership_id IS NULL) "
        "OR (sender_kind = 'user' AND sender_membership_id IS NOT NULL)",
    )
    op.create_foreign_key(
        "fk_platform_message_sender_membership",
        "platform_message",
        "enterprise_membership",
        ["sender_membership_id", "sender_account_id", "sender_enterprise_id"],
        ["id", "user_account_id", "enterprise_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_platform_message_conversation_participant",
        "platform_message",
        "platform_conversation_participant",
        ["conversation_id", "sender_enterprise_id"],
        ["conversation_id", "enterprise_id"],
        ondelete="RESTRICT",
    )

    op.add_column(
        "platform_conversation_read_state",
        sa.Column("enterprise_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "platform_conversation_read_state",
        sa.Column("membership_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE platform_conversation_read_state AS rs
            SET enterprise_id = (
                    SELECT (array_agg(em.enterprise_id))[1]
                    FROM platform_conversation AS c
                    JOIN enterprise_membership AS em
                      ON em.user_account_id = rs.account_id
                     AND em.enterprise_id IN (
                         c.initiator_enterprise_id,
                         c.recipient_enterprise_id
                     )
                     AND em.joined_at IS NOT NULL
                     AND em.joined_at <= rs.last_read_at
                     AND (em.ended_at IS NULL OR em.ended_at > rs.last_read_at)
                    WHERE c.id = rs.conversation_id
                    HAVING count(*) = 1
                ),
                membership_id = (
                    SELECT (array_agg(em.id))[1]
                    FROM platform_conversation AS c
                    JOIN enterprise_membership AS em
                      ON em.user_account_id = rs.account_id
                     AND em.enterprise_id IN (
                         c.initiator_enterprise_id,
                         c.recipient_enterprise_id
                     )
                     AND em.joined_at IS NOT NULL
                     AND em.joined_at <= rs.last_read_at
                     AND (em.ended_at IS NULL OR em.ended_at > rs.last_read_at)
                    WHERE c.id = rs.conversation_id
                    HAVING count(*) = 1
                )
            """
        )
    )
    ambiguous_read_state = bind.execute(
        sa.text(
            """
            SELECT
                count(*) FILTER (WHERE candidate_count = 0) AS no_candidate,
                count(*) FILTER (WHERE candidate_count > 1) AS multiple_candidates
            FROM (
                SELECT rs.conversation_id, rs.account_id,
                       count(em.id) AS candidate_count
                FROM platform_conversation_read_state AS rs
                JOIN platform_conversation AS c ON c.id = rs.conversation_id
                LEFT JOIN enterprise_membership AS em
                  ON em.user_account_id = rs.account_id
                 AND em.enterprise_id IN (
                     c.initiator_enterprise_id,
                     c.recipient_enterprise_id
                 )
                 AND em.joined_at IS NOT NULL
                 AND em.joined_at <= rs.last_read_at
                 AND (em.ended_at IS NULL OR em.ended_at > rs.last_read_at)
                GROUP BY rs.conversation_id, rs.account_id
            ) AS candidates
            WHERE candidate_count <> 1
            """
        )
    ).mappings().one()
    if ambiguous_read_state["no_candidate"] or ambiguous_read_state["multiple_candidates"]:
        raise RuntimeError(
            "Cannot enforce read-state identity: "
            f"{ambiguous_read_state['no_candidate']} read marker(s) have no membership "
            f"episode valid at read time and {ambiguous_read_state['multiple_candidates']} "
            "match both conversation parties or several episodes. The migration will not "
            "pick one side silently. Run "
            "backend/scripts/audit_message_cooperation_identity.sql and reconcile."
        )
    op.alter_column("platform_conversation_read_state", "enterprise_id", nullable=False)
    op.alter_column("platform_conversation_read_state", "membership_id", nullable=False)
    op.create_foreign_key(
        "fk_platform_read_state_conversation_participant",
        "platform_conversation_read_state",
        "platform_conversation_participant",
        ["conversation_id", "enterprise_id"],
        ["conversation_id", "enterprise_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_platform_read_state_membership",
        "platform_conversation_read_state",
        "enterprise_membership",
        ["membership_id", "account_id", "enterprise_id"],
        ["id", "user_account_id", "enterprise_id"],
        ondelete="RESTRICT",
    )

    op.add_column(
        "enterprise_cooperation_relationship",
        sa.Column("accepted_by_membership_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE enterprise_cooperation_relationship AS ecr
            SET accepted_by_membership_id = (
                SELECT (array_agg(em.id))[1]
                FROM enterprise_membership AS em
                WHERE em.user_account_id = ecr.accepted_by_account_id
                  AND em.enterprise_id = ecr.recipient_enterprise_id
                  AND em.joined_at IS NOT NULL
                  AND em.joined_at <= ecr.accepted_at
                  AND (em.ended_at IS NULL OR em.ended_at > ecr.accepted_at)
                HAVING count(*) = 1
            )
            """
        )
    )
    ambiguous_acceptors = bind.execute(
        sa.text(
            """
            SELECT
                count(*) FILTER (WHERE candidate_count = 0) AS no_candidate,
                count(*) FILTER (WHERE candidate_count > 1) AS multiple_candidates
            FROM (
                SELECT ecr.id,
                       count(em.id) AS candidate_count
                FROM enterprise_cooperation_relationship AS ecr
                LEFT JOIN enterprise_membership AS em
                  ON em.user_account_id = ecr.accepted_by_account_id
                 AND em.enterprise_id = ecr.recipient_enterprise_id
                 AND em.joined_at IS NOT NULL
                 AND em.joined_at <= ecr.accepted_at
                 AND (em.ended_at IS NULL OR em.ended_at > ecr.accepted_at)
                GROUP BY ecr.id
            ) AS candidates
            WHERE candidate_count <> 1
            """
        )
    ).mappings().one()
    if ambiguous_acceptors["no_candidate"] or ambiguous_acceptors["multiple_candidates"]:
        raise RuntimeError(
            "Cannot enforce cooperation acceptor identity: "
            f"{ambiguous_acceptors['no_candidate']} cooperation row(s) have no membership "
            f"episode valid at acceptance and {ambiguous_acceptors['multiple_candidates']} "
            "have more than one. The migration will not pick one silently. Run "
            "backend/scripts/audit_message_cooperation_identity.sql and reconcile."
        )
    op.alter_column(
        "enterprise_cooperation_relationship",
        "accepted_by_membership_id",
        nullable=False,
    )
    op.create_foreign_key(
        "fk_cooperation_accepted_by_membership",
        "enterprise_cooperation_relationship",
        "enterprise_membership",
        [
            "accepted_by_membership_id",
            "accepted_by_account_id",
            "recipient_enterprise_id",
        ],
        ["id", "user_account_id", "enterprise_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_cooperation_source_conversation_parties",
        "enterprise_cooperation_relationship",
        "platform_conversation",
        [
            "source_conversation_id",
            "initiator_enterprise_id",
            "recipient_enterprise_id",
        ],
        ["id", "initiator_enterprise_id", "recipient_enterprise_id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    raise RuntimeError(
        "Message and cooperation identity is forward-only. Restore a verified "
        "backup or create a reviewed forward repair migration."
    )

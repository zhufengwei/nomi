"""Enforce enterprise claim revision and approval evidence identity.

Revision ID: 0020_claim_evidence
Revises: 0019_application_evidence

Claim attachments and review events referenced claim_request_id and revision_id
with independent foreign keys, so evidence could cross claim requests. Approved
claims did not persist which enterprise_factory_relation identity was created or
used, leaving the approval evidence chain incomplete.

This migration adds composite claim/revision keys and foreign keys, persists the
approved relation identity, and makes claim revisions and review events
append-only. The claim flow currently has no API entry point; these constraints
are schema-level protection for future writes.
"""

import sqlalchemy as sa

from alembic import op

revision = "0020_claim_evidence"
down_revision = "0019_application_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    attachment_mismatches = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM claim_attachment AS attachment
            JOIN factory_claim_revision AS revision ON revision.id = attachment.revision_id
            WHERE attachment.revision_id IS NOT NULL
              AND revision.claim_request_id <> attachment.claim_request_id
            """
        )
    ).scalar_one()
    review_mismatches = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM factory_claim_review_event AS event
            JOIN factory_claim_revision AS revision ON revision.id = event.revision_id
            WHERE revision.claim_request_id <> event.claim_request_id
            """
        )
    ).scalar_one()
    if attachment_mismatches or review_mismatches:
        raise RuntimeError(
            "Cannot enforce claim revision identity: "
            f"{attachment_mismatches} attachment(s) and {review_mismatches} review event(s) "
            "cross claim requests. Run backend/scripts/audit_claim_evidence.sql and reconcile."
        )

    op.create_unique_constraint(
        "uq_factory_claim_revision_identity",
        "factory_claim_revision",
        ["id", "claim_request_id"],
    )
    op.create_foreign_key(
        "fk_claim_attachment_revision_request",
        "claim_attachment",
        "factory_claim_revision",
        ["revision_id", "claim_request_id"],
        ["id", "claim_request_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_claim_review_event_revision_request",
        "factory_claim_review_event",
        "factory_claim_revision",
        ["revision_id", "claim_request_id"],
        ["id", "claim_request_id"],
        ondelete="RESTRICT",
    )

    op.add_column(
        "enterprise_claim_request",
        sa.Column("approved_enterprise_factory_relation_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "enterprise_claim_request",
        sa.Column("approved_by_account_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "enterprise_claim_request",
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_claim_request_approved_by",
        "enterprise_claim_request",
        "user_account",
        ["approved_by_account_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_claim_request_approved_relation",
        "enterprise_claim_request",
        "enterprise_factory_relation",
        [
            "approved_enterprise_factory_relation_id",
            "enterprise_id",
            "factory_profile_id",
        ],
        ["id", "enterprise_id", "factory_profile_id"],
        ondelete="RESTRICT",
    )
    op.execute(
        sa.text(
            """
            UPDATE enterprise_claim_request AS claim
            SET approved_enterprise_factory_relation_id = (
                    SELECT (array_agg(relation.id))[1]
                    FROM enterprise_factory_relation AS relation
                    WHERE relation.enterprise_id = claim.enterprise_id
                      AND relation.factory_profile_id = claim.factory_profile_id
                      AND relation.relation_type = claim.requested_relation_type
                    HAVING count(*) = 1
                ),
                approved_at = COALESCE(claim.approved_at, claim.decided_at)
            WHERE claim.status = 'approved'
            """
        )
    )
    ambiguous_approvals = bind.execute(
        sa.text(
            """
            SELECT
                count(*) FILTER (WHERE candidate_count = 0) AS no_candidate,
                count(*) FILTER (WHERE candidate_count > 1) AS multiple_candidates
            FROM (
                SELECT claim.id,
                       count(relation.id) AS candidate_count
                FROM enterprise_claim_request AS claim
                LEFT JOIN enterprise_factory_relation AS relation
                  ON relation.enterprise_id = claim.enterprise_id
                 AND relation.factory_profile_id = claim.factory_profile_id
                 AND relation.relation_type = claim.requested_relation_type
                WHERE claim.status = 'approved'
                GROUP BY claim.id
            ) AS candidates
            WHERE candidate_count <> 1
            """
        )
    ).mappings().one()
    if ambiguous_approvals["no_candidate"] or ambiguous_approvals["multiple_candidates"]:
        raise RuntimeError(
            "Cannot backfill approved claim relation identity: "
            f"{ambiguous_approvals['no_candidate']} approved claim(s) have no matching "
            f"relation and {ambiguous_approvals['multiple_candidates']} match more than "
            "one historical relation episode. The migration will not pick one silently. "
            "Run backend/scripts/audit_claim_evidence.sql and supply an explicit "
            "claim -> enterprise_factory_relation mapping."
        )
    op.create_check_constraint(
        "ck_claim_approved_relation_identity",
        "enterprise_claim_request",
        "(status = 'approved' AND enterprise_id IS NOT NULL "
        " AND approved_enterprise_factory_relation_id IS NOT NULL) "
        "OR (status <> 'approved' AND approved_enterprise_factory_relation_id IS NULL)",
    )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION nomi_validate_claim_approval_identity()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            DECLARE
                v_relation_type varchar(32);
                v_relation_status varchar(24);
                v_relation_enterprise uuid;
                v_relation_factory uuid;
            BEGIN
                IF NEW.status <> 'approved' THEN
                    RETURN NEW;
                END IF;
                IF NEW.enterprise_id IS NULL THEN
                    RAISE EXCEPTION 'approved claim requires an enterprise';
                END IF;
                SELECT relation_type, relation_status, enterprise_id, factory_profile_id
                INTO v_relation_type, v_relation_status, v_relation_enterprise, v_relation_factory
                FROM enterprise_factory_relation
                WHERE id = NEW.approved_enterprise_factory_relation_id
                FOR UPDATE;
                IF v_relation_enterprise IS NULL THEN
                    RAISE EXCEPTION
                        'approved claim relation % does not exist',
                        NEW.approved_enterprise_factory_relation_id;
                END IF;
                IF v_relation_enterprise <> NEW.enterprise_id
                   OR v_relation_factory <> NEW.factory_profile_id THEN
                    RAISE EXCEPTION
                        'approved claim relation does not match claim enterprise/factory';
                END IF;
                IF v_relation_type <> NEW.requested_relation_type THEN
                    RAISE EXCEPTION
                        'approved claim relation type % does not match requested type %',
                        v_relation_type, NEW.requested_relation_type;
                END IF;
                IF v_relation_status <> 'active' THEN
                    RAISE EXCEPTION
                        'approved claim relation must be active at approval; found %',
                        v_relation_status;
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
            CREATE TRIGGER trg_validate_claim_approval_identity
            BEFORE INSERT OR UPDATE ON enterprise_claim_request
            FOR EACH ROW EXECUTE FUNCTION nomi_validate_claim_approval_identity()
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION nomi_reject_claim_revision_mutation()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF TG_OP = 'UPDATE'
                   AND (current_user = 'nomi_maintenance' OR current_setting('is_superuser') = 'on') THEN
                    RETURN NEW;
                END IF;
                IF TG_OP = 'DELETE'
                   AND (current_user = 'nomi_maintenance' OR current_setting('is_superuser') = 'on') THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION
                    'factory_claim_revision is append-only; create a new revision';
            END;
            $$
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_claim_revision_immutable
            BEFORE UPDATE OR DELETE ON factory_claim_revision
            FOR EACH ROW EXECUTE FUNCTION nomi_reject_claim_revision_mutation()
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION nomi_reject_claim_review_mutation()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                RAISE EXCEPTION
                    'factory_claim_review_event is append-only; create a new event';
            END;
            $$
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_claim_review_immutable
            BEFORE UPDATE OR DELETE ON factory_claim_review_event
            FOR EACH ROW EXECUTE FUNCTION nomi_reject_claim_review_mutation()
            """
        )
    )


def downgrade() -> None:
    raise RuntimeError(
        "Claim evidence identity and append-only history are forward-only. "
        "Restore a verified backup or create a reviewed forward repair migration."
    )

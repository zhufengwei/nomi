"""Enforce supplier application revision and admission evidence identity.

Revision ID: 0019_application_evidence
Revises: 0018_membership_lifecycle

Review events, attachments and admissions previously referenced applications and
revisions with independent foreign keys. That allowed an event or attachment to
point at another application's revision, and an admission to combine an
enterprise/factory pair from a different application. Revisions were also
mutable through direct SQL.

This migration adds composite identity keys and foreign keys, an admission
identity trigger, and an append-only revision trigger. Approved admissions must
still be created by a service transaction; these constraints protect the
evidence chain, not the review workflow itself.
"""

import sqlalchemy as sa

from alembic import op

revision = "0019_application_evidence"
down_revision = "0018_membership_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    review_mismatches = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM supplier_application_review_event AS event
            JOIN supplier_application_revision AS revision ON revision.id = event.revision_id
            WHERE revision.application_id <> event.application_id
            """
        )
    ).scalar_one()
    attachment_mismatches = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM supplier_application_attachment AS attachment
            JOIN supplier_application_revision AS revision ON revision.id = attachment.revision_id
            WHERE attachment.revision_id IS NOT NULL
              AND revision.application_id <> attachment.application_id
            """
        )
    ).scalar_one()
    admission_mismatches = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM supplier_admission AS admission
            JOIN supplier_application AS application ON application.id = admission.application_id
            WHERE admission.enterprise_id <> application.enterprise_id
               OR (application.application_kind = 'existing_factory'
                   AND admission.factory_profile_id IS DISTINCT FROM application.target_factory_profile_id)
               OR (application.application_kind = 'new_supplier'
                   AND admission.factory_profile_id IS NOT NULL)
            """
        )
    ).scalar_one()
    if review_mismatches or attachment_mismatches or admission_mismatches:
        raise RuntimeError(
            "Cannot enforce supplier application evidence identity: "
            f"{review_mismatches} review event(s), {attachment_mismatches} attachment(s), "
            f"{admission_mismatches} admission(s) are inconsistent. "
            "Run backend/scripts/audit_application_evidence.sql and reconcile."
        )

    op.create_unique_constraint(
        "uq_supplier_application_identity",
        "supplier_application",
        ["id", "enterprise_id"],
    )
    op.create_unique_constraint(
        "uq_supplier_application_target_identity",
        "supplier_application",
        ["id", "enterprise_id", "target_factory_profile_id"],
    )
    op.create_unique_constraint(
        "uq_supplier_application_revision_identity",
        "supplier_application_revision",
        ["id", "application_id"],
    )
    op.create_foreign_key(
        "fk_supplier_review_event_revision_application",
        "supplier_application_review_event",
        "supplier_application_revision",
        ["revision_id", "application_id"],
        ["id", "application_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_supplier_attachment_revision_application",
        "supplier_application_attachment",
        "supplier_application_revision",
        ["revision_id", "application_id"],
        ["id", "application_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_supplier_admission_application_enterprise",
        "supplier_admission",
        "supplier_application",
        ["application_id", "enterprise_id"],
        ["id", "enterprise_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_supplier_admission_application_factory",
        "supplier_admission",
        "supplier_application",
        ["application_id", "enterprise_id", "factory_profile_id"],
        ["id", "enterprise_id", "target_factory_profile_id"],
        ondelete="RESTRICT",
    )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION nomi_validate_supplier_admission_identity()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            DECLARE
                v_application_kind varchar(24);
                v_application_enterprise uuid;
                v_application_factory uuid;
            BEGIN
                SELECT application_kind, enterprise_id, target_factory_profile_id
                INTO v_application_kind, v_application_enterprise, v_application_factory
                FROM supplier_application
                WHERE id = NEW.application_id
                FOR UPDATE;

                IF v_application_enterprise IS NULL THEN
                    RAISE EXCEPTION 'supplier application % does not exist', NEW.application_id;
                END IF;
                IF NEW.enterprise_id <> v_application_enterprise THEN
                    RAISE EXCEPTION
                        'admission enterprise % does not match application enterprise %',
                        NEW.enterprise_id, v_application_enterprise;
                END IF;
                IF v_application_kind = 'existing_factory'
                   AND NEW.factory_profile_id IS DISTINCT FROM v_application_factory THEN
                    RAISE EXCEPTION
                        'admission factory % does not match application target factory %',
                        NEW.factory_profile_id, v_application_factory;
                END IF;
                IF v_application_kind = 'new_supplier'
                   AND NEW.factory_profile_id IS NOT NULL THEN
                    RAISE EXCEPTION
                        'new_supplier admission cannot bind a factory before the application target is set';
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
            CREATE TRIGGER trg_validate_supplier_admission_identity
            BEFORE INSERT OR UPDATE ON supplier_admission
            FOR EACH ROW EXECUTE FUNCTION nomi_validate_supplier_admission_identity()
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION nomi_reject_supplier_revision_mutation()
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
                    'supplier_application_revision is append-only; create a new revision';
            END;
            $$
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_supplier_revision_immutable
            BEFORE UPDATE OR DELETE ON supplier_application_revision
            FOR EACH ROW EXECUTE FUNCTION nomi_reject_supplier_revision_mutation()
            """
        )
    )


def downgrade() -> None:
    raise RuntimeError(
        "Supplier application evidence identity and append-only revisions are "
        "forward-only. Restore a verified backup or create a reviewed forward "
        "repair migration."
    )

"""Harden enterprise membership lifecycle and preserve mutation history.

Revision ID: 0018_membership_lifecycle
Revises: 0017_factory_assets

Membership rows previously relied on API-only checks for duplicate pending
invitations, status/timestamp consistency, and the last active owner. Role and
status changes left no durable event history. This migration adds a partial
unique invitation index, explicit suspended/revoked timestamps, an append-only
membership event ledger, and a deferred database guard that refuses to leave an
enterprise without an active owner.
"""

import sqlalchemy as sa

from alembic import op

revision = "0018_membership_lifecycle"
down_revision = "0017_factory_assets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    # Maintenance bypasses are role-gated, not session-settable GUCs. The
    # runtime role is never granted membership; a maintenance job connects as
    # (or SET ROLEs to) this role explicitly.
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nomi_maintenance') THEN
                    CREATE ROLE nomi_maintenance NOLOGIN;
                END IF;
            END;
            $$
            """
        )
    )

    duplicate_invitations = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM (
                SELECT user_account_id, enterprise_id
                FROM enterprise_membership
                WHERE membership_status = 'invited'
                GROUP BY user_account_id, enterprise_id
                HAVING count(*) > 1
            ) AS duplicates
            """
        )
    ).scalar_one()
    if duplicate_invitations:
        raise RuntimeError(
            "Cannot add pending-invitation uniqueness: "
            f"{duplicate_invitations} account/enterprise pair(s) have multiple invitations. "
            "Run backend/scripts/audit_membership_lifecycle.sql and reconcile."
        )

    invalid_memberships = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM enterprise_membership
            WHERE (membership_status = 'invited'
                   AND (joined_at IS NOT NULL OR ended_at IS NOT NULL))
               OR (membership_status = 'active'
                   AND (joined_at IS NULL OR ended_at IS NOT NULL))
               OR (membership_status = 'suspended'
                   AND joined_at IS NULL)
               OR (membership_status = 'revoked'
                   AND (joined_at IS NULL AND ended_at IS NULL))
            """
        )
    ).scalar_one()
    if invalid_memberships:
        raise RuntimeError(
            "Cannot enforce membership status/timestamp consistency: "
            f"{invalid_memberships} row(s) are inconsistent. "
            "Run backend/scripts/audit_membership_lifecycle.sql and reconcile."
        )

    op.create_index(
        "uq_enterprise_membership_invited",
        "enterprise_membership",
        ["user_account_id", "enterprise_id"],
        unique=True,
        postgresql_where=sa.text("membership_status = 'invited'"),
    )
    op.add_column(
        "enterprise_membership",
        sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "enterprise_membership",
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE enterprise_membership
            SET suspended_at = CASE
                    WHEN membership_status = 'suspended'
                    THEN COALESCE(ended_at, created_at)
                    ELSE NULL
                END,
                revoked_at = CASE
                    WHEN membership_status = 'revoked'
                    THEN COALESCE(ended_at, created_at)
                    ELSE NULL
                END
            """
        )
    )
    op.create_check_constraint(
        "ck_enterprise_membership_status_times",
        "enterprise_membership",
        "(membership_status = 'invited' "
        " AND joined_at IS NULL AND ended_at IS NULL "
        " AND suspended_at IS NULL AND revoked_at IS NULL) "
        "OR (membership_status = 'active' "
        " AND joined_at IS NOT NULL AND ended_at IS NULL "
        " AND suspended_at IS NULL AND revoked_at IS NULL) "
        "OR (membership_status = 'suspended' "
        " AND joined_at IS NOT NULL AND ended_at IS NULL "
        " AND suspended_at IS NOT NULL AND revoked_at IS NULL) "
        "OR (membership_status = 'revoked' "
        " AND revoked_at IS NOT NULL AND suspended_at IS NULL "
        " AND (joined_at IS NULL OR ended_at IS NOT NULL))",
    )

    op.create_table(
        "enterprise_membership_event",
        sa.Column(
            "id",
            sa.Uuid(),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "enterprise_id",
            sa.Uuid(),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "membership_id",
            sa.Uuid(),
            sa.ForeignKey("enterprise_membership.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "target_account_id",
            sa.Uuid(),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "actor_account_id",
            sa.Uuid(),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("old_role", sa.String(length=24), nullable=True),
        sa.Column("new_role", sa.String(length=24), nullable=True),
        sa.Column("old_status", sa.String(length=20), nullable=True),
        sa.Column("new_status", sa.String(length=20), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("request_id", sa.String(length=120), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "action IN ('invited', 'accepted', 'declined', 'revoked', "
            "'suspended', 'restored', 'role_changed', 'status_changed')",
            name="ck_enterprise_membership_event_action",
        ),
    )
    op.create_index(
        "ix_enterprise_membership_event_enterprise",
        "enterprise_membership_event",
        ["enterprise_id", "occurred_at"],
    )
    op.create_index(
        "ix_enterprise_membership_event_membership",
        "enterprise_membership_event",
        ["membership_id", "occurred_at"],
    )
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION nomi_reject_membership_event_mutation()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF TG_OP = 'DELETE'
                   AND (current_user = 'nomi_maintenance' OR current_setting('is_superuser') = 'on') THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION
                    'enterprise_membership_event is append-only; use a new event';
            END;
            $$
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_membership_event_immutable
            BEFORE UPDATE OR DELETE ON enterprise_membership_event
            FOR EACH ROW EXECUTE FUNCTION nomi_reject_membership_event_mutation()
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION nomi_assert_enterprise_owner(target_enterprise uuid)
            RETURNS void
            LANGUAGE plpgsql
            AS $$
            BEGIN
                PERFORM 1 FROM enterprise WHERE id = target_enterprise FOR UPDATE;
                IF NOT EXISTS (
                    SELECT 1
                    FROM enterprise_membership
                    WHERE enterprise_id = target_enterprise
                      AND membership_role = 'owner'
                      AND membership_status = 'active'
                ) THEN
                    RAISE EXCEPTION
                        'enterprise % must retain at least one active owner',
                        target_enterprise;
                END IF;
            END;
            $$
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION nomi_guard_enterprise_owner()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF TG_OP = 'DELETE'
                   AND (current_user = 'nomi_maintenance' OR current_setting('is_superuser') = 'on') THEN
                    RETURN NULL;
                END IF;
                IF TG_OP IN ('UPDATE', 'DELETE')
                   AND (TG_OP = 'DELETE' OR OLD.enterprise_id IS DISTINCT FROM NEW.enterprise_id) THEN
                    PERFORM nomi_assert_enterprise_owner(OLD.enterprise_id);
                END IF;
                IF TG_OP IN ('INSERT', 'UPDATE') THEN
                    PERFORM nomi_assert_enterprise_owner(NEW.enterprise_id);
                END IF;
                RETURN NULL;
            END;
            $$
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE CONSTRAINT TRIGGER trg_guard_enterprise_owner
            AFTER INSERT OR UPDATE OR DELETE ON enterprise_membership
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION nomi_guard_enterprise_owner()
            """
        )
    )
    # Explicit maintenance path. The runtime role never receives this role, so
    # a normal session cannot grant itself the bypass.
    op.execute(
        sa.text(
            """
            GRANT DELETE ON enterprise_membership_event TO nomi_maintenance;
            GRANT DELETE ON enterprise_membership TO nomi_maintenance;
            GRANT UPDATE, DELETE ON supplier_application_revision TO nomi_maintenance;
            GRANT UPDATE, DELETE ON factory_claim_revision TO nomi_maintenance;
            """
        )
    )


def downgrade() -> None:
    raise RuntimeError(
        "Membership lifecycle and event history are forward-only. Restore a "
        "verified backup or create a reviewed forward repair migration."
    )

"""Add self-service enterprise onboarding and audited operator offboarding.

Revision ID: 0030_self_service_enterprise
Revises: 0029_platform_auth_merge_heads

Changes:
- ``enterprise_registration`` records a personal account's self-created
  enterprise and its platform review status. Account registration is separate
  from enterprise review; a pending enterprise can use internal workbench
  features but not external platform directory disclosure.
- ``enterprise_ownership_claim`` records controlled claim requests for an
  existing enterprise (joining or ownership changes require platform review).
- Extend the append-only membership event ledger to record initial owner
  membership creation (``created`` action).
- Seed the narrowly scoped ``platform_access.offboard`` permission and grant it
  to the ``platform_admin`` role. It allows revoking another operator's active
  platform role assignments (never role granting) with last-operator and
  self-revocation safeguards enforced by FastAPI. The unrestricted
  ``platform_access.manage`` permission is intentionally NOT granted to
  ``platform_admin``.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0030_self_service_enterprise"
down_revision = "0029_platform_auth_merge_heads"
branch_labels = None
depends_on = None

OLD_MEMBERSHIP_EVENT_ACTIONS = (
    "'invited', 'accepted', 'declined', 'revoked', "
    "'suspended', 'restored', 'role_changed', 'status_changed'"
)
NEW_MEMBERSHIP_EVENT_ACTIONS = (
    "'invited', 'accepted', 'declined', 'revoked', "
    "'suspended', 'restored', 'role_changed', 'status_changed', 'created'"
)


def upgrade() -> None:
    op.create_table(
        "enterprise_registration",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "created_by_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "review_status",
            sa.String(length=24),
            nullable=False,
            server_default="pending_review",
        ),
        sa.Column("normalized_legal_name", sa.String(length=300), nullable=False),
        sa.Column("normalized_registration_identity", sa.String(length=500), nullable=True),
        sa.Column("idempotency_key", sa.String(length=160), nullable=True),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "reviewed_by_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("review_reason", sa.Text(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "review_status IN ('pending_review', 'approved', 'rejected')",
            name="ck_enterprise_registration_review_status",
        ),
        sa.CheckConstraint(
            "(review_status = 'pending_review' "
            " AND reviewed_at IS NULL AND reviewed_by_account_id IS NULL "
            " AND review_reason IS NULL) "
            "OR (review_status IN ('approved', 'rejected') "
            " AND reviewed_at IS NOT NULL AND reviewed_by_account_id IS NOT NULL "
            " AND review_reason IS NOT NULL)",
            name="ck_enterprise_registration_review_consistency",
        ),
    )
    op.create_index(
        "ix_enterprise_registration_status",
        "enterprise_registration",
        ["review_status", "submitted_at"],
    )
    op.create_index(
        "uq_enterprise_registration_idempotency",
        "enterprise_registration",
        ["created_by_account_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "uq_enterprise_registration_pending_name",
        "enterprise_registration",
        ["normalized_legal_name"],
        unique=True,
        postgresql_where=sa.text("review_status = 'pending_review'"),
    )
    op.create_index(
        "uq_enterprise_registration_pending_identity",
        "enterprise_registration",
        ["normalized_registration_identity"],
        unique=True,
        postgresql_where=sa.text(
            "review_status = 'pending_review' "
            "AND normalized_registration_identity IS NOT NULL"
        ),
    )

    op.create_table(
        "enterprise_ownership_claim",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "claimant_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "enterprise_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("enterprise.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("requested_role", sa.String(length=24), nullable=False),
        sa.Column("justification", sa.String(length=2000), nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            nullable=False,
            server_default="submitted",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "decided_by_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("decision_reason", sa.String(length=2000), nullable=True),
        sa.CheckConstraint(
            "requested_role IN ('owner', 'admin', 'editor', 'viewer')",
            name="ck_enterprise_ownership_claim_role",
        ),
        sa.CheckConstraint(
            "status IN ('submitted', 'under_review', 'approved', 'rejected', 'withdrawn')",
            name="ck_enterprise_ownership_claim_status",
        ),
        sa.CheckConstraint(
            "(status IN ('submitted', 'under_review', 'withdrawn') "
            " AND decided_at IS NULL AND decided_by_account_id IS NULL "
            " AND decision_reason IS NULL) "
            "OR (status IN ('approved', 'rejected') "
            " AND decided_at IS NOT NULL AND decided_by_account_id IS NOT NULL "
            " AND decision_reason IS NOT NULL)",
            name="ck_enterprise_ownership_claim_decision_consistency",
        ),
    )
    op.create_index(
        "ix_enterprise_ownership_claim_enterprise",
        "enterprise_ownership_claim",
        ["enterprise_id", "status"],
    )
    op.create_index(
        "uq_enterprise_ownership_claim_pending",
        "enterprise_ownership_claim",
        ["claimant_account_id", "enterprise_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('submitted', 'under_review')"),
    )

    op.drop_constraint(
        "ck_enterprise_membership_event_action",
        "enterprise_membership_event",
        type_="check",
    )
    op.create_check_constraint(
        "ck_enterprise_membership_event_action",
        "enterprise_membership_event",
        f"action IN ({NEW_MEMBERSHIP_EVENT_ACTIONS})",
    )

    op.execute(
        """
        INSERT INTO platform_permission
            (permission_code, permission_name, resource_type, action_code, description)
        VALUES
            ('platform_access.offboard',
             'Offboard platform operators',
             'platform_access',
             'offboard',
             'Revoke another operator''s active platform role assignments for '
             'offboarding; never grants roles, never self-revokes, never '
             'removes the last active platform_admin')
        ON CONFLICT (permission_code) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO platform_role_permission (role_id, permission_id)
        SELECT r.id, p.id
        FROM platform_role r
        JOIN platform_permission p ON p.permission_code = 'platform_access.offboard'
        WHERE r.role_code = 'platform_admin'
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    bind = op.get_bind()

    registration_count = bind.execute(
        sa.text("SELECT count(*) FROM enterprise_registration")
    ).scalar_one()
    claim_count = bind.execute(
        sa.text("SELECT count(*) FROM enterprise_ownership_claim")
    ).scalar_one()
    if registration_count or claim_count:
        raise RuntimeError(
            "Cannot downgrade self-service enterprise onboarding while "
            f"{registration_count} registration row(s) and {claim_count} claim "
            "row(s) exist. Use the documented forward-recovery procedure instead."
        )
    created_events = bind.execute(
        sa.text(
            "SELECT count(*) FROM enterprise_membership_event WHERE action = 'created'"
        )
    ).scalar_one()
    if created_events:
        raise RuntimeError(
            "Cannot downgrade while enterprise_membership_event rows with "
            "action='created' exist; they are append-only history. Use the "
            "documented forward-recovery procedure instead."
        )

    op.execute(
        """
        DELETE FROM platform_role_permission
        WHERE permission_id IN (
            SELECT id FROM platform_permission
            WHERE permission_code = 'platform_access.offboard'
        )
        """
    )
    op.execute(
        "DELETE FROM platform_permission WHERE permission_code = 'platform_access.offboard'"
    )

    op.drop_constraint(
        "ck_enterprise_membership_event_action",
        "enterprise_membership_event",
        type_="check",
    )
    op.create_check_constraint(
        "ck_enterprise_membership_event_action",
        "enterprise_membership_event",
        f"action IN ({OLD_MEMBERSHIP_EVENT_ACTIONS})",
    )

    op.drop_index(
        "uq_enterprise_ownership_claim_pending",
        table_name="enterprise_ownership_claim",
    )
    op.drop_index(
        "ix_enterprise_ownership_claim_enterprise",
        table_name="enterprise_ownership_claim",
    )
    op.drop_table("enterprise_ownership_claim")

    op.drop_index(
        "uq_enterprise_registration_pending_identity",
        table_name="enterprise_registration",
    )
    op.drop_index(
        "uq_enterprise_registration_pending_name",
        table_name="enterprise_registration",
    )
    op.drop_index(
        "uq_enterprise_registration_idempotency",
        table_name="enterprise_registration",
    )
    op.drop_index(
        "ix_enterprise_registration_status",
        table_name="enterprise_registration",
    )
    op.drop_table("enterprise_registration")

"""Seed platform operations console roles and permissions.

Revision ID: 0014_platform_admin_console
Revises: 0013_group_production

Adds an explicit platform console role. No account is granted any role by this
migration; grants remain database-backed and auditable through the existing
platform access API or reviewed operator bootstrap.
"""

from alembic import op

revision = "0014_platform_admin_console"
down_revision = "0013_group_production"
branch_labels = None
depends_on = None


PERMISSIONS = (
    ("platform_admin.read", "Read platform operations console", "platform_admin", "read"),
    ("platform_admin.manage", "Manage platform operations", "platform_admin", "manage"),
    ("platform_audit.read", "Read platform security audit", "platform_audit", "read"),
)

ROLE_CODE = "platform_admin"
ROLE_PERMISSIONS = (
    "platform_admin.read",
    "platform_admin.manage",
    "platform_audit.read",
    "supplier_application.read",
    "supplier_application.review",
    "supplier_application.request_supplement",
    "supplier_application.decide",
)


def upgrade() -> None:
    for code, name, resource_type, action_code in PERMISSIONS:
        op.execute(
            f"""
            INSERT INTO platform_permission
                (permission_code, permission_name, resource_type, action_code, description)
            VALUES
                ('{code}', '{name}', '{resource_type}', '{action_code}', '{name}')
            ON CONFLICT (permission_code) DO NOTHING
            """
        )

    op.execute(
        f"""
        INSERT INTO platform_role (role_code, role_name, description)
        VALUES
            ('{ROLE_CODE}', 'Platform administrator',
             'Operate the platform console: review, enterprise and user administration, audit')
        ON CONFLICT (role_code) DO NOTHING
        """
    )

    for code in ROLE_PERMISSIONS:
        op.execute(
            f"""
            INSERT INTO platform_role_permission (role_id, permission_id)
            SELECT r.id, p.id
            FROM platform_role r
            JOIN platform_permission p ON p.permission_code = '{code}'
            WHERE r.role_code = '{ROLE_CODE}'
            ON CONFLICT DO NOTHING
            """
        )


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM platform_role_permission
        WHERE role_id IN (SELECT id FROM platform_role WHERE role_code = 'platform_admin')
        """
    )
    # Fails deliberately if any account still holds the role; resolve grants first.
    op.execute("DELETE FROM platform_role WHERE role_code = 'platform_admin'")
    op.execute(
        """
        DELETE FROM platform_permission
        WHERE permission_code IN
            ('platform_admin.read', 'platform_admin.manage', 'platform_audit.read')
        """
    )

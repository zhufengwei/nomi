"""Seed isolated data for the platform-admin Chromium E2E.

Usage (against an isolated development database only):

    DATABASE_URL=postgresql+asyncpg://... \
        python scripts/seed_platform_admin_e2e.py \
        --admin-subject pa-admin-RUN --owner-subject pa-owner-RUN \
        --enterprise-admin-subject pa-ent-admin-RUN --suffix RUN

Prints a JSON object with the created identifiers. The script never touches
production data and uses a unique suffix for every row it creates.
"""

import argparse
import json
import os
import uuid
from datetime import UTC, datetime

import psycopg


def sync_url(value: str) -> str:
    return value.replace("postgresql+asyncpg://", "postgresql://").replace(
        "postgresql+psycopg://", "postgresql://"
    )


def upsert_account(connection, provider_id: str, subject: str, email: str, name: str) -> str:
    row = connection.execute(
        """
        INSERT INTO user_account(identity_provider, subject_id, email, display_name,
                                 account_status)
        VALUES (%s, %s, %s, %s, 'active')
        ON CONFLICT (identity_provider, subject_id)
        DO UPDATE SET email = EXCLUDED.email, display_name = EXCLUDED.display_name
        RETURNING id::text
        """,
        (provider_id, subject, email, name),
    ).fetchone()
    return row[0]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider-id", default="nomi_oidc")
    parser.add_argument("--admin-subject", required=True)
    parser.add_argument("--owner-subject", required=True)
    parser.add_argument("--enterprise-admin-subject", required=True)
    parser.add_argument(
        "--operator-subject",
        default=None,
        help="Optional second platform_admin operator used by offboarding E2E.",
    )
    parser.add_argument("--suffix", required=True)
    args = parser.parse_args()

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("DATABASE_URL is required")

    suffix = args.suffix
    now = datetime.now(UTC)
    result: dict[str, str] = {"suffix": suffix}

    with psycopg.connect(sync_url(database_url)) as connection:
        admin_id = upsert_account(
            connection,
            args.provider_id,
            args.admin_subject,
            f"pa-admin-{suffix}@example.test",
            "平台管理员 E2E",
        )
        owner_id = upsert_account(
            connection,
            args.provider_id,
            args.owner_subject,
            f"pa-owner-{suffix}@example.test",
            "企业 Owner E2E",
        )
        enterprise_admin_id = upsert_account(
            connection,
            args.provider_id,
            args.enterprise_admin_subject,
            f"pa-ent-admin-{suffix}@example.test",
            "企业 Admin E2E",
        )

        operator_id = None
        if args.operator_subject:
            operator_id = upsert_account(
                connection,
                args.provider_id,
                args.operator_subject,
                f"pa-operator-{suffix}@example.test",
                "平台操作员 E2E",
            )

        enterprise_id = connection.execute(
            """
            INSERT INTO enterprise(legal_name, country_code, registration_status,
                                   profile_description)
            VALUES (%s, 'CN', 'active', %s)
            RETURNING id::text
            """,
            (
                f"平台后台 E2E 企业 {suffix}",
                "仅用于平台管理后台端到端测试的隔离企业数据。",
            ),
        ).fetchone()[0]

        for account_id, role in ((owner_id, "owner"), (enterprise_admin_id, "admin")):
            connection.execute(
                """
                INSERT INTO enterprise_membership
                    (user_account_id, enterprise_id, membership_role,
                     membership_status, joined_at)
                VALUES (%s, %s, %s, 'active', now())
                """,
                (account_id, enterprise_id, role),
            )

        connection.execute(
            """
            INSERT INTO user_platform_role(user_account_id, role_id, assigned_by_account_id)
            SELECT %s, r.id, %s
            FROM platform_role r
            WHERE r.role_code = 'platform_admin'
            """,
            (admin_id, admin_id),
        )
        if operator_id:
            connection.execute(
                """
                INSERT INTO user_platform_role(user_account_id, role_id, assigned_by_account_id)
                SELECT %s, r.id, %s
                FROM platform_role r
                WHERE r.role_code = 'platform_admin'
                """,
                (operator_id, admin_id),
            )

        application_id = connection.execute(
            """
            INSERT INTO supplier_application
                (applicant_account_id, application_kind, enterprise_id, status,
                 current_revision_no, submitted_at)
            VALUES (%s, 'new_supplier', %s, 'submitted', 1, %s)
            RETURNING id::text
            """,
            (owner_id, enterprise_id, now),
        ).fetchone()[0]

        connection.execute(
            """
            INSERT INTO supplier_application_revision
                (application_id, revision_no, payload, submitted_by_account_id, content_sha256)
            VALUES (%s, 1, %s::jsonb, %s, %s)
            """,
            (
                application_id,
                json.dumps(
                    {
                        "enterprise": {
                            "legal_name": f"平台后台 E2E 企业 {suffix}",
                            "country_code": "CN",
                        },
                        "e2e": True,
                    },
                    ensure_ascii=False,
                ),
                owner_id,
                "0" * 64,
            ),
        )

        attachment_id = connection.execute(
            """
            INSERT INTO supplier_application_attachment
                (application_id, step_code, storage_key, file_name, mime_type,
                 file_size_bytes, uploaded_by_account_id, attachment_status, scan_status)
            VALUES (%s, 'enterprise', %s, %s, 'application/pdf', 1024, %s,
                    'legacy_unverified', 'unknown')
            RETURNING id::text
            """,
            (
                application_id,
                f"e2e/{suffix}/enterprise-profile.pdf",
                f"enterprise-profile-{suffix}.pdf",
                owner_id,
            ),
        ).fetchone()[0]

    result.update(
        {
            "admin_id": admin_id,
            "owner_id": owner_id,
            "enterprise_admin_id": enterprise_admin_id,
            "operator_id": operator_id,
            "enterprise_id": enterprise_id,
            "application_id": application_id,
            "attachment_id": attachment_id,
        }
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()

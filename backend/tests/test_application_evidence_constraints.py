from uuid import uuid4

import pytest
from runtime_role_helper import as_runtime_role, ensure_runtime_role
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.core.config import get_settings


def _engine():
    return create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))


def _scalar(connection, sql: str, params: dict):
    return connection.execute(text(sql), params).scalar_one()


def test_application_revision_and_admission_evidence_identity() -> None:
    engine = _engine()
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            suffix = uuid4().hex
            applicant = _scalar(
                connection,
                """
                INSERT INTO user_account (identity_provider, subject_id)
                VALUES ('test', :subject) RETURNING id
                """,
                {"subject": f"application-applicant-{suffix}"},
            )
            reviewer = _scalar(
                connection,
                """
                INSERT INTO user_account (identity_provider, subject_id)
                VALUES ('test', :subject) RETURNING id
                """,
                {"subject": f"application-reviewer-{suffix}"},
            )
            approver = _scalar(
                connection,
                """
                INSERT INTO user_account (identity_provider, subject_id)
                VALUES ('test', :subject) RETURNING id
                """,
                {"subject": f"application-approver-{suffix}"},
            )
            enterprise_a = _scalar(
                connection,
                """
                INSERT INTO enterprise (legal_name, country_code)
                VALUES (:name, 'CN') RETURNING id
                """,
                {"name": f"Application Enterprise A {suffix}"},
            )
            enterprise_b = _scalar(
                connection,
                """
                INSERT INTO enterprise (legal_name, country_code)
                VALUES (:name, 'CN') RETURNING id
                """,
                {"name": f"Application Enterprise B {suffix}"},
            )
            factory_a = _scalar(
                connection,
                "INSERT INTO factory_profile (profile_name) VALUES (:name) RETURNING id",
                {"name": f"Application Factory A {suffix}"},
            )
            factory_b = _scalar(
                connection,
                "INSERT INTO factory_profile (profile_name) VALUES (:name) RETURNING id",
                {"name": f"Application Factory B {suffix}"},
            )
            application_a = _scalar(
                connection,
                """
                INSERT INTO supplier_application
                    (applicant_account_id, application_kind,
                     enterprise_id, target_factory_profile_id)
                VALUES (:account_id, 'existing_factory', :enterprise_id, :factory_id)
                RETURNING id
                """,
                {
                    "account_id": applicant,
                    "enterprise_id": enterprise_a,
                    "factory_id": factory_a,
                },
            )
            application_b = _scalar(
                connection,
                """
                INSERT INTO supplier_application
                    (applicant_account_id, application_kind,
                     enterprise_id, target_factory_profile_id)
                VALUES (:account_id, 'existing_factory', :enterprise_id, :factory_id)
                RETURNING id
                """,
                {
                    "account_id": applicant,
                    "enterprise_id": enterprise_a,
                    "factory_id": factory_b,
                },
            )
            revision_a = _scalar(
                connection,
                """
                INSERT INTO supplier_application_revision
                    (application_id, revision_no, payload, submitted_by_account_id)
                VALUES (:application_id, 1, '{}'::jsonb, :account_id)
                RETURNING id
                """,
                {"application_id": application_a, "account_id": applicant},
            )
            revision_b = _scalar(
                connection,
                """
                INSERT INTO supplier_application_revision
                    (application_id, revision_no, payload, submitted_by_account_id)
                VALUES (:application_id, 1, '{}'::jsonb, :account_id)
                RETURNING id
                """,
                {"application_id": application_b, "account_id": applicant},
            )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application_review_event
                            (application_id, revision_id, reviewer_account_id, action)
                        VALUES (:application_id, :revision_id, :reviewer_id, 'start_review')
                        """
                    ),
                    {
                        "application_id": application_a,
                        "revision_id": revision_b,
                        "reviewer_id": reviewer,
                    },
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application_attachment
                            (application_id, revision_id, step_code, storage_key,
                             uploaded_by_account_id)
                        VALUES (:application_id, :revision_id, 'enterprise',
                                :storage_key, :uploader_id)
                        """
                    ),
                    {
                        "application_id": application_a,
                        "revision_id": revision_b,
                        "storage_key": f"cross-application-{suffix}",
                        "uploader_id": applicant,
                    },
                )

            with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_admission
                            (enterprise_id, factory_profile_id, application_id,
                             approved_by_account_id)
                        VALUES (:enterprise_id, :factory_id, :application_id, :approver_id)
                        """
                    ),
                    {
                        "enterprise_id": enterprise_b,
                        "factory_id": factory_b,
                        "application_id": application_a,
                        "approver_id": approver,
                    },
                )

            with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_admission
                            (enterprise_id, factory_profile_id, application_id,
                             approved_by_account_id)
                        VALUES (:enterprise_id, :factory_id, :application_id, :approver_id)
                        """
                    ),
                    {
                        "enterprise_id": enterprise_a,
                        "factory_id": factory_b,
                        "application_id": application_a,
                        "approver_id": approver,
                    },
                )

            ensure_runtime_role(connection, "supplier_application_revision")

            with as_runtime_role(connection):
                with pytest.raises(ProgrammingError), connection.begin_nested():
                    connection.execute(
                        text(
                            """
                            UPDATE supplier_application_revision
                            SET payload = '{"rewritten": true}'::jsonb
                            WHERE id = :revision_id
                            """
                        ),
                        {"revision_id": revision_a},
                    )

                with pytest.raises(ProgrammingError), connection.begin_nested():
                    connection.execute(
                        text(
                            "DELETE FROM supplier_application_revision WHERE id = :revision_id"
                        ),
                        {"revision_id": revision_a},
                    )

            connection.execute(
                text(
                    """
                    INSERT INTO supplier_application_review_event
                        (application_id, revision_id, reviewer_account_id, action)
                    VALUES (:application_id, :revision_id, :reviewer_id, 'start_review')
                    """
                ),
                {
                    "application_id": application_a,
                    "revision_id": revision_a,
                    "reviewer_id": reviewer,
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO supplier_application_attachment
                        (application_id, revision_id, step_code, storage_key,
                         uploaded_by_account_id)
                    VALUES (:application_id, :revision_id, 'enterprise',
                            :storage_key, :uploader_id)
                    """
                ),
                {
                    "application_id": application_a,
                    "revision_id": revision_a,
                    "storage_key": f"matching-application-{suffix}",
                    "uploader_id": applicant,
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO supplier_admission
                        (enterprise_id, factory_profile_id, application_id,
                         approved_by_account_id)
                    VALUES (:enterprise_id, :factory_id, :application_id, :approver_id)
                    """
                ),
                {
                    "enterprise_id": enterprise_a,
                    "factory_id": factory_a,
                    "application_id": application_a,
                    "approver_id": approver,
                },
            )
        finally:
            transaction.rollback()

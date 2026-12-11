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


def test_claim_evidence_constraints_and_approval_identity() -> None:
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
                {"subject": f"claim-applicant-{suffix}"},
            )
            reviewer = _scalar(
                connection,
                """
                INSERT INTO user_account (identity_provider, subject_id)
                VALUES ('test', :subject) RETURNING id
                """,
                {"subject": f"claim-reviewer-{suffix}"},
            )
            approver = _scalar(
                connection,
                """
                INSERT INTO user_account (identity_provider, subject_id)
                VALUES ('test', :subject) RETURNING id
                """,
                {"subject": f"claim-approver-{suffix}"},
            )
            enterprise_a = _scalar(
                connection,
                """
                INSERT INTO enterprise (legal_name, country_code)
                VALUES (:name, 'CN') RETURNING id
                """,
                {"name": f"Claim Enterprise A {suffix}"},
            )
            enterprise_b = _scalar(
                connection,
                """
                INSERT INTO enterprise (legal_name, country_code)
                VALUES (:name, 'CN') RETURNING id
                """,
                {"name": f"Claim Enterprise B {suffix}"},
            )
            factory_a = _scalar(
                connection,
                "INSERT INTO factory_profile (profile_name) VALUES (:name) RETURNING id",
                {"name": f"Claim Factory A {suffix}"},
            )
            factory_b = _scalar(
                connection,
                "INSERT INTO factory_profile (profile_name) VALUES (:name) RETURNING id",
                {"name": f"Claim Factory B {suffix}"},
            )
            relation_a = _scalar(
                connection,
                """
                INSERT INTO enterprise_factory_relation
                    (enterprise_id, factory_profile_id, relation_type)
                VALUES (:enterprise_id, :factory_id, 'owner') RETURNING id
                """,
                {"enterprise_id": enterprise_a, "factory_id": factory_a},
            )
            instance_relation_b = _scalar(
                connection,
                """
                INSERT INTO enterprise_factory_relation
                    (enterprise_id, factory_profile_id, relation_type)
                VALUES (:enterprise_id, :factory_id, 'owner') RETURNING id
                """,
                {"enterprise_id": enterprise_b, "factory_id": factory_b},
            )
            claim_a = _scalar(
                connection,
                """
                INSERT INTO enterprise_claim_request
                    (applicant_account_id, enterprise_id, factory_profile_id,
                     requested_relation_type)
                VALUES (:applicant, :enterprise_id, :factory_id, 'owner')
                RETURNING id
                """,
                {
                    "applicant": applicant,
                    "enterprise_id": enterprise_a,
                    "factory_id": factory_a,
                },
            )
            claim_b = _scalar(
                connection,
                """
                INSERT INTO enterprise_claim_request
                    (applicant_account_id, enterprise_id, factory_profile_id,
                     requested_relation_type)
                VALUES (:applicant, :enterprise_id, :factory_id, 'owner')
                RETURNING id
                """,
                {
                    "applicant": applicant,
                    "enterprise_id": enterprise_b,
                    "factory_id": factory_b,
                },
            )
            revision_a = _scalar(
                connection,
                """
                INSERT INTO factory_claim_revision
                    (claim_request_id, revision_no, payload, submitted_by_account_id)
                VALUES (:claim_id, 1, '{}'::jsonb, :account_id) RETURNING id
                """,
                {"claim_id": claim_a, "account_id": applicant},
            )
            revision_b = _scalar(
                connection,
                """
                INSERT INTO factory_claim_revision
                    (claim_request_id, revision_no, payload, submitted_by_account_id)
                VALUES (:claim_id, 1, '{}'::jsonb, :account_id) RETURNING id
                """,
                {"claim_id": claim_b, "account_id": applicant},
            )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO claim_attachment
                            (claim_request_id, revision_id, storage_key,
                             uploaded_by_account_id)
                        VALUES (:claim_id, :revision_id, :storage_key, :uploader)
                        """
                    ),
                    {
                        "claim_id": claim_a,
                        "revision_id": revision_b,
                        "storage_key": f"claim-cross-{suffix}",
                        "uploader": applicant,
                    },
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_claim_review_event
                            (claim_request_id, revision_id, reviewer_account_id, action)
                        VALUES (:claim_id, :revision_id, :reviewer, 'start_review')
                        """
                    ),
                    {
                        "claim_id": claim_a,
                        "revision_id": revision_b,
                        "reviewer": reviewer,
                    },
                )

            with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        UPDATE enterprise_claim_request
                        SET status = 'approved',
                            approved_enterprise_factory_relation_id = :relation_id,
                            approved_by_account_id = :approver,
                            approved_at = now()
                        WHERE id = :claim_id
                        """
                    ),
                    {
                        "claim_id": claim_a,
                        "relation_id": instance_relation_b,
                        "approver": approver,
                    },
                )

            with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        UPDATE enterprise_claim_request
                        SET requested_relation_type = 'operator',
                            status = 'approved',
                            approved_enterprise_factory_relation_id = :relation_id,
                            approved_by_account_id = :approver,
                            approved_at = now()
                        WHERE id = :claim_id
                        """
                    ),
                    {
                        "claim_id": claim_a,
                        "relation_id": relation_a,
                        "approver": approver,
                    },
                )

            ensure_runtime_role(connection, "factory_claim_revision")

            with as_runtime_role(connection):
                with pytest.raises(ProgrammingError), connection.begin_nested():
                    connection.execute(
                        text(
                            """
                            UPDATE factory_claim_revision
                            SET payload = '{"rewritten": true}'::jsonb
                            WHERE id = :revision_id
                            """
                        ),
                        {"revision_id": revision_a},
                    )

                with pytest.raises(ProgrammingError), connection.begin_nested():
                    connection.execute(
                        text("DELETE FROM factory_claim_revision WHERE id = :revision_id"),
                        {"revision_id": revision_a},
                    )

            review_event = _scalar(
                connection,
                """
                INSERT INTO factory_claim_review_event
                    (claim_request_id, revision_id, reviewer_account_id, action)
                VALUES (:claim_id, :revision_id, :reviewer, 'start_review')
                RETURNING id
                """,
                {
                    "claim_id": claim_a,
                    "revision_id": revision_a,
                    "reviewer": reviewer,
                },
            )

            with pytest.raises(ProgrammingError), connection.begin_nested():
                connection.execute(
                    text(
                        "UPDATE factory_claim_review_event SET comment = 'rewrite' WHERE id = :id"
                    ),
                    {"id": review_event},
                )

            with pytest.raises(ProgrammingError), connection.begin_nested():
                connection.execute(
                    text("DELETE FROM factory_claim_review_event WHERE id = :id"),
                    {"id": review_event},
                )

            connection.execute(
                text(
                    """
                    UPDATE enterprise_claim_request
                    SET status = 'approved',
                        approved_enterprise_factory_relation_id = :relation_id,
                        approved_by_account_id = :approver,
                        approved_at = now()
                    WHERE id = :claim_id
                    """
                ),
                {
                    "claim_id": claim_a,
                    "relation_id": relation_a,
                    "approver": approver,
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO claim_attachment
                        (claim_request_id, revision_id, storage_key,
                         uploaded_by_account_id)
                    VALUES (:claim_id, :revision_id, :storage_key, :uploader)
                    """
                ),
                {
                    "claim_id": claim_a,
                    "revision_id": revision_a,
                    "storage_key": f"claim-matching-{suffix}",
                    "uploader": applicant,
                },
            )
        finally:
            transaction.rollback()

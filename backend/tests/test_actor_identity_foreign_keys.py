from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.core.config import get_settings


def _engine():
    return create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))


def _scalar(connection, sql: str, params: dict):
    return connection.execute(text(sql), params).scalar_one()


def test_actor_columns_require_existing_accounts() -> None:
    """Every evidence actor must reference a real user_account row.

    These foreign keys prove account existence only; platform review authority
    and enterprise membership are separate authorization concerns.
    """
    engine = _engine()
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            suffix = uuid4().hex
            valid_account = _scalar(
                connection,
                """
                INSERT INTO user_account (identity_provider, subject_id)
                VALUES ('test', :subject) RETURNING id
                """,
                {"subject": f"actor-valid-{suffix}"},
            )
            missing_account = uuid4()
            enterprise = _scalar(
                connection,
                """
                INSERT INTO enterprise (legal_name, country_code)
                VALUES (:name, 'CN') RETURNING id
                """,
                {"name": f"Actor Enterprise {suffix}"},
            )
            factory = _scalar(
                connection,
                "INSERT INTO factory_profile (profile_name) VALUES (:name) RETURNING id",
                {"name": f"Actor Factory {suffix}"},
            )
            application = _scalar(
                connection,
                """
                INSERT INTO supplier_application
                    (applicant_account_id, application_kind, enterprise_id,
                     target_factory_profile_id)
                VALUES (:account_id, 'existing_factory', :enterprise_id, :factory_id)
                RETURNING id
                """,
                {
                    "account_id": valid_account,
                    "enterprise_id": enterprise,
                    "factory_id": factory,
                },
            )
            revision = _scalar(
                connection,
                """
                INSERT INTO supplier_application_revision
                    (application_id, revision_no, payload, submitted_by_account_id)
                VALUES (:application_id, 1, '{}'::jsonb, :account_id)
                RETURNING id
                """,
                {"application_id": application, "account_id": valid_account},
            )
            claim = _scalar(
                connection,
                """
                INSERT INTO enterprise_claim_request
                    (applicant_account_id, enterprise_id, factory_profile_id,
                     requested_relation_type)
                VALUES (:account_id, :enterprise_id, :factory_id, 'owner')
                RETURNING id
                """,
                {
                    "account_id": valid_account,
                    "enterprise_id": enterprise,
                    "factory_id": factory,
                },
            )
            claim_revision = _scalar(
                connection,
                """
                INSERT INTO factory_claim_revision
                    (claim_request_id, revision_no, payload, submitted_by_account_id)
                VALUES (:claim_id, 1, '{}'::jsonb, :account_id)
                RETURNING id
                """,
                {"claim_id": claim, "account_id": valid_account},
            )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application
                            (applicant_account_id, application_kind, enterprise_id,
                             target_factory_profile_id)
                        VALUES (:account_id, 'existing_factory', :enterprise_id, :factory_id)
                        """
                    ),
                    {
                        "account_id": missing_account,
                        "enterprise_id": enterprise,
                        "factory_id": factory,
                    },
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application_revision
                            (application_id, revision_no, payload, submitted_by_account_id)
                        VALUES (:application_id, 2, '{}'::jsonb, :account_id)
                        """
                    ),
                    {"application_id": application, "account_id": missing_account},
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application_review_event
                            (application_id, revision_id, reviewer_account_id, action)
                        VALUES (:application_id, :revision_id, :account_id, 'start_review')
                        """
                    ),
                    {
                        "application_id": application,
                        "revision_id": revision,
                        "account_id": missing_account,
                    },
                )

            with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_admission
                            (enterprise_id, factory_profile_id, application_id,
                             approved_by_account_id)
                        VALUES (:enterprise_id, :factory_id, :application_id, :account_id)
                        """
                    ),
                    {
                        "enterprise_id": enterprise,
                        "factory_id": factory,
                        "application_id": application,
                        "account_id": missing_account,
                    },
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_claim_request
                            (applicant_account_id, enterprise_id, factory_profile_id,
                             requested_relation_type)
                        VALUES (:account_id, :enterprise_id, :factory_id, 'owner')
                        """
                    ),
                    {
                        "account_id": missing_account,
                        "enterprise_id": enterprise,
                        "factory_id": factory,
                    },
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_claim_revision
                            (claim_request_id, revision_no, payload, submitted_by_account_id)
                        VALUES (:claim_id, 2, '{}'::jsonb, :account_id)
                        """
                    ),
                    {"claim_id": claim, "account_id": missing_account},
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_claim_review_event
                            (claim_request_id, revision_id, reviewer_account_id, action)
                        VALUES (:claim_id, :revision_id, :account_id, 'start_review')
                        """
                    ),
                    {
                        "claim_id": claim,
                        "revision_id": claim_revision,
                        "account_id": missing_account,
                    },
                )

            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO claim_attachment
                            (claim_request_id, revision_id, storage_key,
                             uploaded_by_account_id)
                        VALUES (:claim_id, :revision_id, :storage_key, :account_id)
                        """
                    ),
                    {
                        "claim_id": claim,
                        "revision_id": claim_revision,
                        "storage_key": f"actor-claim-{suffix}",
                        "account_id": missing_account,
                    },
                )
        finally:
            transaction.rollback()

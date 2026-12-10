import hashlib
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings


def test_supplier_upload_intent_is_hash_only_unique_and_single_terminal_state() -> None:
    settings = get_settings()
    engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
    suffix = uuid4().hex
    account_id = None
    application_id = None

    try:
        with engine.begin() as connection:
            account_id = connection.execute(
                text(
                    """
                    INSERT INTO user_account(identity_provider,subject_id,email,display_name)
                    VALUES ('upload-intent-test',:subject,:email,'Upload intent test')
                    RETURNING id
                    """
                ),
                {
                    "subject": suffix,
                    "email": f"{suffix}@upload-intent-test.invalid",
                },
            ).scalar_one()
            application_id = connection.execute(
                text(
                    """
                    INSERT INTO supplier_application
                        (applicant_account_id,application_kind,status,current_revision_no)
                    VALUES (CAST(:account_id AS uuid),'new_supplier','draft',0)
                    RETURNING id
                    """
                ),
                {"account_id": str(account_id)},
            ).scalar_one()

            intent = {
                "id": uuid4(),
                "application_id": application_id,
                "account_id": account_id,
                "step_code": "site_media",
                "storage_key": f"private/supplier/{suffix}/{uuid4().hex}",
                "token_hash": "a" * 64,
                "filename": "factory-evidence.pdf",
                "mime": "application/pdf",
                "size": 1024,
            }
            insert_sql = text(
                """
                INSERT INTO supplier_attachment_upload_intent
                    (id,application_id,created_by_account_id,step_code,storage_key,
                     token_sha256,original_filename,declared_mime_type,
                     expected_size_bytes,expires_at)
                VALUES
                    (:id,:application_id,:account_id,:step_code,:storage_key,
                     :token_hash,:filename,:mime,:size,now() + interval '10 minutes')
                """
            )
            connection.execute(insert_sql, intent)

            duplicate = {
                **intent,
                "id": uuid4(),
                "storage_key": f"private/supplier/{suffix}/other",
            }
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(insert_sql, duplicate)

            terminal_conflict = {
                **intent,
                "id": uuid4(),
                "storage_key": f"private/supplier/{suffix}/terminal",
                "token_hash": "b" * 64,
            }
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_attachment_upload_intent
                            (id,application_id,created_by_account_id,step_code,storage_key,
                             token_sha256,original_filename,declared_mime_type,
                             expected_size_bytes,expires_at,consumed_at,revoked_at)
                        VALUES
                            (:id,:application_id,:account_id,:step_code,:storage_key,
                             :token_hash,:filename,:mime,:size,now() + interval '10 minutes',
                             now(),now())
                        """
                    ),
                    terminal_conflict,
                )
    finally:
        if application_id is not None and account_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "DELETE FROM supplier_attachment_upload_intent "
                        "WHERE application_id = CAST(:id AS uuid)"
                    ),
                    {"id": str(application_id)},
                )
                connection.execute(
                    text("DELETE FROM supplier_application WHERE id = CAST(:id AS uuid)"),
                    {"id": str(application_id)},
                )
                connection.execute(
                    text("DELETE FROM user_account WHERE id = CAST(:id AS uuid)"),
                    {"id": str(account_id)},
                )
        engine.dispose()


def test_consumed_upload_intent_has_unique_restrictive_attachment_link() -> None:
    settings = get_settings()
    engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
    try:
        with engine.connect() as connection:
            column = connection.execute(
                text(
                    """
                    SELECT is_nullable
                    FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = 'supplier_attachment_upload_intent'
                      AND column_name = 'consumed_attachment_id'
                    """
                )
            ).scalar_one_or_none()
            constraints = dict(
                connection.execute(
                    text(
                        """
                        SELECT conname, contype
                        FROM pg_constraint
                        WHERE conrelid = 'supplier_attachment_upload_intent'::regclass
                          AND conname IN (
                              'fk_supplier_upload_intent_consumed_attachment',
                              'uq_supplier_upload_intent_consumed_attachment'
                          )
                        """
                    )
                ).all()
            )
        assert column == "YES"
        assert constraints == {
            "fk_supplier_upload_intent_consumed_attachment": "f",
            "uq_supplier_upload_intent_consumed_attachment": "u",
        }
    finally:
        engine.dispose()


def test_maintenance_revokes_only_expired_unused_upload_intents() -> None:
    from app.storage.maintenance import revoke_expired_upload_intents

    settings = get_settings()
    engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
    suffix = uuid4().hex
    account_id = None
    application_id = None
    intent_ids: dict[str, object] = {}
    try:
        with engine.begin() as connection:
            account_id = connection.execute(
                text(
                    """
                    INSERT INTO user_account(identity_provider,subject_id,email,display_name)
                    VALUES ('upload-maintenance-test',:subject,:email,'Upload maintenance test')
                    RETURNING id
                    """
                ),
                {"subject": suffix, "email": f"{suffix}@upload-maintenance.invalid"},
            ).scalar_one()
            application_id = connection.execute(
                text(
                    """
                    INSERT INTO supplier_application
                        (applicant_account_id,application_kind,status,current_revision_no)
                    VALUES (CAST(:account_id AS uuid),'new_supplier','draft',0)
                    RETURNING id
                    """
                ),
                {"account_id": str(account_id)},
            ).scalar_one()

            for name, expiry_sql, state_sql in (
                ("expired", "now() - interval '1 hour'", "NULL"),
                ("consumed", "now() - interval '1 hour'", "now()"),
                ("future", "now() + interval '1 hour'", "NULL"),
            ):
                intent_id = uuid4()
                intent_ids[name] = intent_id
                connection.execute(
                    text(
                        f"""
                        INSERT INTO supplier_attachment_upload_intent
                            (id,application_id,created_by_account_id,step_code,storage_key,
                             token_sha256,original_filename,declared_mime_type,
                             expected_size_bytes,created_at,expires_at,consumed_at)
                        VALUES
                            (:id,:application_id,:account_id,'site_media',:storage_key,
                             :token_hash,'evidence.pdf','application/pdf',10,
                             now() - interval '2 hours',{expiry_sql},{state_sql})
                        """
                    ),
                    {
                        "id": intent_id,
                        "application_id": application_id,
                        "account_id": account_id,
                        "storage_key": f"private/maintenance/{suffix}/{name}",
                        "token_hash": hashlib.sha256(f"{suffix}:{name}".encode()).hexdigest(),
                    },
                )

        assert revoke_expired_upload_intents(engine, batch_size=10) == 1

        with engine.connect() as connection:
            states = dict(
                connection.execute(
                    text(
                        """
                        SELECT id, revoked_at IS NOT NULL AS revoked
                        FROM supplier_attachment_upload_intent
                        WHERE application_id = CAST(:application_id AS uuid)
                        """
                    ),
                    {"application_id": str(application_id)},
                ).all()
            )
        assert states[intent_ids["expired"]] is True
        assert states[intent_ids["consumed"]] is False
        assert states[intent_ids["future"]] is False
        assert revoke_expired_upload_intents(engine, batch_size=10) == 0
    finally:
        if application_id is not None and account_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM supplier_attachment_upload_intent WHERE application_id = :id"),
                    {"id": application_id},
                )
                connection.execute(
                    text("DELETE FROM supplier_application WHERE id = :id"),
                    {"id": application_id},
                )
                connection.execute(
                    text("DELETE FROM user_account WHERE id = :id"),
                    {"id": account_id},
                )
        engine.dispose()

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings


def test_attachment_version_must_belong_to_linked_asset() -> None:
    settings = get_settings()
    engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
    suffix = uuid4().hex
    account_id = None
    application_id = None
    asset_a_id = uuid4()
    asset_b_id = uuid4()
    version_b_id = uuid4()
    attachment_id = uuid4()

    try:
        with engine.begin() as connection:
            account_id = connection.execute(
                text(
                    """
                    INSERT INTO user_account(identity_provider,subject_id,email,display_name)
                    VALUES ('attachment-test',:subject,:email,'Attachment test')
                    RETURNING id
                    """
                ),
                {
                    "subject": suffix,
                    "email": f"{suffix}@attachment-test.invalid",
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

            for asset_id, key in (
                (asset_a_id, f"private/{suffix}/asset-a"),
                (asset_b_id, f"private/{suffix}/asset-b"),
            ):
                connection.execute(
                    text(
                        """
                        INSERT INTO file_asset
                            (id,storage_key,original_name,mime_type,byte_size,sha256,
                             uploaded_by_account_id,ownership_scope,visibility)
                        VALUES
                            (:id,:key,'evidence.pdf','application/pdf',10,:digest,
                             CAST(:account_id AS uuid),'enterprise_owned','private')
                        """
                    ),
                    {
                        "id": asset_id,
                        "key": key,
                        "digest": "a" * 64,
                        "account_id": str(account_id),
                    },
                )

            connection.execute(
                text(
                    """
                    INSERT INTO file_asset_version
                        (id,file_asset_id,version_no,storage_key,sha256,byte_size)
                    VALUES
                        (:version_id,:asset_id,1,:key,:digest,10)
                    """
                ),
                {
                    "version_id": version_b_id,
                    "asset_id": asset_b_id,
                    "key": f"private/{suffix}/asset-b/version-1",
                    "digest": "a" * 64,
                },
            )

            # Both referenced rows exist, but the version belongs to asset B.
            # The composite FK must reject attaching it to asset A.
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                        text(
                            """
                            INSERT INTO supplier_application_attachment
                                (id,application_id,step_code,storage_key,uploaded_by_account_id,
                                 file_asset_id,file_asset_version_id,sha256)
                            VALUES
                                (:id,:application_id,'site_media',:key,CAST(:account_id AS uuid),
                                 :asset_a,:version_b,:digest)
                            """
                        ),
                        {
                            "id": attachment_id,
                            "application_id": application_id,
                            "key": f"legacy/{suffix}/mismatch",
                            "account_id": str(account_id),
                            "asset_a": asset_a_id,
                            "version_b": version_b_id,
                            "digest": "a" * 64,
                        },
                    )

            # The matching asset/version pair is accepted.
            matching_version_id = uuid4()
            connection.execute(
                text(
                    """
                    INSERT INTO file_asset_version
                        (id,file_asset_id,version_no,storage_key,sha256,byte_size)
                    VALUES
                        (:version_id,:asset_id,1,:key,:digest,10)
                    """
                ),
                {
                    "version_id": matching_version_id,
                    "asset_id": asset_a_id,
                    "key": f"private/{suffix}/asset-a/version-1",
                    "digest": "b" * 64,
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO supplier_application_attachment
                        (id,application_id,step_code,storage_key,uploaded_by_account_id,
                         file_asset_id,file_asset_version_id,sha256)
                    VALUES
                        (:id,:application_id,'site_media',:key,CAST(:account_id AS uuid),
                         :asset_a,:version_id,:digest)
                    """
                ),
                {
                    "id": attachment_id,
                    "application_id": application_id,
                    "key": f"legacy/{suffix}/matching",
                    "account_id": str(account_id),
                    "asset_a": asset_a_id,
                    "version_id": matching_version_id,
                    "digest": "b" * 64,
                },
            )

            status = connection.execute(
                text(
                    """
                    SELECT attachment_status, scan_status
                    FROM supplier_application_attachment WHERE id=:id
                    """
                ),
                {"id": attachment_id},
            ).one()
            assert status.attachment_status == "pending_validation"
            assert status.scan_status == "pending"

            scan_job_id = uuid4()
            callback_event_id = f"callback-{suffix}"
            connection.execute(
                text(
                    """
                    INSERT INTO supplier_attachment_scan_job
                        (id,attachment_id,file_asset_version_id,object_sha256,provider_id,
                         status,attempt_number,idempotency_key,callback_event_id,
                         callback_received_at,callback_timestamp,callback_body_sha256,verdict)
                    VALUES
                        (:id,:attachment_id,:version_id,:digest,'test-provider',
                         'clean',1,:idempotency_key,:event_id,now(),1790000000,:body_digest,'clean')
                    """
                ),
                {
                    "id": scan_job_id,
                    "attachment_id": attachment_id,
                    "version_id": matching_version_id,
                    "digest": "b" * 64,
                    "idempotency_key": f"scan-{suffix}-1",
                    "event_id": callback_event_id,
                    "body_digest": "c" * 64,
                },
            )

            # A callback event ID is a durable one-time key: even another
            # otherwise valid job cannot consume the same provider event.
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_attachment_scan_job
                            (id,attachment_id,file_asset_version_id,object_sha256,provider_id,
                             status,attempt_number,idempotency_key,callback_event_id,
                             callback_received_at,callback_timestamp,callback_body_sha256,verdict)
                        VALUES
                            (:id,:attachment_id,:version_id,:digest,'test-provider',
                             'clean',2,:idempotency_key,:event_id,now(),1790000000,:body_digest,'clean')
                        """
                    ),
                    {
                        "id": uuid4(),
                        "attachment_id": attachment_id,
                        "version_id": matching_version_id,
                        "digest": "b" * 64,
                        "idempotency_key": f"scan-{suffix}-2",
                        "event_id": callback_event_id,
                        "body_digest": "c" * 64,
                    },
                )

            # Database constraints must reject contradictory or incomplete
            # terminal verdicts even if a future callback handler regresses.
            invalid_rows = [
                {
                    "status": "submitted",
                    "verdict": "clean",
                    "provider_id": "test-provider",
                    "event_id": None,
                    "received_at": None,
                    "timestamp": None,
                    "body_digest": None,
                    "suffix": "contradictory",
                },
                {
                    "status": "clean",
                    "verdict": "clean",
                    "provider_id": "test-provider",
                    "event_id": None,
                    "received_at": None,
                    "timestamp": None,
                    "body_digest": None,
                    "suffix": "missing-callback-evidence",
                },
                {
                    "status": "queued",
                    "verdict": None,
                    "provider_id": "   ",
                    "event_id": None,
                    "received_at": None,
                    "timestamp": None,
                    "body_digest": None,
                    "suffix": "blank-provider",
                },
            ]
            for invalid in invalid_rows:
                with pytest.raises(IntegrityError), connection.begin_nested():
                    connection.execute(
                        text(
                            """
                            INSERT INTO supplier_attachment_scan_job
                                (id,attachment_id,file_asset_version_id,object_sha256,
                                 provider_id,status,attempt_number,idempotency_key,
                                 callback_event_id,callback_received_at,callback_timestamp,
                                 callback_body_sha256,verdict)
                            VALUES
                                (:id,:attachment_id,:version_id,:digest,:provider_id,
                                 :status,1,:idempotency_key,:event_id,:received_at,
                                 :timestamp,:body_digest,:verdict)
                            """
                        ),
                        {
                            "id": uuid4(),
                            "attachment_id": attachment_id,
                            "version_id": matching_version_id,
                            "digest": "b" * 64,
                            "provider_id": invalid["provider_id"],
                            "status": invalid["status"],
                            "idempotency_key": f"scan-{suffix}-{invalid['suffix']}",
                            "event_id": invalid["event_id"],
                            "received_at": invalid["received_at"],
                            "timestamp": invalid["timestamp"],
                            "body_digest": invalid["body_digest"],
                            "verdict": invalid["verdict"],
                        },
                    )

    finally:
        with engine.begin() as connection:
            if application_id:
                connection.execute(
                    text(
                        """
                        DELETE FROM supplier_attachment_scan_job
                        WHERE attachment_id IN (
                            SELECT id FROM supplier_application_attachment WHERE application_id=:id
                        )
                        """
                    ),
                    {"id": application_id},
                )
                connection.execute(
                    text("DELETE FROM supplier_application_attachment WHERE application_id=:id"),
                    {"id": application_id},
                )
                connection.execute(
                    text("DELETE FROM supplier_application WHERE id=:id"),
                    {"id": application_id},
                )
            connection.execute(
                text("DELETE FROM file_asset_version WHERE file_asset_id IN (:a,:b)"),
                {"a": asset_a_id, "b": asset_b_id},
            )
            connection.execute(
                text("DELETE FROM file_asset WHERE id IN (:a,:b)"),
                {"a": asset_a_id, "b": asset_b_id},
            )
            if account_id:
                connection.execute(
                    text("DELETE FROM user_account WHERE id=:id"),
                    {"id": account_id},
                )
        engine.dispose()

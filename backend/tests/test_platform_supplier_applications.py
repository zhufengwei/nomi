from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_platform_review_requires_separate_permissions_and_records_revision(monkeypatch) -> None:
    subject = f"platform-reviewer-{uuid4()}"
    applicant_subject = f"platform-applicant-{uuid4()}"
    settings = get_settings()
    engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
    application_id = None
    operator_id = None
    applicant_id = None
    attachment_id = None
    asset_id = None
    version_id = None

    def fake_verify(token, _settings):
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name="Test reviewer",
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)

    try:
        with TestClient(create_app()) as client:
            identity = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer reviewer-token"},
            )
            assert identity.status_code == 200, identity.text
            operator_id = identity.json()["id"]

            with engine.begin() as connection:
                applicant = connection.execute(
                    text(
                        """
                        INSERT INTO user_account(identity_provider,subject_id,email,display_name)
                        VALUES (:provider,:subject,:email,'Test applicant')
                        RETURNING id::text
                        """
                    ),
                    {
                        "provider": settings.oidc_provider_id,
                        "subject": applicant_subject,
                        "email": f"{applicant_subject}@example.test",
                    },
                ).scalar_one()
                applicant_id = applicant
                application = connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application
                            (applicant_account_id,application_kind,status,current_revision_no,submitted_at)
                        VALUES
                            (CAST(:applicant_id AS uuid),'new_supplier','submitted',1,now())
                        RETURNING id::text
                        """
                    ),
                    {"applicant_id": applicant_id},
                ).scalar_one()
                application_id = application
                attachment_id = str(uuid4())
                asset_id = str(uuid4())
                version_id = str(uuid4())
                wrong_asset_id = str(uuid4())
                digest = "c" * 64
                connection.execute(
                    text(
                        """
                        INSERT INTO file_asset
                            (id,storage_key,original_name,mime_type,byte_size,sha256,
                             uploaded_by_account_id,ownership_scope,visibility)
                        VALUES
                            (CAST(:asset_id AS uuid),:storage_key,'evidence.pdf',
                             'application/pdf',7,:digest,CAST(:applicant_id AS uuid),
                             'applicant_owned','private')
                        """
                    ),
                    {
                        "asset_id": asset_id,
                        "storage_key": f"test/{asset_id}",
                        "digest": digest,
                        "applicant_id": applicant_id,
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO file_asset_version
                            (id,file_asset_id,version_no,storage_key,sha256,byte_size)
                        VALUES
                            (CAST(:version_id AS uuid),CAST(:asset_id AS uuid),1,
                             :storage_key,:digest,7)
                        """
                    ),
                    {
                        "version_id": version_id,
                        "asset_id": asset_id,
                        "storage_key": f"test/{asset_id}/v1",
                        "digest": digest,
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application_revision
                            (application_id,revision_no,payload,submitted_by_account_id,content_sha256)
                        VALUES
                            (CAST(:application_id AS uuid),1,CAST(:payload AS jsonb),
                             CAST(:applicant_id AS uuid),:revision_digest)
                        """
                    ),
                    {
                        "application_id": application_id,
                        "applicant_id": applicant_id,
                        "payload": (
                            '{"steps":{"enterprise":{"legal_name":"Test Company"}},'
                            '"attachments":[{"id":"' + attachment_id +
                            '","file_asset_id":"' + wrong_asset_id +
                            '","file_asset_version_id":"' + version_id +
                            '","sha256":"' + digest + '"}]}'
                        ),
                        "revision_digest": "a" * 64,
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application_attachment
                            (id,application_id,revision_id,step_code,storage_key,file_name,
                             mime_type,file_size_bytes,uploaded_by_account_id,file_asset_id,
                             file_asset_version_id,attachment_category,attachment_status,
                             declared_mime_type,detected_mime_type,sha256,scan_status)
                        VALUES
                            (CAST(:attachment_id AS uuid),CAST(:application_id AS uuid),
                             (SELECT id FROM supplier_application_revision
                              WHERE application_id=CAST(:application_id AS uuid) AND revision_no=1),
                             'site_media',:storage_key,'evidence.pdf','application/pdf',7,
                             CAST(:applicant_id AS uuid),CAST(:asset_id AS uuid),
                             CAST(:version_id AS uuid),'evidence','pending_validation',
                             'application/pdf','application/pdf',:digest,'pending')
                        """
                    ),
                    {
                        "attachment_id": attachment_id,
                        "application_id": application_id,
                        "storage_key": f"test/{asset_id}/v1",
                        "applicant_id": applicant_id,
                        "asset_id": asset_id,
                        "version_id": version_id,
                        "digest": digest,
                    },
                )

            headers = {"Authorization": "Bearer reviewer-token"}
            denied = client.get("/api/v1/platform/supplier-applications", headers=headers)
            assert denied.status_code == 403
            denied_attachments = client.get(
                f"/api/v1/platform/supplier-applications/{application_id}/attachments",
                headers=headers,
            )
            assert denied_attachments.status_code == 403

            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        INSERT INTO user_platform_role(user_account_id,role_id,assigned_by_account_id)
                        SELECT CAST(:operator_id AS uuid),r.id,CAST(:operator_id AS uuid)
                        FROM platform_role r WHERE r.role_code='supplier_reviewer'
                        """
                    ),
                    {"operator_id": operator_id},
                )

            queue = client.get("/api/v1/platform/supplier-applications", headers=headers)
            assert queue.status_code == 200, queue.text
            assert [item["id"] for item in queue.json()["items"]] == [application_id]
            attachment_list = client.get(
                f"/api/v1/platform/supplier-applications/{application_id}/attachments",
                headers=headers,
            )
            assert attachment_list.status_code == 200, attachment_list.text
            # Matching attachment/version/hash is still hidden when the immutable
            # revision snapshot names a different file_asset_id.
            assert attachment_list.json()["items"] == []

            with engine.begin() as connection:
                connection.execute(
                    text("SELECT set_config('nomi.allow_revision_mutation', 'on', true)")
                )
                connection.execute(
                    text(
                        """
                        UPDATE supplier_application_revision
                        SET payload = jsonb_set(
                            payload, '{attachments,0,file_asset_id}', to_jsonb(CAST(:asset_id AS text))
                        )
                        WHERE application_id=CAST(:application_id AS uuid) AND revision_no=1
                        """
                    ),
                    {"asset_id": asset_id, "application_id": application_id},
                )
            matching_attachment_list = client.get(
                f"/api/v1/platform/supplier-applications/{application_id}/attachments",
                headers=headers,
            )
            assert matching_attachment_list.status_code == 200, matching_attachment_list.text
            assert [item["id"] for item in matching_attachment_list.json()["items"]] == [attachment_id]

            wrong_version_id = str(uuid4())
            with engine.begin() as connection:
                connection.execute(
                    text("SELECT set_config('nomi.allow_revision_mutation', 'on', true)")
                )
                connection.execute(
                    text(
                        """
                        UPDATE supplier_application_revision
                        SET payload = jsonb_set(
                            payload, '{attachments,0,file_asset_version_id}',
                            to_jsonb(CAST(:version_id AS text))
                        )
                        WHERE application_id=CAST(:application_id AS uuid) AND revision_no=1
                        """
                    ),
                    {"version_id": wrong_version_id, "application_id": application_id},
                )
            version_mismatch_list = client.get(
                f"/api/v1/platform/supplier-applications/{application_id}/attachments",
                headers=headers,
            )
            assert version_mismatch_list.status_code == 200
            assert version_mismatch_list.json()["items"] == []

            with engine.begin() as connection:
                connection.execute(
                    text("SELECT set_config('nomi.allow_revision_mutation', 'on', true)")
                )
                connection.execute(
                    text(
                        """
                        UPDATE supplier_application_revision
                        SET payload = jsonb_set(
                            jsonb_set(
                                payload, '{attachments,0,file_asset_version_id}',
                                to_jsonb(CAST(:version_id AS text))
                            ),
                            '{attachments,0,sha256}',
                            to_jsonb(CAST(:wrong_digest AS text))
                        )
                        WHERE application_id=CAST(:application_id AS uuid) AND revision_no=1
                        """
                    ),
                    {
                        "version_id": version_id,
                        "wrong_digest": "d" * 64,
                        "application_id": application_id,
                    },
                )
            checksum_mismatch_list = client.get(
                f"/api/v1/platform/supplier-applications/{application_id}/attachments",
                headers=headers,
            )
            assert checksum_mismatch_list.status_code == 200
            assert checksum_mismatch_list.json()["items"] == []

            with engine.begin() as connection:
                connection.execute(
                    text("SELECT set_config('nomi.allow_revision_mutation', 'on', true)")
                )
                connection.execute(
                    text(
                        """
                        UPDATE supplier_application_revision
                        SET payload = jsonb_set(
                            payload, '{attachments,0,sha256}', to_jsonb(CAST(:digest AS text))
                        )
                        WHERE application_id=CAST(:application_id AS uuid) AND revision_no=1
                        """
                    ),
                    {"digest": "c" * 64, "application_id": application_id},
                )

            # Pending attachments must remain inaccessible even when their revision
            # snapshot identity matches exactly.
            pending_download = client.get(
                f"/api/v1/platform/supplier-applications/{application_id}/attachments/{attachment_id}/download",
                headers=headers,
            )
            assert pending_download.status_code == 404

            with engine.begin() as connection:
                connection.execute(
                    text("SELECT set_config('nomi.allow_revision_mutation', 'on', true)")
                )
                connection.execute(
                    text(
                        """
                        UPDATE supplier_application_attachment
                        SET attachment_status='available', scan_status='clean'
                        WHERE id=CAST(:attachment_id AS uuid)
                        """
                    ),
                    {"attachment_id": attachment_id},
                )
                connection.execute(
                    text(
                        """
                        UPDATE supplier_application_revision
                        SET payload = jsonb_set(
                            payload, '{attachments,0,file_asset_version_id}',
                            to_jsonb(CAST(:wrong_version AS text))
                        )
                        WHERE application_id=CAST(:application_id AS uuid) AND revision_no=1
                        """
                    ),
                    {"wrong_version": str(uuid4()), "application_id": application_id},
                )
            version_mismatch_download = client.get(
                f"/api/v1/platform/supplier-applications/{application_id}/attachments/{attachment_id}/download",
                headers=headers,
            )
            assert version_mismatch_download.status_code == 404

            with engine.begin() as connection:
                connection.execute(
                    text("SELECT set_config('nomi.allow_revision_mutation', 'on', true)")
                )
                connection.execute(
                    text(
                        """
                        UPDATE supplier_application_revision
                        SET payload = jsonb_set(
                            jsonb_set(
                                payload, '{attachments,0,file_asset_version_id}',
                                to_jsonb(CAST(:version_id AS text))
                            ),
                            '{attachments,0,sha256}',
                            to_jsonb(CAST(:wrong_digest AS text))
                        )
                        WHERE application_id=CAST(:application_id AS uuid) AND revision_no=1
                        """
                    ),
                    {
                        "version_id": version_id,
                        "wrong_digest": "e" * 64,
                        "application_id": application_id,
                    },
                )
            checksum_mismatch_download = client.get(
                f"/api/v1/platform/supplier-applications/{application_id}/attachments/{attachment_id}/download",
                headers=headers,
            )
            assert checksum_mismatch_download.status_code == 404

            with engine.begin() as connection:
                connection.execute(
                    text("SELECT set_config('nomi.allow_revision_mutation', 'on', true)")
                )
                connection.execute(
                    text(
                        """
                        UPDATE supplier_application_revision
                        SET payload = jsonb_set(
                            jsonb_set(
                                payload, '{attachments,0,file_asset_version_id}',
                                to_jsonb(CAST(:version_id AS text))
                            ),
                            '{attachments,0,sha256}',
                            to_jsonb(CAST(:digest AS text))
                        )
                        WHERE application_id=CAST(:application_id AS uuid) AND revision_no=1
                        """
                    ),
                    {
                        "version_id": version_id,
                        "digest": "c" * 64,
                        "application_id": application_id,
                    },
                )

            started = client.post(
                f"/api/v1/platform/supplier-applications/{application_id}/start-review",
                headers=headers,
                json={"comment": "Initial review"},
            )
            assert started.status_code == 200, started.text
            assert started.json()["status"] == "under_review"
            assert started.json()["revision_no"] == 1

            no_reason = client.post(
                f"/api/v1/platform/supplier-applications/{application_id}/request-supplement",
                headers=headers,
                json={},
            )
            assert no_reason.status_code == 422

            supplement = client.post(
                f"/api/v1/platform/supplier-applications/{application_id}/request-supplement",
                headers=headers,
                json={"comment": "Please provide a clearer factory location"},
            )
            assert supplement.status_code == 200, supplement.text
            assert supplement.json()["status"] == "supplement_required"

            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application_revision
                            (application_id,revision_no,payload,submitted_by_account_id,content_sha256)
                        VALUES
                            (CAST(:application_id AS uuid),2,CAST(:payload AS jsonb),
                             CAST(:applicant_id AS uuid),:digest)
                        """
                    ),
                    {
                        "application_id": application_id,
                        "applicant_id": applicant_id,
                        "payload": '{"steps":{"enterprise":{"legal_name":"Test Company Updated"}}}',
                        "digest": "b" * 64,
                    },
                )
                connection.execute(
                    text(
                        """
                        UPDATE supplier_application
                        SET status='submitted',current_revision_no=2,submitted_at=now()
                        WHERE id=CAST(:application_id AS uuid)
                        """
                    ),
                    {"application_id": application_id},
                )

            # The attachment belongs to revision 1 only. Revision 2 must not
            # inherit it, even if the underlying attachment later becomes clean.
            current_revision_attachments = client.get(
                f"/api/v1/platform/supplier-applications/{application_id}/attachments",
                headers=headers,
            )
            assert current_revision_attachments.status_code == 200
            assert current_revision_attachments.json()["items"] == []

            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE supplier_application_attachment
                        SET attachment_status='available', scan_status='clean'
                        WHERE id=CAST(:attachment_id AS uuid)
                        """
                    ),
                    {"attachment_id": attachment_id},
                )

            prior_revision_download = client.get(
                f"/api/v1/platform/supplier-applications/{application_id}/attachments/{attachment_id}/download",
                headers=headers,
            )
            assert prior_revision_download.status_code == 404

            restarted = client.post(
                f"/api/v1/platform/supplier-applications/{application_id}/start-review",
                headers=headers,
                json={},
            )
            assert restarted.status_code == 200, restarted.text
            assert restarted.json()["revision_no"] == 2

            cannot_decide = client.post(
                f"/api/v1/platform/supplier-applications/{application_id}/approve",
                headers=headers,
                json={},
            )
            assert cannot_decide.status_code == 403

            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        INSERT INTO user_platform_role(user_account_id,role_id,assigned_by_account_id)
                        SELECT CAST(:operator_id AS uuid),r.id,CAST(:operator_id AS uuid)
                        FROM platform_role r WHERE r.role_code='supplier_decider'
                        """
                    ),
                    {"operator_id": operator_id},
                )

            approved = client.post(
                f"/api/v1/platform/supplier-applications/{application_id}/approve",
                headers=headers,
                json={"comment": "Evidence review completed"},
            )
            assert approved.status_code == 200, approved.text
            assert approved.json()["status"] == "approved"
            assert approved.json()["revision_no"] == 2

            detail = client.get(
                f"/api/v1/platform/supplier-applications/{application_id}",
                headers=headers,
            )
            assert detail.status_code == 200
            assert detail.json()["revision_no"] == 2
            assert len(detail.json()["review_events"]) == 4

            with engine.begin() as connection:
                audit_count = connection.execute(
                    text(
                        """
                        SELECT count(*) FROM platform_audit_event
                        WHERE resource_type='supplier_application'
                          AND resource_id=CAST(:application_id AS uuid)
                        """
                    ),
                    {"application_id": application_id},
                ).scalar_one()
                assert audit_count == 9
                attachment_view_count = connection.execute(
                    text(
                        """
                        SELECT count(*) FROM platform_audit_event
                        WHERE action='supplier_attachment.platform_listed'
                          AND resource_type='supplier_application'
                          AND resource_id=CAST(:application_id AS uuid)
                        """
                    ),
                    {"application_id": application_id},
                ).scalar_one()
                assert attachment_view_count == 5
    finally:
        with engine.begin() as connection:
            if application_id:
                connection.execute(
                    text("DELETE FROM supplier_application_attachment WHERE application_id=CAST(:id AS uuid)"),
                    {"id": application_id},
                )
                if version_id:
                    connection.execute(
                        text("DELETE FROM file_asset_version WHERE id=CAST(:id AS uuid)"),
                        {"id": version_id},
                    )
                if asset_id:
                    connection.execute(
                        text("DELETE FROM file_asset WHERE id=CAST(:id AS uuid)"),
                        {"id": asset_id},
                    )
                connection.execute(
                    text(
                        """
                        DELETE FROM platform_audit_event
                        WHERE resource_type='supplier_application'
                          AND resource_id=CAST(:application_id AS uuid)
                        """
                    ),
                    {"application_id": application_id},
                )
                connection.execute(
                    text("DELETE FROM supplier_application_review_event WHERE application_id=CAST(:id AS uuid)"),
                    {"id": application_id},
                )
                connection.execute(
                    text("DELETE FROM user_platform_role WHERE user_account_id=CAST(:id AS uuid)"),
                    {"id": operator_id},
                )
                connection.execute(
                    text("SELECT set_config('nomi.allow_revision_removal', 'on', true)")
                )
                connection.execute(
                    text("DELETE FROM supplier_application_revision WHERE application_id=CAST(:id AS uuid)"),
                    {"id": application_id},
                )
                connection.execute(
                    text("DELETE FROM supplier_application WHERE id=CAST(:id AS uuid)"),
                    {"id": application_id},
                )
            if applicant_id:
                connection.execute(
                    text("DELETE FROM user_account WHERE id=CAST(:id AS uuid)"),
                    {"id": applicant_id},
                )
            if operator_id:
                connection.execute(
                    text("DELETE FROM user_account WHERE id=CAST(:id AS uuid)"),
                    {"id": operator_id},
                )
        engine.dispose()

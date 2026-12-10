from __future__ import annotations

import json
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_reviewer_attachments_are_limited_to_exact_current_revision_snapshot(monkeypatch) -> None:
    settings = get_settings()
    reviewer_subject = f"reviewer-snapshot-{uuid4()}"
    applicant_subject = f"applicant-snapshot-{uuid4()}"
    engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
    application_id = None
    reviewer_id = None
    applicant_id = None
    asset_ids: list[str] = []
    attachment_ids: list[str] = []

    def fake_verify(_token, _settings):
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=reviewer_subject,
            email=f"{reviewer_subject}@example.test",
            email_verified=True,
            display_name="Snapshot reviewer",
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)

    try:
        with TestClient(create_app()) as client:
            identity = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer reviewer-token"},
            )
            assert identity.status_code == 200, identity.text
            reviewer_id = identity.json()["id"]

            with engine.begin() as connection:
                applicant_id = connection.execute(
                    text(
                        """
                        INSERT INTO user_account(identity_provider,subject_id,email,display_name)
                        VALUES (:provider,:subject,:email,'Snapshot applicant')
                        RETURNING id::text
                        """
                    ),
                    {
                        "provider": settings.oidc_provider_id,
                        "subject": applicant_subject,
                        "email": f"{applicant_subject}@example.test",
                    },
                ).scalar_one()

                application_id = connection.execute(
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

                records = []
                for index in range(3):
                    digest = f"{index + 1:x}" * 64
                    asset_id = connection.execute(
                        text(
                            """
                            INSERT INTO file_asset
                                (storage_key,original_name,mime_type,byte_size,sha256,
                                 uploaded_by_account_id,ownership_scope,visibility)
                            VALUES
                                (:key,:name,'application/pdf',32,:sha,
                                 CAST(:account_id AS uuid),'applicant_owned','private')
                            RETURNING id::text
                            """
                        ),
                        {
                            "key": f"snapshot-test/{uuid4().hex}",
                            "name": f"evidence-{index + 1}.pdf",
                            "sha": digest,
                            "account_id": applicant_id,
                        },
                    ).scalar_one()
                    asset_ids.append(asset_id)

                    version_id = connection.execute(
                        text(
                            """
                            INSERT INTO file_asset_version
                                (file_asset_id,version_no,storage_key,sha256,byte_size)
                            VALUES
                                (CAST(:asset_id AS uuid),1,:key,:sha,32)
                            RETURNING id::text
                            """
                        ),
                        {
                            "asset_id": asset_id,
                            "key": f"snapshot-test-version/{uuid4().hex}",
                            "sha": digest,
                        },
                    ).scalar_one()

                    attachment_id = connection.execute(
                        text(
                            """
                            INSERT INTO supplier_application_attachment
                                (application_id,step_code,storage_key,file_name,mime_type,
                                 file_size_bytes,uploaded_by_account_id,file_asset_id,
                                 file_asset_version_id,attachment_category,attachment_status,
                                 declared_mime_type,detected_mime_type,sha256,scan_status)
                            VALUES
                                (CAST(:application_id AS uuid),'site_media',:key,:name,
                                 'application/pdf',32,CAST(:account_id AS uuid),
                                 CAST(:asset_id AS uuid),CAST(:version_id AS uuid),
                                 'evidence','available','application/pdf','application/pdf',
                                 :sha,'clean')
                            RETURNING id::text
                            """
                        ),
                        {
                            "application_id": application_id,
                            "key": f"snapshot-test-object/{uuid4().hex}",
                            "name": f"evidence-{index + 1}.pdf",
                            "account_id": applicant_id,
                            "asset_id": asset_id,
                            "version_id": version_id,
                            "sha": digest,
                        },
                    ).scalar_one()
                    attachment_ids.append(attachment_id)
                    records.append(
                        {
                            "id": attachment_id,
                            "file_asset_id": asset_id,
                            "file_asset_version_id": version_id,
                            "sha256": digest,
                        }
                    )

                # The first attachment is exact. The second has a deliberately
                # mismatched snapshot checksum. The third is draft-only and absent.
                snapshot = [
                    records[0],
                    {**records[1], "sha256": "f" * 64},
                ]
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application_revision
                            (application_id,revision_no,payload,submitted_by_account_id,content_sha256)
                        VALUES
                            (CAST(:application_id AS uuid),1,CAST(:payload AS jsonb),
                             CAST(:applicant_id AS uuid),:digest)
                        """
                    ),
                    {
                        "application_id": application_id,
                        "applicant_id": applicant_id,
                        "payload": json.dumps({"attachments": snapshot}),
                        "digest": "a" * 64,
                    },
                )

                connection.execute(
                    text(
                        """
                        INSERT INTO user_platform_role(user_account_id,role_id,assigned_by_account_id)
                        SELECT CAST(:reviewer_id AS uuid),r.id,CAST(:reviewer_id AS uuid)
                        FROM platform_role r WHERE r.role_code='supplier_reviewer'
                        """
                    ),
                    {"reviewer_id": reviewer_id},
                )

            headers = {"Authorization": "Bearer reviewer-token"}
            response = client.get(
                f"/api/v1/platform/supplier-applications/{application_id}/attachments",
                headers=headers,
            )
            assert response.status_code == 200, response.text
            assert [item["id"] for item in response.json()["items"]] == [attachment_ids[0]]

            for excluded_id in attachment_ids[1:]:
                denied = client.get(
                    f"/api/v1/platform/supplier-applications/{application_id}/attachments/{excluded_id}/download",
                    headers=headers,
                )
                assert denied.status_code == 404, denied.text
    finally:
        with engine.begin() as connection:
            if application_id:
                connection.execute(
                    text("DELETE FROM platform_audit_event WHERE resource_id=CAST(:id AS uuid)"),
                    {"id": application_id},
                )
                connection.execute(
                    text(
                        "DELETE FROM supplier_application_attachment "
                        "WHERE application_id=CAST(:id AS uuid)"
                    ),
                    {"id": application_id},
                )
                connection.execute(
                    text("SELECT set_config('nomi.allow_revision_removal', 'on', true)")
                )
                connection.execute(
                    text(
                        "DELETE FROM supplier_application_revision "
                        "WHERE application_id=CAST(:id AS uuid)"
                    ),
                    {"id": application_id},
                )
                connection.execute(
                    text("DELETE FROM supplier_application WHERE id=CAST(:id AS uuid)"),
                    {"id": application_id},
                )
            for asset_id in asset_ids:
                connection.execute(
                    text("DELETE FROM file_asset_version WHERE file_asset_id=CAST(:id AS uuid)"),
                    {"id": asset_id},
                )
                connection.execute(
                    text("DELETE FROM file_asset WHERE id=CAST(:id AS uuid)"),
                    {"id": asset_id},
                )
            if reviewer_id:
                connection.execute(
                    text("DELETE FROM user_platform_role WHERE user_account_id=CAST(:id AS uuid)"),
                    {"id": reviewer_id},
                )
                connection.execute(
                    text("DELETE FROM user_account WHERE id=CAST(:id AS uuid)"),
                    {"id": reviewer_id},
                )
            if applicant_id:
                connection.execute(
                    text("DELETE FROM user_account WHERE id=CAST(:id AS uuid)"),
                    {"id": applicant_id},
                )
        engine.dispose()

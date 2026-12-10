from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_upload_retry_returns_original_attachment_without_duplicate(monkeypatch, tmp_path) -> None:
    subject = f"upload-retry-{uuid4()}"
    provider_id = get_settings().oidc_provider_id
    settings = get_settings().model_copy(update={"private_storage_root": str(tmp_path)})

    def fake_verify(token, _settings):
        assert token == "upload-retry-token"
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name="Upload Retry Test",
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    monkeypatch.setattr("app.api.supplier_attachments.get_settings", lambda: settings)
    application_id = None
    try:
        with TestClient(create_app()) as client:
            created = client.post(
                "/api/v1/supplier-applications",
                headers={"Authorization": "Bearer upload-retry-token"},
                json={"application_kind": "new_supplier"},
            )
            assert created.status_code == 201, created.text
            application_id = created.json()["id"]

            payload = b"%PDF-1.7\nNomi supplier evidence\n"
            intent = client.post(
                f"/api/v1/supplier-applications/{application_id}/upload-intents",
                headers={"Authorization": "Bearer upload-retry-token"},
                json={
                    "step_code": "site_media",
                    "filename": "factory-evidence.pdf",
                    "mime_type": "application/pdf",
                    "size_bytes": len(payload),
                },
            )
            assert intent.status_code == 201, intent.text
            upload_url = f"/api/v1/supplier-applications/{application_id}/attachments"
            headers = {
                "Authorization": "Bearer upload-retry-token",
                "X-Upload-Token": intent.json()["upload_token"],
            }

            first = client.post(
                upload_url,
                headers=headers,
                files={"file": ("factory-evidence.pdf", payload, "application/pdf")},
            )
            assert first.status_code == 201, first.text

            retry = client.post(
                upload_url,
                headers=headers,
                files={"file": ("factory-evidence.pdf", payload, "application/pdf")},
            )
            assert retry.status_code == 201, retry.text
            assert retry.json() == first.json()

            changed_payload = payload[:-1] + b"X"
            mismatch = client.post(
                upload_url,
                headers=headers,
                files={"file": ("factory-evidence.pdf", changed_payload, "application/pdf")},
            )
            assert mismatch.status_code == 409

            engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
            try:
                with engine.connect() as connection:
                    count = connection.execute(
                        text(
                            """
                            SELECT count(*)
                            FROM supplier_application_attachment
                            WHERE application_id = CAST(:application_id AS uuid)
                            """
                        ),
                        {"application_id": application_id},
                    ).scalar_one()
                assert count == 1
            finally:
                engine.dispose()
    finally:
        if application_id is not None:
            engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
            try:
                with engine.begin() as connection:
                    account_id = connection.execute(
                        text(
                            """
                            SELECT applicant_account_id
                            FROM supplier_application
                            WHERE id = CAST(:application_id AS uuid)
                            """
                        ),
                        {"application_id": application_id},
                    ).scalar_one_or_none()
                    connection.execute(
                        text(
                            "DELETE FROM supplier_attachment_upload_intent "
                            "WHERE application_id = CAST(:application_id AS uuid)"
                        ),
                        {"application_id": application_id},
                    )
                    connection.execute(
                        text(
                            "DELETE FROM supplier_application_attachment "
                            "WHERE application_id = CAST(:application_id AS uuid)"
                        ),
                        {"application_id": application_id},
                    )
                    if account_id is not None:
                        connection.execute(
                            text("DELETE FROM platform_audit_event WHERE actor_account_id = :account_id"),
                            {"account_id": account_id},
                        )
                        asset_ids = connection.execute(
                            text(
                                """
                                SELECT id FROM file_asset
                                WHERE uploaded_by_account_id = :account_id
                                  AND storage_key LIKE 'supplier-applications/%'
                                """
                            ),
                            {"account_id": account_id},
                        ).scalars().all()
                        for asset_id in asset_ids:
                            connection.execute(
                                text("DELETE FROM file_asset_version WHERE file_asset_id = :asset_id"),
                                {"asset_id": asset_id},
                            )
                            connection.execute(
                                text("DELETE FROM file_asset WHERE id = :asset_id"),
                                {"asset_id": asset_id},
                            )
                    connection.execute(
                        text(
                            "DELETE FROM supplier_application_step "
                            "WHERE application_id = CAST(:application_id AS uuid)"
                        ),
                        {"application_id": application_id},
                    )
                    connection.execute(
                        text(
                            "DELETE FROM supplier_application "
                            "WHERE id = CAST(:application_id AS uuid)"
                        ),
                        {"application_id": application_id},
                    )
                    connection.execute(
                        text(
                            "DELETE FROM user_account "
                            "WHERE identity_provider = :provider AND subject_id = :subject"
                        ),
                        {"provider": provider_id, "subject": subject},
                    )
            finally:
                engine.dispose()

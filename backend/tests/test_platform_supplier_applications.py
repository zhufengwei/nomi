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
                        "payload": '{"steps":{"enterprise":{"legal_name":"Test Company"}}}',
                        "digest": "a" * 64,
                    },
                )

            headers = {"Authorization": "Bearer reviewer-token"}
            denied = client.get("/api/v1/platform/supplier-applications", headers=headers)
            assert denied.status_code == 403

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
                assert audit_count == 4
    finally:
        with engine.begin() as connection:
            if application_id:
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

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_supplier_application_draft_steps_and_ownership(monkeypatch) -> None:
    subject_a = f"application-a-{uuid4()}"
    subject_b = f"application-b-{uuid4()}"
    provider_id = get_settings().oidc_provider_id

    def fake_verify(token, settings):
        subject = subject_a if token == "token-a" else subject_b
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name=subject,
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    application_id = None

    try:
        with TestClient(create_app()) as client:
            created = client.post(
                "/api/v1/supplier-applications",
                headers={"Authorization": "Bearer token-a"},
                json={"application_kind": "new_supplier"},
            )
            assert created.status_code == 201, created.text
            application_id = created.json()["id"]
            assert created.json()["status"] == "draft"
            assert created.json()["current_revision_no"] == 0

            detail = client.get(
                f"/api/v1/supplier-applications/{application_id}",
                headers={"Authorization": "Bearer token-a"},
            )
            assert detail.status_code == 200
            assert len(detail.json()["steps"]) == 7
            assert all(step["step_status"] == "empty" for step in detail.json()["steps"])

            saved = client.put(
                f"/api/v1/supplier-applications/{application_id}/steps/enterprise",
                headers={"Authorization": "Bearer token-a"},
                json={
                    "step_status": "complete",
                    "payload": {
                        "legal_name": "Nomi Test Manufacturing Ltd.",
                        "country_code": "CN",
                    },
                },
            )
            assert saved.status_code == 200, saved.text
            assert saved.json()["step_status"] == "complete"
            assert saved.json()["draft_payload"]["legal_name"] == "Nomi Test Manufacturing Ltd."

            listed = client.get(
                "/api/v1/supplier-applications",
                headers={"Authorization": "Bearer token-a"},
            )
            assert listed.status_code == 200
            assert [item["id"] for item in listed.json()["items"]] == [application_id]

            incomplete = client.post(
                f"/api/v1/supplier-applications/{application_id}/submit",
                headers={"Authorization": "Bearer token-a"},
            )
            assert incomplete.status_code == 409
            assert "factory" in incomplete.json()["detail"]["missing_steps"]

            step_payloads = {
                "factory": {"profile_name": "Huzhou Production Site"},
                "products": {"products": [{"product_name": "Precision shaft"}]},
                "equipment_capacity": {"equipment": [{"equipment_name": "CNC lathe"}]},
                "quality_qualification": {"quality_description": "Incoming and final inspection"},
                "site_media": {"site_description": "Main workshop and production floor"},
            }
            for step_code, payload in step_payloads.items():
                response = client.put(
                    f"/api/v1/supplier-applications/{application_id}/steps/{step_code}",
                    headers={"Authorization": "Bearer token-a"},
                    json={"step_status": "complete", "payload": payload},
                )
                assert response.status_code == 200, response.text

            submitted = client.post(
                f"/api/v1/supplier-applications/{application_id}/submit",
                headers={"Authorization": "Bearer token-a"},
            )
            assert submitted.status_code == 200, submitted.text
            assert submitted.json()["status"] == "submitted"
            assert submitted.json()["revision"]["revision_no"] == 1
            assert len(submitted.json()["revision"]["content_sha256"]) == 64

            revisions = client.get(
                f"/api/v1/supplier-applications/{application_id}/revisions",
                headers={"Authorization": "Bearer token-a"},
            )
            assert revisions.status_code == 200
            assert len(revisions.json()["items"]) == 1
            assert revisions.json()["items"][0]["payload"]["steps"]["enterprise"]["legal_name"] == "Nomi Test Manufacturing Ltd."

            duplicate_submit = client.post(
                f"/api/v1/supplier-applications/{application_id}/submit",
                headers={"Authorization": "Bearer token-a"},
            )
            assert duplicate_submit.status_code == 409

            immutable = client.put(
                f"/api/v1/supplier-applications/{application_id}/steps/enterprise",
                headers={"Authorization": "Bearer token-a"},
                json={"payload": {"legal_name": "changed"}},
            )
            assert immutable.status_code == 409

            denied = client.get(
                f"/api/v1/supplier-applications/{application_id}",
                headers={"Authorization": "Bearer token-b"},
            )
            assert denied.status_code == 404

            denied_update = client.put(
                f"/api/v1/supplier-applications/{application_id}/steps/factory",
                headers={"Authorization": "Bearer token-b"},
                json={"payload": {"factory_name": "Unauthorized"}},
            )
            assert denied_update.status_code == 404
    finally:
        engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
        with engine.begin() as connection:
            if application_id:
                connection.execute(
                    text("DELETE FROM supplier_application_step WHERE application_id = CAST(:id AS uuid)"),
                    {"id": application_id},
                )
                connection.execute(
                    text("DELETE FROM supplier_application_revision WHERE application_id = CAST(:id AS uuid)"),
                    {"id": application_id},
                )
                connection.execute(
                    text("DELETE FROM supplier_application WHERE id = CAST(:id AS uuid)"),
                    {"id": application_id},
                )
            connection.execute(
                text(
                    "DELETE FROM user_account "
                    "WHERE identity_provider = :provider AND subject_id IN (:subject_a, :subject_b)"
                ),
                {"provider": provider_id, "subject_a": subject_a, "subject_b": subject_b},
            )
        engine.dispose()

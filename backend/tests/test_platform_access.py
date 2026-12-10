from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_platform_access_manager_can_grant_and_revoke_non_manager_roles(monkeypatch) -> None:
    manager_subject = f"platform-manager-{uuid4()}"
    target_subject = f"platform-target-{uuid4()}"
    settings = get_settings()
    engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
    manager_id = None
    target_id = None
    assignment_id = None

    def fake_verify(token, _settings):
        subject = manager_subject if token == "manager-token" else target_subject
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name=subject,
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)

    try:
        with TestClient(create_app()) as client:
            manager_identity = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer manager-token"},
            )
            target_identity = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer target-token"},
            )
            assert manager_identity.status_code == 200
            assert target_identity.status_code == 200
            manager_id = manager_identity.json()["id"]
            target_id = target_identity.json()["id"]

            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        INSERT INTO user_platform_role(user_account_id,role_id,assigned_by_account_id)
                        SELECT CAST(:manager_id AS uuid),r.id,CAST(:manager_id AS uuid)
                        FROM platform_role r WHERE r.role_code='platform_access_manager'
                        """
                    ),
                    {"manager_id": manager_id},
                )

            manager_headers = {"Authorization": "Bearer manager-token", "X-Request-ID": "access-test"}
            target_headers = {"Authorization": "Bearer target-token"}

            denied_before_grant = client.get(
                "/api/v1/platform/supplier-applications",
                headers=target_headers,
            )
            assert denied_before_grant.status_code == 403

            granted = client.post(
                "/api/v1/platform/access/assignments",
                headers=manager_headers,
                json={"user_account_id": target_id, "role_code": "supplier_reviewer"},
            )
            assert granted.status_code == 201, granted.text
            assignment_id = granted.json()["id"]
            assert granted.json()["role_code"] == "supplier_reviewer"

            visible = client.get(
                "/api/v1/platform/supplier-applications",
                headers=target_headers,
            )
            assert visible.status_code == 200

            duplicate = client.post(
                "/api/v1/platform/access/assignments",
                headers=manager_headers,
                json={"user_account_id": target_id, "role_code": "supplier_reviewer"},
            )
            assert duplicate.status_code == 409

            prohibited = client.post(
                "/api/v1/platform/access/assignments",
                headers=manager_headers,
                json={"user_account_id": target_id, "role_code": "platform_access_manager"},
            )
            assert prohibited.status_code == 422

            revoked = client.post(
                f"/api/v1/platform/access/assignments/{assignment_id}/revoke",
                headers=manager_headers,
                json={"reason": "Temporary review assignment ended"},
            )
            assert revoked.status_code == 200, revoked.text
            assert revoked.json()["status"] == "revoked"

            denied_after_revoke = client.get(
                "/api/v1/platform/supplier-applications",
                headers=target_headers,
            )
            assert denied_after_revoke.status_code == 403

            with engine.begin() as connection:
                audit_count = connection.execute(
                    text(
                        """
                        SELECT count(*) FROM platform_audit_event
                        WHERE resource_type='user_platform_role'
                          AND resource_id=CAST(:assignment_id AS uuid)
                        """
                    ),
                    {"assignment_id": assignment_id},
                ).scalar_one()
                assert audit_count == 2
    finally:
        with engine.begin() as connection:
            if assignment_id:
                connection.execute(
                    text(
                        """
                        DELETE FROM platform_audit_event
                        WHERE resource_type='user_platform_role'
                          AND resource_id=CAST(:id AS uuid)
                        """
                    ),
                    {"id": assignment_id},
                )
                connection.execute(
                    text("DELETE FROM user_platform_role WHERE id=CAST(:id AS uuid)"),
                    {"id": assignment_id},
                )
            if manager_id:
                connection.execute(
                    text("DELETE FROM user_platform_role WHERE user_account_id=CAST(:id AS uuid)"),
                    {"id": manager_id},
                )
                connection.execute(
                    text("DELETE FROM user_account WHERE id=CAST(:id AS uuid)"),
                    {"id": manager_id},
                )
            if target_id:
                connection.execute(
                    text("DELETE FROM user_account WHERE id=CAST(:id AS uuid)"),
                    {"id": target_id},
                )
        engine.dispose()

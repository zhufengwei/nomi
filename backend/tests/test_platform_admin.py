from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def _identity_for(subject: str) -> VerifiedIdentity:
    return VerifiedIdentity(
        issuer="https://identity.example.test/",
        subject=subject,
        email=f"{subject}@example.test",
        email_verified=True,
        display_name=subject,
    )


def _make_verify(accounts: dict[str, str]):
    def fake_verify(token: str, _settings) -> VerifiedIdentity:
        return _identity_for(accounts[token])

    return fake_verify


def _grant_platform_admin(engine, account_id: str, actor_id: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO user_platform_role(user_account_id, role_id, assigned_by_account_id)
                SELECT CAST(:account_id AS uuid), r.id, CAST(:actor_id AS uuid)
                FROM platform_role r
                WHERE r.role_code = 'platform_admin'
                """
            ),
            {"account_id": account_id, "actor_id": actor_id},
        )


def _create_enterprise(engine, name: str) -> str:
    with engine.begin() as connection:
        enterprise_id = connection.execute(
            text(
                """
                INSERT INTO enterprise(legal_name, country_code)
                VALUES (:name, 'CN')
                RETURNING id::text
                """
            ),
            {"name": name},
        ).scalar_one()
    return enterprise_id


def _add_membership(engine, account_id: str, enterprise_id: str, role: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO enterprise_membership
                    (user_account_id, enterprise_id, membership_role, membership_status, joined_at)
                VALUES
                    (CAST(:account_id AS uuid), CAST(:enterprise_id AS uuid),
                     :role, 'active', now())
                """
            ),
            {"account_id": account_id, "enterprise_id": enterprise_id, "role": role},
        )


def _create_pending_application(engine, applicant_id: str, enterprise_id: str) -> tuple[str, str]:
    with engine.begin() as connection:
        application_id = connection.execute(
            text(
                """
                INSERT INTO supplier_application
                    (applicant_account_id, application_kind, enterprise_id, status,
                     current_revision_no, submitted_at)
                VALUES
                    (CAST(:applicant_id AS uuid), 'new_supplier',
                     CAST(:enterprise_id AS uuid), 'under_review', 1, now())
                RETURNING id::text
                """
            ),
            {"applicant_id": applicant_id, "enterprise_id": enterprise_id},
        ).scalar_one()
        revision_id = connection.execute(
            text(
                """
                INSERT INTO supplier_application_revision
                    (application_id, revision_no, payload, submitted_by_account_id)
                VALUES
                    (CAST(:application_id AS uuid), 1, '{}'::jsonb,
                     CAST(:applicant_id AS uuid))
                RETURNING id::text
                """
            ),
            {"application_id": application_id, "applicant_id": applicant_id},
        ).scalar_one()
    return application_id, revision_id


def _cleanup(engine, *, account_ids: list[str], enterprise_id: str | None,
             application_id: str | None) -> None:
    with engine.begin() as connection:
        if application_id:
            connection.execute(
                text(
                    "DELETE FROM supplier_application_review_event "
                    "WHERE application_id = CAST(:id AS uuid)"
                ),
                {"id": application_id},
            )
            connection.execute(
                text(
                    "DELETE FROM supplier_application_revision "
                    "WHERE application_id = CAST(:id AS uuid)"
                ),
                {"id": application_id},
            )
            connection.execute(
                text("DELETE FROM supplier_application WHERE id = CAST(:id AS uuid)"),
                {"id": application_id},
            )
        if enterprise_id:
            connection.execute(
                text(
                    "DELETE FROM enterprise_membership "
                    "WHERE enterprise_id = CAST(:id AS uuid)"
                ),
                {"id": enterprise_id},
            )
            connection.execute(
                text("DELETE FROM enterprise WHERE id = CAST(:id AS uuid)"),
                {"id": enterprise_id},
            )
        if account_ids:
            connection.execute(
                text(
                    "DELETE FROM platform_audit_event "
                    "WHERE actor_account_id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"ids": account_ids},
            )
            connection.execute(
                text(
                    "DELETE FROM user_platform_role "
                    "WHERE user_account_id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"ids": account_ids},
            )
            connection.execute(
                text("DELETE FROM user_account WHERE id = ANY(CAST(:ids AS uuid[]))"),
                {"ids": account_ids},
            )


def test_enterprise_owner_and_admin_are_denied_platform_console(monkeypatch) -> None:
    suffix = uuid4().hex
    accounts = {
        "owner-token": f"owner-{suffix}",
        "admin-token": f"admin-{suffix}",
        "outsider-token": f"outsider-{suffix}",
    }
    monkeypatch.setattr("app.core.auth.verify_identity_token", _make_verify(accounts))
    settings = get_settings()
    engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
    account_ids: list[str] = []
    enterprise_id = None

    try:
        with TestClient(create_app()) as client:
            owner = client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer owner-token"}
            ).json()
            admin = client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer admin-token"}
            ).json()
            outsider = client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer outsider-token"}
            ).json()
            account_ids = [owner["id"], admin["id"], outsider["id"]]

            enterprise_id = _create_enterprise(engine, f"Denied Enterprise {suffix}")
            _add_membership(engine, owner["id"], enterprise_id, "owner")
            _add_membership(engine, admin["id"], enterprise_id, "admin")

            for token in ("owner-token", "admin-token"):
                headers = {"Authorization": f"Bearer {token}"}
                identity = client.get("/api/v1/platform/admin/me", headers=headers)
                assert identity.status_code == 200
                body = identity.json()
                assert body["is_platform_operator"] is False
                assert body["permissions"] == []

                for path in (
                    "/api/v1/platform/admin/overview",
                    "/api/v1/platform/admin/enterprises",
                    "/api/v1/platform/admin/users",
                    "/api/v1/platform/admin/reviews",
                    "/api/v1/platform/admin/files",
                    "/api/v1/platform/admin/audit-events",
                    "/api/v1/platform/admin/system-config",
                ):
                    response = client.get(path, headers=headers)
                    assert response.status_code == 403, (path, response.text)

                denied_status = client.post(
                    f"/api/v1/platform/admin/enterprises/{enterprise_id}/status",
                    headers={**headers, "X-Request-ID": f"denied-{suffix}"},
                    json={"record_status": "archived", "reason": "Unauthorized attempt"},
                )
                assert denied_status.status_code == 403

            with engine.begin() as connection:
                status = connection.execute(
                    text(
                        "SELECT record_status FROM enterprise WHERE id = CAST(:id AS uuid)"
                    ),
                    {"id": enterprise_id},
                ).scalar_one()
                assert status == "active"
                denied_audit = connection.execute(
                    text(
                        """
                        SELECT count(*) FROM platform_audit_event
                        WHERE action = 'platform_admin.access.denied'
                          AND outcome = 'denied'
                          AND actor_account_id = CAST(:id AS uuid)
                        """
                    ),
                    {"id": owner["id"]},
                ).scalar_one()
                assert denied_audit >= 1
    finally:
        _cleanup(engine, account_ids=account_ids, enterprise_id=enterprise_id,
                 application_id=None)
        engine.dispose()


def test_platform_admin_can_review_and_audit(monkeypatch) -> None:
    suffix = uuid4().hex
    accounts = {
        "operator-token": f"operator-{suffix}",
        "applicant-token": f"applicant-{suffix}",
    }
    monkeypatch.setattr("app.core.auth.verify_identity_token", _make_verify(accounts))
    settings = get_settings()
    engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
    account_ids: list[str] = []
    enterprise_id = None
    application_id = None

    try:
        with TestClient(create_app()) as client:
            operator = client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer operator-token"}
            ).json()
            applicant = client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer applicant-token"}
            ).json()
            account_ids = [operator["id"], applicant["id"]]
            _grant_platform_admin(engine, operator["id"], operator["id"])

            operator_headers = {
                "Authorization": "Bearer operator-token",
                "X-Request-ID": f"admin-console-{suffix}",
            }

            identity = client.get("/api/v1/platform/admin/me", headers=operator_headers)
            assert identity.status_code == 200
            assert identity.json()["is_platform_operator"] is True
            assert "platform_admin" in identity.json()["roles"]

            overview = client.get("/api/v1/platform/admin/overview", headers=operator_headers)
            assert overview.status_code == 200, overview.text

            enterprise_id = _create_enterprise(engine, f"Console Enterprise {suffix}")
            _add_membership(engine, applicant["id"], enterprise_id, "owner")
            application_id, _revision_id = _create_pending_application(
                engine, applicant["id"], enterprise_id
            )

            overview_with_data = client.get(
                "/api/v1/platform/admin/overview", headers=operator_headers
            )
            assert overview_with_data.status_code == 200
            assert overview_with_data.json()["counts"]["enterprise_total"] >= 1

            enterprises = client.get(
                "/api/v1/platform/admin/enterprises",
                headers=operator_headers,
                params={"q": suffix},
            )
            assert enterprises.status_code == 200, enterprises.text
            assert enterprises.json()["total"] == 1
            assert enterprises.json()["items"][0]["id"] == enterprise_id

            detail = client.get(
                f"/api/v1/platform/admin/enterprises/{enterprise_id}",
                headers=operator_headers,
            )
            assert detail.status_code == 200, detail.text
            assert detail.json()["memberships"][0]["user_account_id"] == applicant["id"]

            users = client.get(
                "/api/v1/platform/admin/users",
                headers=operator_headers,
                params={"q": suffix},
            )
            assert users.status_code == 200, users.text
            assert {item["id"] for item in users.json()["items"]} == set(account_ids)

            reviews = client.get(
                "/api/v1/platform/admin/reviews",
                headers=operator_headers,
                params={"pending": True},
            )
            assert reviews.status_code == 200, reviews.text
            assert any(item["id"] == application_id for item in reviews.json()["items"])

            approved = client.post(
                f"/api/v1/platform/supplier-applications/{application_id}/approve",
                headers=operator_headers,
                json={"comment": "资料完整，批准入库"},
            )
            assert approved.status_code == 200, approved.text
            assert approved.json()["status"] == "approved"

            audit = client.get(
                "/api/v1/platform/admin/audit-events",
                headers=operator_headers,
                params={"action": "supplier_application.approve"},
            )
            assert audit.status_code == 200, audit.text
            assert any(
                item["resource_id"] == application_id for item in audit.json()["items"]
            )

            status_change = client.post(
                f"/api/v1/platform/admin/enterprises/{enterprise_id}/status",
                headers=operator_headers,
                json={"record_status": "archived", "reason": "E2E 归档验证"},
            )
            assert status_change.status_code == 200, status_change.text

            enterprise_audit = client.get(
                "/api/v1/platform/admin/audit-events",
                headers=operator_headers,
                params={"action": "enterprise.record_status.changed"},
            )
            assert enterprise_audit.status_code == 200
            assert any(
                item["resource_id"] == enterprise_id
                for item in enterprise_audit.json()["items"]
            )

            self_disable = client.post(
                f"/api/v1/platform/admin/users/{operator['id']}/status",
                headers=operator_headers,
                json={"account_status": "disabled", "reason": "Should be rejected"},
            )
            assert self_disable.status_code == 409

            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        INSERT INTO user_platform_role(user_account_id, role_id,
                                                       assigned_by_account_id)
                        SELECT CAST(:account_id AS uuid), r.id, CAST(:actor_id AS uuid)
                        FROM platform_role r WHERE r.role_code = 'supplier_reviewer'
                        """
                    ),
                    {"account_id": applicant["id"], "actor_id": operator["id"]},
                )
            platform_role_guard = client.post(
                f"/api/v1/platform/admin/users/{applicant['id']}/status",
                headers=operator_headers,
                json={"account_status": "disabled", "reason": "Should be rejected"},
            )
            assert platform_role_guard.status_code == 409
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "DELETE FROM user_platform_role WHERE user_account_id = "
                        "CAST(:account_id AS uuid)"
                    ),
                    {"account_id": applicant["id"]},
                )

            disable_applicant = client.post(
                f"/api/v1/platform/admin/users/{applicant['id']}/status",
                headers=operator_headers,
                json={"account_status": "disabled", "reason": "E2E 停用验证"},
            )
            assert disable_applicant.status_code == 200, disable_applicant.text

            restore_applicant = client.post(
                f"/api/v1/platform/admin/users/{applicant['id']}/status",
                headers=operator_headers,
                json={"account_status": "active", "reason": "E2E 恢复验证"},
            )
            assert restore_applicant.status_code == 200, restore_applicant.text

            config = client.get(
                "/api/v1/platform/admin/system-config", headers=operator_headers
            )
            assert config.status_code == 200, config.text
            payload = config.json()
            assert payload["read_only"] is True
            assert "database_url" not in payload
            assert "oidc_issuer" not in payload
            assert payload["malware_scanner"]["webhook_secret_configured"] in (True, False)

            delete_audit = client.delete(
                "/api/v1/platform/admin/audit-events", headers=operator_headers
            )
            assert delete_audit.status_code == 405
    finally:
        _cleanup(engine, account_ids=account_ids, enterprise_id=enterprise_id,
                 application_id=application_id)
        engine.dispose()

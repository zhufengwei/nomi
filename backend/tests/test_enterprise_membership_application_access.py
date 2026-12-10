from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_enterprise_members_can_read_and_edit_supplier_applications(monkeypatch) -> None:
    suffix = uuid4().hex
    subjects = {
        role: f"membership-{role}-{suffix}"
        for role in ("owner", "admin", "editor", "viewer", "suspended", "outsider")
    }
    provider_id = get_settings().oidc_provider_id

    def fake_verify(token, settings):
        role = token.removeprefix("token-")
        subject = subjects[role]
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name=role,
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
    enterprise_id = uuid4()
    application_id = None
    account_ids = {}

    try:
        with TestClient(create_app()) as client:
            for role in subjects:
                response = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer token-{role}"},
                )
                assert response.status_code == 200, response.text
                account_ids[role] = response.json()["id"]

            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (id, legal_name, country_code)
                        VALUES (:id, 'Membership Test Enterprise', 'CN')
                        """
                    ),
                    {"id": enterprise_id},
                )
                for role in ("owner", "admin", "editor", "viewer"):
                    connection.execute(
                        text(
                            """
                            INSERT INTO enterprise_membership
                                (user_account_id, enterprise_id, membership_role,
                                 membership_status, joined_at)
                            VALUES (CAST(:account_id AS uuid), :enterprise_id,
                                    :role, 'active', now())
                            """
                        ),
                        {
                            "account_id": account_ids[role],
                            "enterprise_id": enterprise_id,
                            "role": role,
                        },
                    )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at, suspended_at)
                        VALUES (CAST(:account_id AS uuid), :enterprise_id,
                                'editor', 'suspended', now(), now())
                        """
                    ),
                    {
                        "account_id": account_ids["suspended"],
                        "enterprise_id": enterprise_id,
                    },
                )

            created = client.post(
                "/api/v1/supplier-applications",
                headers={"Authorization": "Bearer token-owner"},
                json={
                    "application_kind": "new_supplier",
                    "enterprise_id": str(enterprise_id),
                },
            )
            assert created.status_code == 201, created.text
            application_id = created.json()["id"]

            for role in ("owner", "admin", "editor", "viewer"):
                headers = {"Authorization": f"Bearer token-{role}"}
                listed = client.get("/api/v1/supplier-applications", headers=headers)
                assert listed.status_code == 200
                assert application_id in [item["id"] for item in listed.json()["items"]]

                detail = client.get(
                    f"/api/v1/supplier-applications/{application_id}",
                    headers=headers,
                )
                assert detail.status_code == 200, detail.text

            for role in ("owner", "admin", "editor"):
                saved = client.put(
                    f"/api/v1/supplier-applications/{application_id}/steps/enterprise",
                    headers={"Authorization": f"Bearer token-{role}"},
                    json={"payload": {"legal_name": f"Updated by {role}"}},
                )
                assert saved.status_code == 200, saved.text

            viewer_headers = {"Authorization": "Bearer token-viewer"}
            viewer_write = client.put(
                f"/api/v1/supplier-applications/{application_id}/steps/enterprise",
                headers=viewer_headers,
                json={"payload": {"legal_name": "Viewer must not write"}},
            )
            assert viewer_write.status_code == 403

            viewer_submit = client.post(
                f"/api/v1/supplier-applications/{application_id}/submit",
                headers=viewer_headers,
            )
            assert viewer_submit.status_code == 403

            viewer_revisions = client.get(
                f"/api/v1/supplier-applications/{application_id}/revisions",
                headers=viewer_headers,
            )
            assert viewer_revisions.status_code == 200

            for role in ("suspended", "outsider"):
                headers = {"Authorization": f"Bearer token-{role}"}
                detail = client.get(
                    f"/api/v1/supplier-applications/{application_id}",
                    headers=headers,
                )
                assert detail.status_code == 404
                listed = client.get("/api/v1/supplier-applications", headers=headers)
                assert listed.status_code == 200
                assert application_id not in [item["id"] for item in listed.json()["items"]]
    finally:
        with engine.begin() as connection:
            if application_id:
                connection.execute(
                    text("DELETE FROM supplier_application_step WHERE application_id = CAST(:id AS uuid)"),
                    {"id": application_id},
                )
                connection.execute(
                    text("SELECT set_config('nomi.allow_revision_removal', 'on', true)")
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
                text("SELECT set_config('nomi.allow_owner_removal', 'on', true)")
            )
            connection.execute(
                text("DELETE FROM enterprise_membership WHERE enterprise_id = :id"),
                {"id": enterprise_id},
            )
            connection.execute(
                text("DELETE FROM enterprise WHERE id = :id"),
                {"id": enterprise_id},
            )
            connection.execute(
                text(
                    "DELETE FROM user_account "
                    "WHERE identity_provider = :provider AND subject_id LIKE :subject_prefix"
                ),
                {"provider": provider_id, "subject_prefix": f"membership-%-{suffix}"},
            )
        engine.dispose()

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_partner_bookmarks_and_relationship_lifecycle_are_tenant_scoped(monkeypatch) -> None:
    suffix = uuid4()
    subjects = {
        "token-owner-a": f"partner-owner-a-{suffix}",
        "token-viewer-a": f"partner-viewer-a-{suffix}",
        "token-owner-b": f"partner-owner-b-{suffix}",
        "token-owner-c": f"partner-owner-c-{suffix}",
    }

    def fake_verify(token, _settings):
        subject = subjects[token]
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name=subject,
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
    enterprise_ids: list[str] = []
    conversation_id = None

    try:
        with TestClient(create_app()) as client:
            accounts = {}
            for token in subjects:
                identity = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert identity.status_code == 200, identity.text
                accounts[token] = identity.json()["id"]

            with engine.begin() as connection:
                enterprise_a = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code, registered_city)
                        VALUES ('Partner Owner Enterprise', 'CN', 'Huzhou')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_b = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code, registered_city)
                        VALUES ('Partner Target Enterprise', 'CN', 'Ningbo')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_c = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Partner Outsider Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_ids.extend(
                    [str(enterprise_a), str(enterprise_b), str(enterprise_c)]
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:owner_a AS uuid), :enterprise_a, 'owner', 'active', now()),
                            (CAST(:viewer_a AS uuid), :enterprise_a, 'viewer', 'active', now()),
                            (CAST(:owner_b AS uuid), :enterprise_b, 'owner', 'active', now()),
                            (CAST(:owner_c AS uuid), :enterprise_c, 'owner', 'active', now())
                        """
                    ),
                    {
                        "owner_a": accounts["token-owner-a"],
                        "viewer_a": accounts["token-viewer-a"],
                        "owner_b": accounts["token-owner-b"],
                        "owner_c": accounts["token-owner-c"],
                        "enterprise_a": enterprise_a,
                        "enterprise_b": enterprise_b,
                        "enterprise_c": enterprise_c,
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_directory_profile
                            (enterprise_id, visibility_scope, searchable_fields,
                             updated_by_account_id)
                        VALUES
                            (:enterprise_id, 'platform', '["name","location"]'::jsonb,
                             CAST(:account_id AS uuid))
                        """
                    ),
                    {
                        "enterprise_id": enterprise_b,
                        "account_id": accounts["token-owner-b"],
                    },
                )

            owner_a = {"Authorization": "Bearer token-owner-a"}
            viewer_a = {"Authorization": "Bearer token-viewer-a"}
            owner_b = {"Authorization": "Bearer token-owner-b"}
            owner_c = {"Authorization": "Bearer token-owner-c"}

            created = client.post(
                "/api/v1/workbench/partners",
                headers=owner_a,
                json={
                    "enterprise_id": str(enterprise_a),
                    "target_enterprise_id": str(enterprise_b),
                    "note": "Potential packaging partner",
                },
            )
            assert created.status_code == 201, created.text
            assert created.json()["note"] == "Potential packaging partner"

            listed = client.get(
                "/api/v1/workbench/partners",
                params={"enterprise_id": str(enterprise_a)},
                headers=owner_a,
            )
            assert listed.status_code == 200, listed.text
            assert len(listed.json()["items"]) == 1
            assert listed.json()["items"][0]["legal_name"] == "Partner Target Enterprise"

            searched = client.get(
                "/api/v1/workbench/partners",
                params={"enterprise_id": str(enterprise_a), "q": "packaging"},
                headers=owner_a,
            )
            assert searched.status_code == 200, searched.text
            assert len(searched.json()["items"]) == 1

            searched_miss = client.get(
                "/api/v1/workbench/partners",
                params={"enterprise_id": str(enterprise_a), "q": "does-not-match"},
                headers=owner_a,
            )
            assert searched_miss.status_code == 200
            assert searched_miss.json()["items"] == []

            detail = client.get(
                f"/api/v1/workbench/partners/{enterprise_b}",
                params={"enterprise_id": str(enterprise_a)},
                headers=viewer_a,
            )
            assert detail.status_code == 200, detail.text
            assert detail.json()["is_bookmarked"] is True
            assert detail.json()["note"] == "Potential packaging partner"

            viewer_write = client.post(
                "/api/v1/workbench/partners",
                headers=viewer_a,
                json={
                    "enterprise_id": str(enterprise_a),
                    "target_enterprise_id": str(enterprise_b),
                },
            )
            assert viewer_write.status_code == 403, viewer_write.text

            outsider_detail = client.get(
                f"/api/v1/workbench/partners/{enterprise_a}",
                params={"enterprise_id": str(enterprise_c)},
                headers=owner_c,
            )
            assert outsider_detail.status_code == 404, outsider_detail.text

            conversation = client.post(
                "/api/v1/workbench/messages",
                headers=owner_a,
                json={
                    "enterprise_id": str(enterprise_a),
                    "recipient_enterprise_id": str(enterprise_b),
                    "conversation_type": "cooperation_request",
                    "subject": "Partner cooperation",
                    "body": "Let us establish a cooperation relationship.",
                },
            )
            assert conversation.status_code == 201, conversation.text
            conversation_id = conversation.json()["id"]

            accepted = client.post(
                f"/api/v1/workbench/messages/{conversation_id}/decision",
                headers=owner_b,
                json={"enterprise_id": str(enterprise_b), "decision": "accept"},
            )
            assert accepted.status_code == 200, accepted.text
            relationship_id = accepted.json()["relationship_id"]

            relationships = client.get(
                "/api/v1/workbench/partners",
                params={"enterprise_id": str(enterprise_a)},
                headers=owner_a,
            )
            assert relationships.json()["relationships"][0]["relationship_status"] == "active"

            viewer_end = client.post(
                f"/api/v1/workbench/partners/relationships/{relationship_id}/end",
                headers=viewer_a,
                json={"enterprise_id": str(enterprise_a)},
            )
            assert viewer_end.status_code == 403, viewer_end.text

            outsider_end = client.post(
                f"/api/v1/workbench/partners/relationships/{relationship_id}/end",
                headers=owner_c,
                json={"enterprise_id": str(enterprise_c)},
            )
            assert outsider_end.status_code == 404, outsider_end.text

            ended = client.post(
                f"/api/v1/workbench/partners/relationships/{relationship_id}/end",
                headers=owner_a,
                json={"enterprise_id": str(enterprise_a), "reason": "Pilot ended"},
            )
            assert ended.status_code == 200, ended.text
            assert ended.json()["relationship_status"] == "ended"

            active_only = client.get(
                "/api/v1/workbench/partners",
                params={"enterprise_id": str(enterprise_a)},
                headers=owner_a,
            )
            assert active_only.json()["relationships"] == []

            with_ended = client.get(
                "/api/v1/workbench/partners",
                params={"enterprise_id": str(enterprise_a), "include_ended": "true"},
                headers=owner_a,
            )
            assert with_ended.status_code == 200, with_ended.text
            assert with_ended.json()["relationships"][0]["relationship_status"] == "ended"
            assert with_ended.json()["relationships"][0]["end_reason"] == "Pilot ended"

            repeated_end = client.post(
                f"/api/v1/workbench/partners/relationships/{relationship_id}/end",
                headers=owner_b,
                json={"enterprise_id": str(enterprise_b)},
            )
            assert repeated_end.status_code == 404

            viewer_delete = client.delete(
                f"/api/v1/workbench/partners/{enterprise_b}",
                params={"enterprise_id": str(enterprise_a)},
                headers=viewer_a,
            )
            assert viewer_delete.status_code == 403

            deleted = client.delete(
                f"/api/v1/workbench/partners/{enterprise_b}",
                params={"enterprise_id": str(enterprise_a)},
                headers=owner_a,
            )
            assert deleted.status_code == 204
            deleted_again = client.delete(
                f"/api/v1/workbench/partners/{enterprise_b}",
                params={"enterprise_id": str(enterprise_a)},
                headers=owner_a,
            )
            assert deleted_again.status_code == 404
    finally:
        with engine.begin() as connection:
            if conversation_id:
                connection.execute(
                    text(
                        "DELETE FROM enterprise_cooperation_relationship "
                        "WHERE source_conversation_id = CAST(:id AS uuid)"
                    ),
                    {"id": conversation_id},
                )
                connection.execute(
                    text(
                        "DELETE FROM platform_conversation_read_state "
                        "WHERE conversation_id = CAST(:id AS uuid)"
                    ),
                    {"id": conversation_id},
                )
                connection.execute(
                    text(
                        "DELETE FROM platform_message "
                        "WHERE conversation_id = CAST(:id AS uuid)"
                    ),
                    {"id": conversation_id},
                )
                connection.execute(
                    text(
                        "DELETE FROM platform_conversation_participant "
                        "WHERE conversation_id = CAST(:id AS uuid)"
                    ),
                    {"id": conversation_id},
                )
                connection.execute(
                    text(
                        "DELETE FROM platform_conversation "
                        "WHERE id = CAST(:id AS uuid)"
                    ),
                    {"id": conversation_id},
                )
            if enterprise_ids:
                connection.execute(
                    text(
                        "DELETE FROM enterprise_partner_bookmark "
                        "WHERE owner_enterprise_id = ANY(CAST(:ids AS uuid[])) "
                        "OR target_enterprise_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": enterprise_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM enterprise_directory_profile "
                        "WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": enterprise_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM enterprise_membership "
                        "WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": enterprise_ids},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": enterprise_ids},
                )
        engine.dispose()

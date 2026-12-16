from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_platform_cooperation_inbox_is_real_and_tenant_scoped(monkeypatch) -> None:
    suffix = uuid4()
    subjects = {
        "token-a": f"message-sender-{suffix}",
        "token-b": f"message-recipient-{suffix}",
        "token-c": f"message-outsider-{suffix}",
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
            account_ids = {}
            for token, label in [("token-a", "a"), ("token-b", "b"), ("token-c", "c")]:
                identity = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert identity.status_code == 200, identity.text
                account_ids[label] = identity.json()["id"]

            with engine.begin() as connection:
                enterprise_a = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Message Sender Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_b = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Message Recipient Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_c = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Message Outsider Enterprise', 'CN')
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
                            (CAST(:account_a AS uuid), :enterprise_a, 'owner', 'active', now()),
                            (CAST(:account_b AS uuid), :enterprise_b, 'owner', 'active', now()),
                            (CAST(:account_c AS uuid), :enterprise_c, 'owner', 'active', now())
                        """
                    ),
                    {
                        "account_a": account_ids["a"],
                        "account_b": account_ids["b"],
                        "account_c": account_ids["c"],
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
                            (:enterprise_id, 'platform', '["name"]'::jsonb,
                             CAST(:account_id AS uuid))
                        """
                    ),
                    {"enterprise_id": enterprise_b, "account_id": account_ids["b"]},
                )

            sender_headers = {"Authorization": "Bearer token-a"}
            recipient_headers = {"Authorization": "Bearer token-b"}
            outsider_headers = {"Authorization": "Bearer token-c"}

            created = client.post(
                "/api/v1/workbench/messages",
                headers=sender_headers,
                json={
                    "enterprise_id": str(enterprise_a),
                    "recipient_enterprise_id": str(enterprise_b),
                    "conversation_type": "cooperation_request",
                    "subject": "Manufacturing cooperation",
                    "body": "We would like to discuss a potential manufacturing partnership.",
                },
            )
            assert created.status_code == 201, created.text
            conversation_id = created.json()["id"]

            recipient_inbox = client.get(
                "/api/v1/workbench/messages",
                params={"enterprise_id": str(enterprise_b), "box": "inbox"},
                headers=recipient_headers,
            )
            assert recipient_inbox.status_code == 200, recipient_inbox.text
            assert recipient_inbox.json()["total"] == 1
            assert recipient_inbox.json()["items"][0]["unread"] is True
            assert recipient_inbox.json()["items"][0]["counterparty_name"] == (
                "Message Sender Enterprise"
            )

            sender_outbox = client.get(
                "/api/v1/workbench/messages",
                params={"enterprise_id": str(enterprise_a), "box": "sent"},
                headers=sender_headers,
            )
            assert sender_outbox.status_code == 200
            assert sender_outbox.json()["total"] == 1
            assert sender_outbox.json()["items"][0]["unread"] is False

            detail = client.get(
                f"/api/v1/workbench/messages/{conversation_id}",
                params={"enterprise_id": str(enterprise_b)},
                headers=recipient_headers,
            )
            assert detail.status_code == 200, detail.text
            assert detail.json()["messages"][0]["body"].startswith("We would like")

            reply = client.post(
                f"/api/v1/workbench/messages/{conversation_id}/replies",
                headers=recipient_headers,
                json={
                    "enterprise_id": str(enterprise_b),
                    "body": "Thank you. Please send the product specifications.",
                },
            )
            assert reply.status_code == 201, reply.text

            sender_after_reply = client.get(
                "/api/v1/workbench/messages",
                params={"enterprise_id": str(enterprise_a), "box": "sent"},
                headers=sender_headers,
            )
            assert sender_after_reply.json()["items"][0]["last_message_body"].startswith(
                "Thank you"
            )
            assert sender_after_reply.json()["items"][0]["unread"] is True

            marked = client.post(
                f"/api/v1/workbench/messages/{conversation_id}/read",
                params={"enterprise_id": str(enterprise_b)},
                headers=recipient_headers,
            )
            assert marked.status_code == 204
            unread = client.get(
                "/api/v1/workbench/messages",
                params={
                    "enterprise_id": str(enterprise_b),
                    "box": "inbox",
                    "unread_only": "true",
                },
                headers=recipient_headers,
            )
            assert unread.status_code == 200
            assert unread.json()["total"] == 0

            summary = client.get(
                "/api/v1/workbench/summary",
                params={"enterprise_id": str(enterprise_b)},
                headers=recipient_headers,
            )
            assert summary.status_code == 200, summary.text
            assert summary.json()["incoming_request_count"] == 1
            assert summary.json()["unread_conversation_count"] == 0

            decision = client.post(
                f"/api/v1/workbench/messages/{conversation_id}/decision",
                headers=recipient_headers,
                json={"enterprise_id": str(enterprise_b), "decision": "accept"},
            )
            assert decision.status_code == 200, decision.text
            assert decision.json()["status"] == "accepted"
            assert decision.json()["relationship_id"]

            recipient_partners = client.get(
                "/api/v1/workbench/partners",
                params={"enterprise_id": str(enterprise_b)},
                headers=recipient_headers,
            )
            assert recipient_partners.status_code == 200
            assert len(recipient_partners.json()["relationships"]) == 1
            assert recipient_partners.json()["relationships"][0]["enterprise_id"] == str(enterprise_a)

            repeated_decision = client.post(
                f"/api/v1/workbench/messages/{conversation_id}/decision",
                headers=recipient_headers,
                json={"enterprise_id": str(enterprise_b), "decision": "decline"},
            )
            assert repeated_decision.status_code == 409

            summary_after_accept = client.get(
                "/api/v1/workbench/summary",
                params={"enterprise_id": str(enterprise_b)},
                headers=recipient_headers,
            )
            assert summary_after_accept.json()["incoming_request_count"] == 0

            outsider = client.get(
                f"/api/v1/workbench/messages/{conversation_id}",
                params={"enterprise_id": str(enterprise_c)},
                headers=outsider_headers,
            )
            assert outsider.status_code == 404
    finally:
        with engine.begin() as connection:
            if conversation_id:
                connection.execute(
                    text(
                        """
                        DELETE FROM enterprise_cooperation_relationship
                        WHERE source_conversation_id = CAST(:conversation_id AS uuid)
                        """
                    ),
                    {"conversation_id": conversation_id},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM platform_conversation_read_state
                        WHERE conversation_id = CAST(:conversation_id AS uuid)
                        """
                    ),
                    {"conversation_id": conversation_id},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM platform_message
                        WHERE conversation_id = CAST(:conversation_id AS uuid)
                        """
                    ),
                    {"conversation_id": conversation_id},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM platform_conversation_participant
                        WHERE conversation_id = CAST(:conversation_id AS uuid)
                        """
                    ),
                    {"conversation_id": conversation_id},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM platform_conversation
                        WHERE id = CAST(:conversation_id AS uuid)
                        """
                    ),
                    {"conversation_id": conversation_id},
                )
            if enterprise_ids:
                connection.execute(
                    text(
                        """
                        DELETE FROM enterprise_directory_profile
                        WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))
                        """
                    ),
                    {"ids": enterprise_ids},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM enterprise_membership
                        WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))
                        """
                    ),
                    {"ids": enterprise_ids},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": enterprise_ids},
                )
        engine.dispose()


def test_message_viewer_is_read_only_and_inbox_paginates(monkeypatch) -> None:
    suffix = uuid4()
    subjects = {
        "token-sender": f"message-page-sender-{suffix}",
        "token-recipient": f"message-page-recipient-{suffix}",
        "token-viewer": f"message-page-viewer-{suffix}",
        "token-outsider": f"message-page-outsider-{suffix}",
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
    conversation_ids: list[str] = []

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
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Message Page Sender', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_b = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Message Page Recipient', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_c = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Message Page Private Outsider', 'CN')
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
                            (CAST(:sender AS uuid), :enterprise_a, 'owner', 'active', now()),
                            (CAST(:recipient AS uuid), :enterprise_b, 'owner', 'active', now()),
                            (CAST(:viewer AS uuid), :enterprise_b, 'viewer', 'active', now()),
                            (CAST(:outsider AS uuid), :enterprise_c, 'owner', 'active', now())
                        """
                    ),
                    {
                        "sender": accounts["token-sender"],
                        "recipient": accounts["token-recipient"],
                        "viewer": accounts["token-viewer"],
                        "outsider": accounts["token-outsider"],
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
                            (:enterprise_id, 'platform', '["name"]'::jsonb,
                             CAST(:account_id AS uuid))
                        """
                    ),
                    {
                        "enterprise_id": enterprise_b,
                        "account_id": accounts["token-recipient"],
                    },
                )

            sender = {"Authorization": "Bearer token-sender"}
            recipient = {"Authorization": "Bearer token-recipient"}
            viewer = {"Authorization": "Bearer token-viewer"}
            outsider = {"Authorization": "Bearer token-outsider"}

            for index in range(2):
                created = client.post(
                    "/api/v1/workbench/messages",
                    headers=sender,
                    json={
                        "enterprise_id": str(enterprise_a),
                        "recipient_enterprise_id": str(enterprise_b),
                        "conversation_type": "purchase_inquiry",
                        "subject": f"Paged inquiry {index}",
                        "body": f"Inquiry body {index}",
                    },
                )
                assert created.status_code == 201, created.text
                conversation_ids.append(created.json()["id"])

            first_page = client.get(
                "/api/v1/workbench/messages",
                params={
                    "enterprise_id": str(enterprise_b),
                    "box": "inbox",
                    "limit": 1,
                    "offset": 0,
                },
                headers=recipient,
            )
            assert first_page.status_code == 200, first_page.text
            assert first_page.json()["total"] == 2
            assert len(first_page.json()["items"]) == 1

            second_page = client.get(
                "/api/v1/workbench/messages",
                params={
                    "enterprise_id": str(enterprise_b),
                    "box": "inbox",
                    "limit": 1,
                    "offset": 1,
                },
                headers=recipient,
            )
            assert second_page.status_code == 200
            assert len(second_page.json()["items"]) == 1
            assert first_page.json()["items"][0]["id"] != second_page.json()["items"][0]["id"]

            viewer_inbox = client.get(
                "/api/v1/workbench/messages",
                params={"enterprise_id": str(enterprise_b), "box": "inbox"},
                headers=viewer,
            )
            assert viewer_inbox.status_code == 200
            assert viewer_inbox.json()["total"] == 2

            conversation_id = conversation_ids[0]
            viewer_detail = client.get(
                f"/api/v1/workbench/messages/{conversation_id}",
                params={"enterprise_id": str(enterprise_b)},
                headers=viewer,
            )
            assert viewer_detail.status_code == 200

            viewer_reply = client.post(
                f"/api/v1/workbench/messages/{conversation_id}/replies",
                headers=viewer,
                json={"enterprise_id": str(enterprise_b), "body": "Viewer reply"},
            )
            assert viewer_reply.status_code == 403, viewer_reply.text

            viewer_decision = client.post(
                f"/api/v1/workbench/messages/{conversation_id}/decision",
                headers=viewer,
                json={"enterprise_id": str(enterprise_b), "decision": "accept"},
            )
            assert viewer_decision.status_code == 403, viewer_decision.text

            wrong_scope = client.get(
                "/api/v1/workbench/messages",
                params={"enterprise_id": str(enterprise_c)},
                headers=sender,
            )
            assert wrong_scope.status_code == 403, wrong_scope.text

            outsider_detail = client.get(
                f"/api/v1/workbench/messages/{conversation_id}",
                params={"enterprise_id": str(enterprise_c)},
                headers=outsider,
            )
            assert outsider_detail.status_code == 404

            private_target = client.post(
                "/api/v1/workbench/messages",
                headers=sender,
                json={
                    "enterprise_id": str(enterprise_a),
                    "recipient_enterprise_id": str(enterprise_c),
                    "conversation_type": "sourcing_request",
                    "subject": "Private target",
                    "body": "This must not be created.",
                },
            )
            assert private_target.status_code == 404, private_target.text
    finally:
        with engine.begin() as connection:
            if conversation_ids:
                connection.execute(
                    text(
                        "DELETE FROM enterprise_cooperation_relationship "
                        "WHERE source_conversation_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": conversation_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM platform_conversation_read_state "
                        "WHERE conversation_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": conversation_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM platform_message "
                        "WHERE conversation_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": conversation_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM platform_conversation_participant "
                        "WHERE conversation_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": conversation_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM platform_conversation "
                        "WHERE id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": conversation_ids},
                )
            if enterprise_ids:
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

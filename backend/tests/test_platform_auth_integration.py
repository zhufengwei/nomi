"""Integration tests for NOMI-PLATFORM-AUTH-INTEGRATION-002 backend requirements.

Covers:
- B3: archived enterprises deny all direct workbench/supplier API access even
  for existing active members, without silently revoking memberships.
- B5: audited, narrow operator offboarding (self-revoke, last-admin and
  protected bootstrap role safeguards; revoke then disable).
- D: self-service enterprise creation, idempotency, duplicate/claim protection,
  review status separation, controlled ownership claims and audit records.
- B2: single merged Alembic head and seeded permissions.

All tests use isolated rows with unique suffixes and remove them afterwards.
"""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import httpx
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


def _engine():
    return create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))


def _login(client: TestClient, token: str) -> dict:
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return response.json()


def _remove_accounts(engine, account_ids: list[str]) -> None:
    """Remove test accounts and their private rows (keeps other data intact)."""
    if not account_ids:
        return
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                DELETE FROM platform_audit_event
                WHERE actor_account_id = ANY(CAST(:ids AS uuid[]))
                   OR resource_id IN (
                       SELECT id FROM user_platform_role
                       WHERE user_account_id = ANY(CAST(:ids AS uuid[]))
                   )
                """
            ),
            {"ids": account_ids},
        )
        connection.execute(
            text(
                "DELETE FROM user_platform_role "
                "WHERE user_account_id = ANY(CAST(:ids AS uuid[])) "
                "OR assigned_by_account_id = ANY(CAST(:ids AS uuid[])) "
                "OR revoked_by_account_id = ANY(CAST(:ids AS uuid[]))"
            ),
            {"ids": account_ids},
        )
        connection.execute(
            text("DELETE FROM user_account WHERE id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": account_ids},
        )


def _delete_enterprises(engine, enterprise_ids: list[str]) -> None:
    if not enterprise_ids:
        return
    with engine.begin() as connection:
        connection.execute(
            text(
                "DELETE FROM platform_audit_event "
                "WHERE resource_id = ANY(CAST(:ids AS uuid[])) "
                "OR metadata->>'enterprise_id' = ANY(CAST(:ids_text AS text[]))"
            ),
            {"ids": enterprise_ids, "ids_text": enterprise_ids},
        )
        connection.execute(
            text(
                "DELETE FROM enterprise_ownership_claim "
                "WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"
            ),
            {"ids": enterprise_ids},
        )
        connection.execute(
            text(
                "DELETE FROM enterprise_registration "
                "WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"
            ),
            {"ids": enterprise_ids},
        )
        connection.execute(
            text(
                "DELETE FROM enterprise_business_type "
                "WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"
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
                "DELETE FROM enterprise_factory_relation "
                "WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"
            ),
            {"ids": enterprise_ids},
        )
        connection.execute(
            text(
                "DELETE FROM enterprise_membership_event "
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


def _grant_role(engine, account_id: str, role_code: str, actor_id: str | None = None) -> str:
    with engine.begin() as connection:
        return connection.execute(
            text(
                """
                INSERT INTO user_platform_role
                    (user_account_id, role_id, scope_type, assignment_status,
                     assigned_by_account_id)
                SELECT CAST(:account_id AS uuid), r.id, 'global', 'active',
                       CAST(:actor_id AS uuid)
                FROM platform_role r
                WHERE r.role_code = :role_code AND r.role_status = 'active'
                RETURNING id::text
                """
            ),
            {
                "account_id": account_id,
                "role_code": role_code,
                "actor_id": actor_id or account_id,
            },
        ).scalar_one()


def test_archived_enterprise_denies_all_member_api_access_without_revoking_membership(
    monkeypatch,
) -> None:
    suffix = uuid4().hex
    accounts = {
        "owner-token": f"arch-owner-{suffix}",
        "outsider-token": f"arch-outsider-{suffix}",
        "operator-token": f"arch-operator-{suffix}",
    }
    monkeypatch.setattr("app.core.auth.verify_identity_token", _make_verify(accounts))
    engine = _engine()
    account_ids: list[str] = []
    enterprise_ids: list[str] = []
    factory_ids: list[str] = []
    product_ids: list[str] = []
    application_ids: list[str] = []
    try:
        with TestClient(create_app()) as client:
            owner = _login(client, "owner-token")
            outsider = _login(client, "outsider-token")
            operator = _login(client, "operator-token")
            account_ids = [owner["id"], outsider["id"], operator["id"]]
            _grant_role(engine, operator["id"], "platform_admin")

            owner_headers = {"Authorization": "Bearer owner-token"}
            outsider_headers = {"Authorization": "Bearer outsider-token"}
            operator_headers = {"Authorization": "Bearer operator-token"}

            with engine.begin() as connection:
                enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES (:name, 'CN')
                        RETURNING id::text
                        """
                    ),
                    {"name": f"Archived Guard Enterprise {suffix}"},
                ).scalar_one()
                enterprise_ids.append(enterprise_id)
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:account_id AS uuid), CAST(:enterprise_id AS uuid),
                             'owner', 'active', now())
                        """
                    ),
                    {"account_id": owner["id"], "enterprise_id": enterprise_id},
                )
                factory_id = connection.execute(
                    text(
                        "INSERT INTO factory_profile (profile_name) "
                        "VALUES (:name) RETURNING id::text"
                    ),
                    {"name": f"Archived Guard Factory {suffix}"},
                ).scalar_one()
                factory_ids.append(factory_id)
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES (CAST(:enterprise_id AS uuid),
                                CAST(:factory_id AS uuid), 'owner')
                        """
                    ),
                    {"enterprise_id": enterprise_id, "factory_id": factory_id},
                )
                application_id = connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application
                            (applicant_account_id, application_kind, enterprise_id,
                             status, current_revision_no)
                        VALUES (CAST(:account_id AS uuid), 'new_supplier',
                                CAST(:enterprise_id AS uuid), 'draft', 1)
                        RETURNING id::text
                        """
                    ),
                    {"account_id": owner["id"], "enterprise_id": enterprise_id},
                ).scalar_one()
                application_ids.append(application_id)

            params = {"enterprise_id": enterprise_id}
            created_product = client.post(
                "/api/v1/workbench/products",
                headers=owner_headers,
                json={
                    "enterprise_id": enterprise_id,
                    "product_name": f"Archive Guard Product {suffix}",
                    "factory_relations": [
                        {
                            "factory_id": factory_id,
                            "production_relation_type": "self_manufactured",
                        }
                    ],
                },
            )
            assert created_product.status_code == 201, created_product.text
            product_ids.append(created_product.json()["product_id"])

            assert (
                client.get(
                    "/api/v1/workbench/summary", headers=owner_headers, params=params
                ).status_code
                == 200
            )
            assert (
                client.get(
                    "/api/v1/workbench/organizations", headers=owner_headers
                ).json()["items"][0]["enterprise_id"]
                == enterprise_id
            )

            archived = client.post(
                f"/api/v1/platform/admin/enterprises/{enterprise_id}/status",
                headers=operator_headers,
                json={"record_status": "archived", "reason": "B3 archived access check"},
            )
            assert archived.status_code == 200, archived.text

            # Memberships are not silently revoked by archiving.
            with engine.connect() as connection:
                membership = connection.execute(
                    text(
                        """
                        SELECT membership_status FROM enterprise_membership
                        WHERE enterprise_id = CAST(:enterprise_id AS uuid)
                          AND user_account_id = CAST(:account_id AS uuid)
                        """
                    ),
                    {"enterprise_id": enterprise_id, "account_id": owner["id"]},
                ).scalar_one()
                assert membership == "active"

            # Every read/write path using central membership authorization denies.
            for method, path, kwargs in [
                ("GET", "/api/v1/workbench/summary", {"params": params}),
                ("GET", "/api/v1/workbench/directory-profile", {"params": params}),
                (
                    "PUT",
                    "/api/v1/workbench/directory-profile",
                    {
                        "json": {
                            "enterprise_id": enterprise_id,
                            "visibility_scope": "private",
                            "searchable_fields": ["name"],
                        }
                    },
                ),
                ("GET", "/api/v1/workbench/enterprise-profile", {"params": params}),
                (
                    "PUT",
                    "/api/v1/workbench/enterprise-profile",
                    {
                        "json": {
                            "enterprise_id": enterprise_id,
                            "legal_name": f"Archived Guard Enterprise {suffix}",
                            "country_code": "CN",
                            "registration_status": "unknown",
                            "business_types": ["manufacturer"],
                        }
                    },
                ),
                (
                    "GET",
                    "/api/v1/workbench/search",
                    {"params": {**params, "q": "Archived Guard"}},
                ),
                ("GET", "/api/v1/workbench/partners", {"params": params}),
                ("GET", "/api/v1/workbench/products", {"params": params}),
                (
                    "GET",
                    f"/api/v1/workbench/products/{product_ids[0]}",
                    {"params": params},
                ),
                (
                    "POST",
                    "/api/v1/workbench/products",
                    {
                        "json": {
                            "enterprise_id": enterprise_id,
                            "product_name": "Should Not Exist",
                            "factory_relations": [
                                {
                                    "factory_id": factory_id,
                                    "production_relation_type": "self_manufactured",
                                }
                            ],
                        }
                    },
                ),
                (
                    "GET",
                    f"/api/v1/workbench/products/{product_ids[0]}/images",
                    {"params": params},
                ),
                ("GET", "/api/v1/workbench/factories", {"params": params}),
                ("GET", "/api/v1/workbench/group-productions", {"params": params}),
                ("GET", "/api/v1/workbench/messages", {"params": params}),
                ("GET", "/api/v1/workbench/members", {"params": params}),
                (
                    "POST",
                    "/api/v1/workbench/members/invitations",
                    {
                        "json": {
                            "enterprise_id": enterprise_id,
                            "email": outsider["email"],
                            "membership_role": "editor",
                        }
                    },
                ),
                ("GET", "/api/v1/workbench/files", {"params": params}),
                (
                    "POST",
                    "/api/v1/workbench/files/upload-intents",
                    {
                        "json": {
                            "enterprise_id": enterprise_id,
                            "application_id": application_ids[0],
                            "step_code": "enterprise",
                            "filename": "blocked.pdf",
                            "mime_type": "application/pdf",
                            "size_bytes": 128,
                        }
                    },
                ),
                (
                    "GET",
                    f"/api/v1/supplier-applications/{application_ids[0]}",
                    {},
                ),
                (
                    "PUT",
                    f"/api/v1/supplier-applications/{application_ids[0]}/steps/enterprise",
                    {"json": {"payload": {}, "step_status": "in_progress"}},
                ),
            ]:
                response = client.request(method, path, headers=owner_headers, **kwargs)
                expected = 404 if path.startswith("/api/v1/supplier-applications") else 403
                assert response.status_code == expected, (
                    method,
                    path,
                    response.status_code,
                    response.text,
                )

            organizations = client.get(
                "/api/v1/workbench/organizations", headers=owner_headers
            ).json()["items"]
            assert all(item["enterprise_id"] != enterprise_id for item in organizations)

            applications = client.get(
                "/api/v1/supplier-applications", headers=owner_headers
            ).json()["items"]
            assert all(item["id"] != application_ids[0] for item in applications)

            claim = client.post(
                "/api/v1/workbench/enterprise-claims",
                headers=outsider_headers,
                json={
                    "enterprise_id": enterprise_id,
                    "requested_role": "editor",
                    "justification": "Trying to join an archived enterprise for test",
                },
            )
            assert claim.status_code == 409, claim.text

            restored = client.post(
                f"/api/v1/platform/admin/enterprises/{enterprise_id}/status",
                headers=operator_headers,
                json={"record_status": "active", "reason": "Restore enterprise access"},
            )
            assert restored.status_code == 200, restored.text
            assert (
                client.get(
                    "/api/v1/workbench/summary", headers=owner_headers, params=params
                ).status_code
                == 200
            )
    finally:
        with engine.begin() as connection:
            if product_ids:
                connection.execute(
                    text(
                        "DELETE FROM product_factory_relation "
                        "WHERE product_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": product_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM product_model WHERE product_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": product_ids},
                )
                connection.execute(
                    text("DELETE FROM product WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": product_ids},
                )
            if factory_ids:
                connection.execute(
                    text(
                        "DELETE FROM enterprise_factory_relation "
                        "WHERE factory_profile_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": factory_ids},
                )
            if application_ids:
                connection.execute(
                    text(
                        "DELETE FROM supplier_application "
                        "WHERE id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": application_ids},
                )
            if factory_ids:
                connection.execute(
                    text(
                        "DELETE FROM factory_profile WHERE id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": factory_ids},
                )
        _delete_enterprises(engine, enterprise_ids)
        _remove_accounts(engine, account_ids)
        engine.dispose()


def test_operator_offboarding_is_audited_narrow_and_protects_last_admin(monkeypatch) -> None:
    suffix = uuid4().hex
    accounts = {
        "actor-token": f"off-actor-{suffix}",
        "target-token": f"off-target-{suffix}",
        "manager-token": f"off-manager-{suffix}",
        "offboarder-token": f"off-offboarder-{suffix}",
        "outsider-token": f"off-outsider-{suffix}",
    }
    monkeypatch.setattr("app.core.auth.verify_identity_token", _make_verify(accounts))
    engine = _engine()
    account_ids: list[str] = []
    role_id: str | None = None
    try:
        with TestClient(create_app()) as client:
            actor = _login(client, "actor-token")
            target = _login(client, "target-token")
            manager = _login(client, "manager-token")
            offboarder = _login(client, "offboarder-token")
            outsider = _login(client, "outsider-token")
            account_ids = [
                actor["id"],
                target["id"],
                manager["id"],
                offboarder["id"],
                outsider["id"],
            ]
            with engine.begin() as connection:
                other_admins = connection.execute(
                    text(
                        """
                        SELECT count(*) FROM user_platform_role upr
                        JOIN platform_role r ON r.id = upr.role_id
                        JOIN user_account ua ON ua.id = upr.user_account_id
                        WHERE r.role_code = 'platform_admin'
                          AND upr.assignment_status = 'active'
                          AND ua.account_status = 'active'
                        """
                    )
                ).scalar_one()
                assert other_admins == 0, "Shared test database has leftover platform_admin grants"

            actor_admin_assignment = _grant_role(engine, actor["id"], "platform_admin")
            target_admin_assignment = _grant_role(engine, target["id"], "platform_admin")
            target_reviewer_assignment = _grant_role(engine, target["id"], "supplier_reviewer")
            manager_assignment = _grant_role(
                engine, manager["id"], "platform_access_manager"
            )
            with engine.begin() as connection:
                role_id = connection.execute(
                    text(
                        """
                        INSERT INTO platform_role (role_code, role_name, description)
                        VALUES (:code, 'Test offboarder', 'Narrow offboarding test role')
                        RETURNING id::text
                        """
                    ),
                    {"code": f"test_offboarder_{suffix}"},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO platform_role_permission (role_id, permission_id)
                        SELECT CAST(:role_id AS uuid), p.id
                        FROM platform_permission p
                        WHERE p.permission_code = 'platform_access.offboard'
                        """
                    ),
                    {"role_id": role_id},
                )
            offboarder_assignment = _grant_role(engine, offboarder["id"], f"test_offboarder_{suffix}")

            actor_headers = {
                "Authorization": "Bearer actor-token",
                "X-Request-ID": f"offboard-{suffix}",
            }
            target_headers = {"Authorization": "Bearer target-token"}
            offboarder_headers = {"Authorization": "Bearer offboarder-token"}

            # platform_admin does NOT get unrestricted platform_access.manage.
            manage_attempt = client.get(
                "/api/v1/platform/access/assignments", headers=actor_headers
            )
            assert manage_attempt.status_code == 403, manage_attempt.text

            # Self-revocation is blocked.
            self_revoke = client.post(
                f"/api/v1/platform/admin/users/{actor['id']}/platform-roles/"
                f"{actor_admin_assignment}/revoke",
                headers=actor_headers,
                json={"reason": "Attempting self revocation"},
            )
            assert self_revoke.status_code == 409, self_revoke.text

            # Assignment must belong to the path user.
            wrong_user = client.post(
                f"/api/v1/platform/admin/users/{outsider['id']}/platform-roles/"
                f"{target_admin_assignment}/revoke",
                headers=actor_headers,
                json={"reason": "Wrong user path"},
            )
            assert wrong_user.status_code == 404, wrong_user.text

            # The bootstrap platform_access_manager role stays out-of-band.
            protected = client.post(
                f"/api/v1/platform/admin/users/{manager['id']}/platform-roles/"
                f"{manager_assignment}/revoke",
                headers=actor_headers,
                json={"reason": "Attempt to revoke protected bootstrap role"},
            )
            assert protected.status_code == 403, protected.text

            # Revoke the target's platform_admin assignment (audited).
            revoked = client.post(
                f"/api/v1/platform/admin/users/{target['id']}/platform-roles/"
                f"{target_admin_assignment}/revoke",
                headers=actor_headers,
                json={"reason": "Departing platform operator"},
            )
            assert revoked.status_code == 200, revoked.text
            assert revoked.json()["role_code"] == "platform_admin"
            assert revoked.json()["status"] == "revoked"

            # Non-platform-admin account holding only the narrow offboard
            # permission cannot remove the last active platform_admin.
            last_admin = client.post(
                f"/api/v1/platform/admin/users/{actor['id']}/platform-roles/"
                f"{actor_admin_assignment}/revoke",
                headers=offboarder_headers,
                json={"reason": "Attempt to revoke last active administrator"},
            )
            assert last_admin.status_code == 409, last_admin.text
            assert "last active platform_admin" in last_admin.text

            with engine.connect() as connection:
                row = connection.execute(
                    text(
                        """
                        SELECT assignment_status, revoked_by_account_id::text,
                               revoke_reason, revoked_at IS NOT NULL AS has_revoked_at
                        FROM user_platform_role WHERE id = CAST(:id AS uuid)
                        """
                    ),
                    {"id": target_admin_assignment},
                ).mappings().one()
                assert row["assignment_status"] == "revoked"
                assert row["revoked_by_account_id"] == actor["id"]
                assert row["revoke_reason"] == "Departing platform operator"
                assert row["has_revoked_at"] is True

                audit = connection.execute(
                    text(
                        """
                        SELECT action, outcome, actor_account_id::text AS actor_id,
                               metadata
                        FROM platform_audit_event
                        WHERE action = 'platform_access.offboard_role_revoked'
                          AND resource_id = CAST(:id AS uuid)
                        """
                    ),
                    {"id": target_admin_assignment},
                ).mappings().one()
                assert audit["outcome"] == "success"
                assert audit["actor_id"] == actor["id"]
                metadata = audit["metadata"]
                if isinstance(metadata, str):
                    metadata = json.loads(metadata)
                assert metadata["target_user_account_id"] == target["id"]
                assert metadata["role_code"] == "platform_admin"
                assert metadata["reason"] == "Departing platform operator"

            # Target still has supplier_reviewer, so disabling is refused.
            blocked_disable = client.post(
                f"/api/v1/platform/admin/users/{target['id']}/status",
                headers=actor_headers,
                json={"account_status": "disabled", "reason": "Offboard target account"},
            )
            assert blocked_disable.status_code == 409, blocked_disable.text

            # Revoke the remaining non-protected platform role, then disable.
            revoked_reviewer = client.post(
                f"/api/v1/platform/admin/users/{target['id']}/platform-roles/"
                f"{target_reviewer_assignment}/revoke",
                headers=actor_headers,
                json={"reason": "Departing operator remaining role"},
            )
            assert revoked_reviewer.status_code == 200, revoked_reviewer.text
            disabled = client.post(
                f"/api/v1/platform/admin/users/{target['id']}/status",
                headers=actor_headers,
                json={"account_status": "disabled", "reason": "Departed operator"},
            )
            assert disabled.status_code == 200, disabled.text
            assert disabled.json()["account_status"] == "disabled"

            # A disabled operator's token can no longer authenticate.
            after_disable = client.get("/api/v1/auth/me", headers=target_headers)
            assert after_disable.status_code == 403

            # Revoking an already revoked assignment is a conflict.
            again = client.post(
                f"/api/v1/platform/admin/users/{target['id']}/platform-roles/"
                f"{target_admin_assignment}/revoke",
                headers=actor_headers,
                json={"reason": "Already revoked assignment"},
            )
            assert again.status_code == 409, again.text

            # Offboarder role itself is not a platform_admin; cleanup check.
            assert offboarder_assignment
    finally:
        with engine.begin() as connection:
            if role_id:
                connection.execute(
                    text(
                        "DELETE FROM user_platform_role WHERE role_id = CAST(:id AS uuid)"
                    ),
                    {"id": role_id},
                )
                connection.execute(
                    text(
                        "DELETE FROM platform_role_permission WHERE role_id = CAST(:id AS uuid)"
                    ),
                    {"id": role_id},
                )
                connection.execute(
                    text("DELETE FROM platform_role WHERE id = CAST(:id AS uuid)"),
                    {"id": role_id},
                )
        _remove_accounts(engine, account_ids)
        engine.dispose()


def _create_payload(name: str, identifier: str | None = None) -> dict:
    payload = {
        "legal_name": name,
        "country_code": "CN",
        "registration_authority": "CN-SAMR" if identifier else None,
        "registration_number": identifier,
        "registered_city": "Hangzhou",
        "profile_description": "Self-service enterprise onboarding test",
    }
    if identifier is None:
        payload.pop("registration_authority")
        payload.pop("registration_number")
    return payload


def test_self_service_enterprise_creation_review_and_isolation(monkeypatch) -> None:
    suffix = uuid4().hex
    accounts = {
        "creator-token": f"ss-creator-{suffix}",
        "other-token": f"ss-other-{suffix}",
        "operator-token": f"ss-operator-{suffix}",
    }
    monkeypatch.setattr("app.core.auth.verify_identity_token", _make_verify(accounts))
    engine = _engine()
    account_ids: list[str] = []
    enterprise_ids: list[str] = []
    try:
        with TestClient(create_app()) as client:
            creator = _login(client, "creator-token")
            other = _login(client, "other-token")
            operator = _login(client, "operator-token")
            account_ids = [creator["id"], other["id"], operator["id"]]
            _grant_role(engine, operator["id"], "platform_admin")

            creator_headers = {"Authorization": "Bearer creator-token"}
            other_headers = {"Authorization": "Bearer other-token"}
            operator_headers = {"Authorization": "Bearer operator-token"}

            organizations = client.get(
                "/api/v1/workbench/organizations", headers=creator_headers
            )
            assert organizations.status_code == 200
            assert organizations.json()["items"] == []

            enterprise_name = f"  自助创建企业  {suffix}  "
            identifier = f"9133SELF{suffix.upper()}"
            payload = _create_payload(enterprise_name, identifier)
            idem_key = f"create-{suffix}"
            created = client.post(
                "/api/v1/workbench/enterprises",
                headers={**creator_headers, "Idempotency-Key": idem_key},
                json=payload,
            )
            assert created.status_code == 201, created.text
            body = created.json()
            enterprise_id = body["enterprise_id"]
            enterprise_ids.append(enterprise_id)
            assert body["membership_role"] == "owner"
            assert body["review_status"] == "pending_review"
            assert body["review_status_label"] == "待平台审核"
            assert body["registration_status"] == "unknown"
            assert body["legal_name"] == " ".join(enterprise_name.split())
            assert body["idempotent_replay"] is False

            with engine.connect() as connection:
                enterprise_row = connection.execute(
                    text(
                        """
                        SELECT legal_name, record_status, registration_status
                        FROM enterprise WHERE id = CAST(:id AS uuid)
                        """
                    ),
                    {"id": enterprise_id},
                ).mappings().one()
                assert enterprise_row["record_status"] == "active"
                assert enterprise_row["registration_status"] == "unknown"
                registration_row = connection.execute(
                    text(
                        """
                        SELECT review_status, created_by_account_id::text AS created_by,
                               normalized_legal_name
                        FROM enterprise_registration
                        WHERE enterprise_id = CAST(:id AS uuid)
                        """
                    ),
                    {"id": enterprise_id},
                ).mappings().one()
                assert registration_row["review_status"] == "pending_review"
                assert registration_row["created_by"] == creator["id"]
                membership = connection.execute(
                    text(
                        """
                        SELECT membership_role, membership_status
                        FROM enterprise_membership
                        WHERE enterprise_id = CAST(:id AS uuid)
                          AND user_account_id = CAST(:account_id AS uuid)
                        """
                    ),
                    {"id": enterprise_id, "account_id": creator["id"]},
                ).mappings().one()
                assert dict(membership) == {
                    "membership_role": "owner",
                    "membership_status": "active",
                }
                event = connection.execute(
                    text(
                        """
                        SELECT action, new_role, new_status
                        FROM enterprise_membership_event
                        WHERE enterprise_id = CAST(:id AS uuid)
                          AND target_account_id = CAST(:account_id AS uuid)
                        """
                    ),
                    {"id": enterprise_id, "account_id": creator["id"]},
                ).mappings().one()
                assert dict(event) == {
                    "action": "created",
                    "new_role": "owner",
                    "new_status": "active",
                }
                audit = connection.execute(
                    text(
                        """
                        SELECT actor_type, outcome, metadata
                        FROM platform_audit_event
                        WHERE action = 'enterprise.self_registration.created'
                          AND resource_id = CAST(:id AS uuid)
                        """
                    ),
                    {"id": enterprise_id},
                ).mappings().one()
                assert audit["actor_type"] == "enterprise_user"
                assert audit["outcome"] == "success"

            orgs_after = client.get(
                "/api/v1/workbench/organizations", headers=creator_headers
            ).json()["items"]
            assert len(orgs_after) == 1
            assert orgs_after[0]["enterprise_id"] == enterprise_id
            assert orgs_after[0]["membership_role"] == "owner"
            assert orgs_after[0]["review_status"] == "pending_review"

            status = client.get(
                f"/api/v1/workbench/enterprise-registrations/{enterprise_id}",
                headers=creator_headers,
            )
            assert status.status_code == 200, status.text
            assert status.json()["review_status"] == "pending_review"
            assert status.json()["review_status_label"] == "待平台审核"
            assert (
                client.get(
                    f"/api/v1/workbench/enterprise-registrations/{enterprise_id}",
                    headers=other_headers,
                ).status_code
                == 403
            )

            # Pending enterprise can use internal workbench capabilities.
            assert (
                client.get(
                    "/api/v1/workbench/summary",
                    headers=creator_headers,
                    params={"enterprise_id": enterprise_id},
                ).status_code
                == 200
            )
            profile = client.get(
                "/api/v1/workbench/enterprise-profile",
                headers=creator_headers,
                params={"enterprise_id": enterprise_id},
            )
            assert profile.status_code == 200, profile.text
            updated_profile = client.put(
                "/api/v1/workbench/enterprise-profile",
                headers=creator_headers,
                json={
                    "enterprise_id": enterprise_id,
                    "legal_name": f"自助创建企业 {suffix}",
                    "country_code": "CN",
                    "registration_authority": "CN-SAMR",
                    "registration_number": identifier,
                    "registration_status": "unknown",
                    "registered_city": "Hangzhou",
                    "profile_description": "Internal self-maintained profile",
                    "business_types": ["manufacturer"],
                },
            )
            assert updated_profile.status_code == 200, updated_profile.text

            # Pending review limits external disclosure (platform directory).
            platform_visibility = client.put(
                "/api/v1/workbench/directory-profile",
                headers=creator_headers,
                json={
                    "enterprise_id": enterprise_id,
                    "visibility_scope": "platform",
                    "searchable_fields": ["name"],
                },
            )
            assert platform_visibility.status_code == 403, platform_visibility.text
            private_visibility = client.put(
                "/api/v1/workbench/directory-profile",
                headers=creator_headers,
                json={
                    "enterprise_id": enterprise_id,
                    "visibility_scope": "private",
                    "searchable_fields": ["name"],
                },
            )
            assert private_visibility.status_code == 200, private_visibility.text

            # Idempotent replay returns the original enterprise, no duplicates.
            replay = client.post(
                "/api/v1/workbench/enterprises",
                headers={**creator_headers, "Idempotency-Key": idem_key},
                json=payload,
            )
            assert replay.status_code == 200, replay.text
            assert replay.json()["enterprise_id"] == enterprise_id
            assert replay.json()["idempotent_replay"] is True
            with engine.connect() as connection:
                assert (
                    connection.execute(
                        text(
                            "SELECT count(*) FROM enterprise_registration "
                            "WHERE created_by_account_id = CAST(:id AS uuid)"
                        ),
                        {"id": creator["id"]},
                    ).scalar_one()
                    == 1
                )
                assert (
                    connection.execute(
                        text(
                            "SELECT count(*) FROM enterprise WHERE legal_name = :name"
                        ),
                        {"name": f"自助创建企业 {suffix}"},
                    ).scalar_one()
                    == 1
                )

            # Same key with different payload is rejected and audited.
            changed = _create_payload(f"另一个企业 {suffix}", f"9133CHG{suffix.upper()}")
            key_conflict = client.post(
                "/api/v1/workbench/enterprises",
                headers={**creator_headers, "Idempotency-Key": idem_key},
                json=changed,
            )
            assert key_conflict.status_code == 409, key_conflict.text
            assert key_conflict.json()["detail"]["code"] == "idempotency_key_conflict"

            # Duplicate name (case/whitespace-insensitive) is rejected and audited.
            duplicate = client.post(
                "/api/v1/workbench/enterprises",
                headers={**creator_headers, "Idempotency-Key": f"dup-{suffix}"},
                json=_create_payload(f"自助创建企业 {suffix}"),
            )
            assert duplicate.status_code == 409, duplicate.text
            assert duplicate.json()["detail"]["code"] == "enterprise_name_conflict"

            # Another account cannot claim an existing enterprise by name or
            # registration identifier; it gets no membership and is audited.
            other_name_attempt = client.post(
                "/api/v1/workbench/enterprises",
                headers={**other_headers, "Idempotency-Key": f"other-name-{suffix}"},
                json=_create_payload(f"自助创建企业 {suffix}"),
            )
            assert other_name_attempt.status_code == 409, other_name_attempt.text
            assert other_name_attempt.json()["detail"]["code"] == "enterprise_name_conflict"

            other_identifier_attempt = client.post(
                "/api/v1/workbench/enterprises",
                headers={**other_headers, "Idempotency-Key": f"other-id-{suffix}"},
                json=_create_payload(f"冒领企业 {suffix}", identifier),
            )
            assert other_identifier_attempt.status_code == 409, other_identifier_attempt.text
            assert (
                other_identifier_attempt.json()["detail"]["code"]
                == "registration_identifier_conflict"
            )
            assert (
                client.get(
                    "/api/v1/workbench/organizations", headers=other_headers
                ).json()["items"]
                == []
            )
            assert (
                client.get(
                    "/api/v1/workbench/summary",
                    headers=other_headers,
                    params={"enterprise_id": enterprise_id},
                ).status_code
                == 403
            )

            # Unauthorized direct invitation/join is refused.
            join_attempt = client.post(
                "/api/v1/workbench/members/invitations",
                headers=other_headers,
                json={
                    "enterprise_id": enterprise_id,
                    "email": other["email"],
                    "membership_role": "editor",
                },
            )
            assert join_attempt.status_code == 403, join_attempt.text

            with engine.connect() as connection:
                denied_audits = connection.execute(
                    text(
                        """
                        SELECT count(*) FROM platform_audit_event
                        WHERE action = 'enterprise.self_registration.rejected'
                          AND outcome = 'denied'
                          AND actor_account_id = CAST(:id AS uuid)
                        """
                    ),
                    {"id": other["id"]},
                ).scalar_one()
                assert denied_audits >= 2
                creator_denied = connection.execute(
                    text(
                        """
                        SELECT count(*) FROM platform_audit_event
                        WHERE action = 'enterprise.self_registration.rejected'
                          AND outcome = 'denied'
                          AND actor_account_id = CAST(:id AS uuid)
                        """
                    ),
                    {"id": creator["id"]},
                ).scalar_one()
                assert creator_denied >= 2

            # Operating the registration review: approve creator's enterprise.
            queue = client.get(
                "/api/v1/platform/admin/enterprise-registrations",
                headers=operator_headers,
                params={"review_status": "pending_review", "q": suffix},
            )
            assert queue.status_code == 200, queue.text
            queue_items = queue.json()["items"]
            registration = next(item for item in queue_items if item["enterprise_id"] == enterprise_id)
            registration_id = registration["id"]

            decided = client.post(
                f"/api/v1/platform/admin/enterprise-registrations/{registration_id}/decision",
                headers={**operator_headers, "X-Request-ID": f"approve-{suffix}"},
                json={"decision": "approve", "reason": "资料齐备，审核通过"},
            )
            assert decided.status_code == 200, decided.text
            assert decided.json()["review_status"] == "approved"

            # Review does not mislabel the enterprise as certified or verified.
            with engine.connect() as connection:
                row = connection.execute(
                    text(
                        """
                        SELECT e.registration_status,
                               (SELECT count(*) FROM supplier_admission sa
                                WHERE sa.enterprise_id = e.id) AS admissions
                        FROM enterprise e WHERE e.id = CAST(:id AS uuid)
                        """
                    ),
                    {"id": enterprise_id},
                ).mappings().one()
                assert row["registration_status"] == "unknown"
                assert row["admissions"] == 0
                audit = connection.execute(
                    text(
                        """
                        SELECT count(*) FROM platform_audit_event
                        WHERE action = 'enterprise.registration.approved'
                          AND resource_id = CAST(:id AS uuid)
                          AND outcome = 'success'
                        """
                    ),
                    {"id": registration_id},
                ).scalar_one()
                assert audit == 1

            approved_status = client.get(
                f"/api/v1/workbench/enterprise-registrations/{enterprise_id}",
                headers=creator_headers,
            ).json()
            assert approved_status["review_status"] == "approved"
            assert approved_status["review_status_label"] == "平台资料审核通过（非认证）"

            # Approved registration unlocks platform directory disclosure.
            platform_visibility_after = client.put(
                "/api/v1/workbench/directory-profile",
                headers=creator_headers,
                json={
                    "enterprise_id": enterprise_id,
                    "visibility_scope": "platform",
                    "searchable_fields": ["name"],
                },
            )
            assert platform_visibility_after.status_code == 200, platform_visibility_after.text

            # Re-deciding an already reviewed registration is a conflict.
            redeliberate = client.post(
                f"/api/v1/platform/admin/enterprise-registrations/{registration_id}/decision",
                headers=operator_headers,
                json={"decision": "reject", "reason": "Duplicate decision attempt"},
            )
            assert redeliberate.status_code == 409

            # Second account: reject path and rejected state keeps disclosure closed.
            second_created = client.post(
                "/api/v1/workbench/enterprises",
                headers={**other_headers, "Idempotency-Key": f"other-create-{suffix}"},
                json=_create_payload(f"待拒绝企业 {suffix}", f"9133REJ{suffix.upper()}"),
            )
            assert second_created.status_code == 201, second_created.text
            second_id = second_created.json()["enterprise_id"]
            enterprise_ids.append(second_id)
            second_registration_id = second_created.json()["registration_id"]
            rejected = client.post(
                f"/api/v1/platform/admin/enterprise-registrations/{second_registration_id}/decision",
                headers=operator_headers,
                json={"decision": "reject", "reason": "资料不完整"},
            )
            assert rejected.status_code == 200, rejected.text
            assert rejected.json()["review_status"] == "rejected"
            rejected_visibility = client.put(
                "/api/v1/workbench/directory-profile",
                headers=other_headers,
                json={
                    "enterprise_id": second_id,
                    "visibility_scope": "platform",
                    "searchable_fields": ["name"],
                },
            )
            assert rejected_visibility.status_code == 403

            # Non-operator account is denied the review APIs.
            assert (
                client.get(
                    "/api/v1/platform/admin/enterprise-registrations",
                    headers=creator_headers,
                ).status_code
                == 403
            )
    finally:
        _delete_enterprises(engine, enterprise_ids)
        _remove_accounts(engine, account_ids)
        engine.dispose()


def test_enterprise_creation_requires_verified_email_claim(monkeypatch) -> None:
    """Missing/false email_verified blocks enterprise creation but not login."""

    suffix = uuid4().hex
    identities = {
        "false-claim-token": VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=f"unverified-false-{suffix}",
            email=f"unverified-false-{suffix}@example.test",
            email_verified=False,
            display_name="Unverified False",
        ),
        "missing-claim-token": VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=f"unverified-missing-{suffix}",
            email=f"unverified-missing-{suffix}@example.test",
            email_verified=False,
            display_name="Unverified Missing",
        ),
        "no-email-token": VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=f"verified-without-email-{suffix}",
            email=None,
            email_verified=True,
            display_name="Verified Without Email",
        ),
    }
    monkeypatch.setattr(
        "app.core.auth.verify_identity_token",
        lambda token, _settings: identities[token],
    )
    engine = _engine()
    account_ids: list[str] = []
    enterprise_ids: list[str] = []
    names: list[str] = []
    try:
        with TestClient(create_app()) as client:
            for index, (token, identity) in enumerate(identities.items()):
                headers = {"Authorization": f"Bearer {token}"}
                # Login is allowed for unverified identities.
                me = client.get("/api/v1/auth/me", headers=headers)
                assert me.status_code == 200, me.text
                body = me.json()
                account_ids.append(body["id"])
                assert body["email"] is None, body
                assert body["email_verified"] is False, body
                assert body["account_status"] == "active", body

                enterprise_name = f"未验证邮箱企业 {suffix} {index}"
                names.append(enterprise_name)
                attempt = client.post(
                    "/api/v1/workbench/enterprises",
                    headers={**headers, "Idempotency-Key": f"unverified-{suffix}-{index}"},
                    json=_create_payload(enterprise_name, f"9133UNV{suffix.upper()}{index}"),
                )
                assert attempt.status_code == 403, attempt.text
                detail = attempt.json()["detail"]
                assert detail["code"] == "verified_email_required", detail
                assert "verified email" in detail["message"].lower(), detail
                assert "sms/phone verification is not supported" in detail["message"].lower(), detail

                organizations = client.get("/api/v1/workbench/organizations", headers=headers)
                assert organizations.status_code == 200, organizations.text
                assert organizations.json()["items"] == []

            with engine.connect() as connection:
                assert (
                    connection.execute(
                        text("SELECT count(*) FROM enterprise WHERE legal_name = ANY(:names)"),
                        {"names": names},
                    ).scalar_one()
                    == 0
                )
                assert (
                    connection.execute(
                        text(
                            "SELECT count(*) FROM enterprise_registration "
                            "WHERE created_by_account_id = ANY(CAST(:ids AS uuid[]))"
                        ),
                        {"ids": account_ids},
                    ).scalar_one()
                    == 0
                )
                assert (
                    connection.execute(
                        text(
                            "SELECT count(*) FROM enterprise_membership "
                            "WHERE user_account_id = ANY(CAST(:ids AS uuid[]))"
                        ),
                        {"ids": account_ids},
                    ).scalar_one()
                    == 0
                )
                assert (
                    connection.execute(
                        text(
                            "SELECT count(*) FROM enterprise_membership_event "
                            "WHERE target_account_id = ANY(CAST(:ids AS uuid[])) "
                            "OR actor_account_id = ANY(CAST(:ids AS uuid[]))"
                        ),
                        {"ids": account_ids},
                    ).scalar_one()
                    == 0
                )
                assert (
                    connection.execute(
                        text(
                            "SELECT count(*) FROM platform_audit_event "
                            "WHERE action = 'enterprise.self_registration.created' "
                            "AND actor_account_id = ANY(CAST(:ids AS uuid[]))"
                        ),
                        {"ids": account_ids},
                    ).scalar_one()
                    == 0
                )
    finally:
        with engine.begin() as connection:
            enterprise_ids = [
                row[0]
                for row in connection.execute(
                    text("SELECT id::text FROM enterprise WHERE legal_name = ANY(:names)"),
                    {"names": names},
                )
            ]
        _delete_enterprises(engine, enterprise_ids)
        _remove_accounts(engine, account_ids)
        engine.dispose()


def test_concurrent_duplicate_enterprise_creation_serializes(monkeypatch) -> None:
    suffix = uuid4().hex
    accounts = {
        "race-a-token": f"race-a-{suffix}",
        "race-b-token": f"race-b-{suffix}",
    }
    monkeypatch.setattr("app.core.auth.verify_identity_token", _make_verify(accounts))
    engine = _engine()
    account_ids: list[str] = []
    enterprise_ids: list[str] = []
    try:
        with TestClient(create_app()) as client:
            a = _login(client, "race-a-token")
            b = _login(client, "race-b-token")
            account_ids = [a["id"], b["id"]]

        async def race():
            from app.db.session import dispose_engine

            app = create_app()
            transport = httpx.ASGITransport(app=app)
            try:
                async with httpx.AsyncClient(
                    transport=transport, base_url="http://testserver"
                ) as async_client:
                    name = f"并发创建企业 {suffix}"
                    payload = _create_payload(name, f"9133RACE{suffix.upper()}")
                    responses = await asyncio.gather(
                        async_client.post(
                            "/api/v1/workbench/enterprises",
                            headers={
                                "Authorization": "Bearer race-a-token",
                                "Idempotency-Key": f"race-a-{suffix}",
                            },
                            json=payload,
                        ),
                        async_client.post(
                            "/api/v1/workbench/enterprises",
                            headers={
                                "Authorization": "Bearer race-b-token",
                                "Idempotency-Key": f"race-b-{suffix}",
                            },
                            json=payload,
                        ),
                    )
                    return responses
            finally:
                # The async engine is process-global; dispose its loop-bound
                # connections before asyncio.run closes this event loop.
                await dispose_engine()

        responses = asyncio.run(race())
        statuses = sorted(response.status_code for response in responses)
        assert statuses == [201, 409], [
            (response.status_code, response.text) for response in responses
        ]
        for response in responses:
            if response.status_code == 201:
                enterprise_ids.append(response.json()["enterprise_id"])
        with engine.connect() as connection:
            assert (
                connection.execute(
                    text(
                        "SELECT count(*) FROM enterprise_registration "
                        "WHERE normalized_legal_name = :name"
                    ),
                    {"name": f"并发创建企业 {suffix}".casefold()},
                ).scalar_one()
                == 1
            )
            assert (
                connection.execute(
                    text(
                        "SELECT count(*) FROM platform_audit_event "
                        "WHERE action = 'enterprise.self_registration.rejected' "
                        "AND outcome = 'denied' "
                        "AND metadata->>'legal_name' = :name"
                    ),
                    {"name": f"并发创建企业 {suffix}"},
                ).scalar_one()
                == 1
            )
    finally:
        _delete_enterprises(engine, enterprise_ids)
        _remove_accounts(engine, account_ids)
        engine.dispose()


def test_enterprise_ownership_claims_are_controlled_and_audited(monkeypatch) -> None:
    suffix = uuid4().hex
    accounts = {
        "owner-token": f"claim-owner-{suffix}",
        "claimant-token": f"claim-ant-{suffix}",
        "other-token": f"claim-other-{suffix}",
        "operator-token": f"claim-operator-{suffix}",
    }
    monkeypatch.setattr("app.core.auth.verify_identity_token", _make_verify(accounts))
    engine = _engine()
    account_ids: list[str] = []
    enterprise_ids: list[str] = []
    try:
        with TestClient(create_app()) as client:
            owner = _login(client, "owner-token")
            claimant = _login(client, "claimant-token")
            other = _login(client, "other-token")
            operator = _login(client, "operator-token")
            account_ids = [owner["id"], claimant["id"], other["id"], operator["id"]]
            _grant_role(engine, operator["id"], "platform_admin")

            owner_headers = {"Authorization": "Bearer owner-token"}
            claimant_headers = {"Authorization": "Bearer claimant-token"}
            other_headers = {"Authorization": "Bearer other-token"}
            operator_headers = {"Authorization": "Bearer operator-token"}

            with engine.begin() as connection:
                enterprise_id = connection.execute(
                    text(
                        "INSERT INTO enterprise (legal_name, country_code) "
                        "VALUES (:name, 'CN') RETURNING id::text"
                    ),
                    {"name": f"Claim Target Enterprise {suffix}"},
                ).scalar_one()
                enterprise_ids.append(enterprise_id)
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES (CAST(:account_id AS uuid), CAST(:enterprise_id AS uuid),
                                'owner', 'active', now())
                        """
                    ),
                    {"account_id": owner["id"], "enterprise_id": enterprise_id},
                )

            claim = client.post(
                "/api/v1/workbench/enterprise-claims",
                headers=claimant_headers,
                json={
                    "enterprise_id": enterprise_id,
                    "requested_role": "owner",
                    "justification": "I am authorised to claim this existing enterprise",
                },
            )
            assert claim.status_code == 201, claim.text
            claim_id = claim.json()["claim_id"]
            assert claim.json()["status"] == "submitted"

            # Request creates no membership or access.
            assert (
                client.get(
                    "/api/v1/workbench/organizations", headers=claimant_headers
                ).json()["items"]
                == []
            )
            assert (
                client.get(
                    "/api/v1/workbench/summary",
                    headers=claimant_headers,
                    params={"enterprise_id": enterprise_id},
                ).status_code
                == 403
            )

            # Duplicate pending claim and already-member claim are rejected.
            duplicate = client.post(
                "/api/v1/workbench/enterprise-claims",
                headers=claimant_headers,
                json={
                    "enterprise_id": enterprise_id,
                    "requested_role": "editor",
                    "justification": "Second pending claim for the same enterprise",
                },
            )
            assert duplicate.status_code == 409, duplicate.text
            owner_claim = client.post(
                "/api/v1/workbench/enterprise-claims",
                headers=owner_headers,
                json={
                    "enterprise_id": enterprise_id,
                    "requested_role": "owner",
                    "justification": "Existing owner should not be able to submit claim",
                },
            )
            assert owner_claim.status_code == 409, owner_claim.text

            mine = client.get(
                "/api/v1/workbench/enterprise-claims/mine", headers=claimant_headers
            )
            assert mine.status_code == 200
            assert mine.json()["items"][0]["claim_id"] == claim_id

            with engine.connect() as connection:
                audit = connection.execute(
                    text(
                        """
                        SELECT actor_type, outcome FROM platform_audit_event
                        WHERE action = 'enterprise.claim.requested'
                          AND outcome = 'success'
                          AND resource_id = CAST(:id AS uuid)
                        """
                    ),
                    {"id": claim_id},
                ).mappings().one()
                assert audit["actor_type"] == "enterprise_user"
                denied_count = connection.execute(
                    text(
                        """
                        SELECT count(*) FROM platform_audit_event
                        WHERE action = 'enterprise.claim.requested'
                          AND outcome = 'denied'
                        """
                    )
                ).scalar_one()
                assert denied_count >= 2

            queue = client.get(
                "/api/v1/platform/admin/enterprise-claims",
                headers=operator_headers,
                params={"q": f"Claim Target Enterprise {suffix}"},
            )
            assert queue.status_code == 200, queue.text
            assert queue.json()["items"][0]["id"] == claim_id

            rejected = client.post(
                f"/api/v1/platform/admin/enterprise-claims/{claim_id}/decision",
                headers=operator_headers,
                json={"decision": "reject", "reason": "证明材料不足"},
            )
            assert rejected.status_code == 200, rejected.text
            assert rejected.json()["status"] == "rejected"
            assert (
                client.get(
                    "/api/v1/workbench/organizations", headers=claimant_headers
                ).json()["items"]
                == []
            )

            # Resubmit and approve as owner: membership + ownership audit.
            resubmitted = client.post(
                "/api/v1/workbench/enterprise-claims",
                headers=claimant_headers,
                json={
                    "enterprise_id": enterprise_id,
                    "requested_role": "owner",
                    "justification": "Additional authorization evidence provided for review",
                },
            )
            assert resubmitted.status_code == 201, resubmitted.text
            claim2 = resubmitted.json()["claim_id"]
            approved = client.post(
                f"/api/v1/platform/admin/enterprise-claims/{claim2}/decision",
                headers=operator_headers,
                json={"decision": "approve", "reason": "授权材料核验通过"},
            )
            assert approved.status_code == 200, approved.text
            assert approved.json()["status"] == "approved"

            with engine.connect() as connection:
                role = connection.execute(
                    text(
                        """
                        SELECT membership_role, membership_status
                        FROM enterprise_membership
                        WHERE enterprise_id = CAST(:enterprise_id AS uuid)
                          AND user_account_id = CAST(:account_id AS uuid)
                        """
                    ),
                    {"enterprise_id": enterprise_id, "account_id": claimant["id"]},
                ).mappings().one()
                assert dict(role) == {
                    "membership_role": "owner",
                    "membership_status": "active",
                }
                event = connection.execute(
                    text(
                        """
                        SELECT action, new_role, new_status, actor_account_id::text
                        FROM enterprise_membership_event
                        WHERE enterprise_id = CAST(:enterprise_id AS uuid)
                          AND target_account_id = CAST(:account_id AS uuid)
                        """
                    ),
                    {"enterprise_id": enterprise_id, "account_id": claimant["id"]},
                ).mappings().one()
                assert event["action"] == "created"
                assert event["new_role"] == "owner"
                assert event["new_status"] == "active"
                assert event["actor_account_id"] == operator["id"]
                ownership_audit = connection.execute(
                    text(
                        """
                        SELECT count(*) FROM platform_audit_event
                        WHERE action = 'enterprise.ownership.changed'
                          AND outcome = 'success'
                          AND resource_id = CAST(:id AS uuid)
                          AND metadata->>'new_owner_account_id' = :claimant
                        """
                    ),
                    {"id": enterprise_id, "claimant": claimant["id"]},
                ).scalar_one()
                assert ownership_audit == 1
            assert (
                client.get(
                    "/api/v1/workbench/summary",
                    headers=claimant_headers,
                    params={"enterprise_id": enterprise_id},
                ).status_code
                == 200
            )

            # Approving a claim for an archived enterprise is refused.
            other_claim = client.post(
                "/api/v1/workbench/enterprise-claims",
                headers=other_headers,
                json={
                    "enterprise_id": enterprise_id,
                    "requested_role": "editor",
                    "justification": "Join request that must be blocked after archiving",
                },
            )
            assert other_claim.status_code == 201, other_claim.text
            other_claim_id = other_claim.json()["claim_id"]
            archived = client.post(
                f"/api/v1/platform/admin/enterprises/{enterprise_id}/status",
                headers=operator_headers,
                json={"record_status": "archived", "reason": "Archive before claim decision"},
            )
            assert archived.status_code == 200, archived.text
            blocked_decision = client.post(
                f"/api/v1/platform/admin/enterprise-claims/{other_claim_id}/decision",
                headers=operator_headers,
                json={"decision": "approve", "reason": "Should be blocked"},
            )
            assert blocked_decision.status_code == 409, blocked_decision.text
            with engine.connect() as connection:
                other_membership = connection.execute(
                    text(
                        """
                        SELECT count(*) FROM enterprise_membership
                        WHERE enterprise_id = CAST(:enterprise_id AS uuid)
                          AND user_account_id = CAST(:account_id AS uuid)
                          AND membership_status = 'active'
                        """
                    ),
                    {"enterprise_id": enterprise_id, "account_id": other["id"]},
                ).scalar_one()
                assert other_membership == 0
    finally:
        _delete_enterprises(engine, enterprise_ids)
        _remove_accounts(engine, account_ids)
        engine.dispose()


def test_integrated_migration_graph_and_platform_permissions() -> None:
    settings = get_settings()
    backend_root = Path(__file__).resolve().parents[1]
    environment = {**os.environ, "DATABASE_URL": settings.database_url}
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "heads"],
        cwd=backend_root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    heads = [line for line in result.stdout.splitlines() if "(head)" in line]
    assert len(heads) == 1, result.stdout
    assert heads[0].startswith("0031_enterprise_upload_lifecycle")
    assert "0029_platform_auth_merge_heads" not in heads[0]
    assert "0014_platform_admin_console" not in heads[0]

    engine = _engine()
    try:
        with engine.connect() as connection:
            versions = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalars().all()
            assert list(versions) == ["0031_enterprise_upload_lifecycle"]
            tables = connection.execute(
                text(
                    """
                    SELECT count(*) FROM information_schema.tables
                    WHERE table_schema = 'public'
                      AND table_name IN
                          ('enterprise_registration', 'enterprise_ownership_claim')
                    """
                )
            ).scalar_one()
            assert tables == 2
            permissions = set(
                connection.execute(
                    text(
                        """
                        SELECT p.permission_code
                        FROM platform_role_permission rp
                        JOIN platform_role r ON r.id = rp.role_id
                        JOIN platform_permission p ON p.id = rp.permission_id
                        WHERE r.role_code = 'platform_admin'
                        """
                    )
                ).scalars().all()
            )
            assert {
                "platform_admin.read",
                "platform_admin.manage",
                "platform_audit.read",
                "platform_access.offboard",
                "supplier_application.read",
                "supplier_application.review",
                "supplier_application.request_supplement",
                "supplier_application.decide",
            } <= permissions
            assert "platform_access.manage" not in permissions
            role_exists = connection.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nomi_runtime')"
                )
            ).scalar_one()
            # The runtime role exists only in deployment/test provisioning;
            # when present, it must not be able to mutate the audit table.
            if role_exists:
                audit_grants = connection.execute(
                    text(
                        """
                        SELECT has_table_privilege('nomi_runtime', 'platform_audit_event', 'UPDATE')
                            OR has_table_privilege('nomi_runtime', 'platform_audit_event', 'DELETE')
                        """
                    )
                ).scalar_one()
                assert audit_grants is False
    finally:
        engine.dispose()

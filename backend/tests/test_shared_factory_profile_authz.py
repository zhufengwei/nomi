"""Shared-factory global profile and facility authorization tests."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app

NON_OWNER_RELATIONS = ["partner", "other", "operator", "authorized_manager"]


@pytest.fixture(params=NON_OWNER_RELATIONS)
def shared_env(request, monkeypatch):
    relation_type = request.param
    suffix = uuid4().hex
    subjects = {
        "owner-token": f"shared-owner-{suffix}",
        "admin-token": f"shared-admin-{suffix}",
        "viewer-token": f"shared-viewer-{suffix}",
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
    created = {"enterprises": [], "factories": [], "facilities": []}
    try:
        with TestClient(create_app()) as client:
            accounts = {}
            for token in subjects:
                response = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert response.status_code == 200, response.text
                accounts[token] = response.json()["id"]

            with engine.begin() as connection:
                owner_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Shared Factory Owner', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                partner_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Shared Factory Partner', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                created["enterprises"].extend([owner_enterprise, partner_enterprise])
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:owner_id AS uuid), :owner_enterprise, 'owner', 'active', now()),
                            (CAST(:admin_id AS uuid), :partner_enterprise, 'owner', 'active', now()),
                            (CAST(:viewer_id AS uuid), :partner_enterprise, 'viewer', 'active', now())
                        """
                    ),
                    {
                        "owner_id": accounts["owner-token"],
                        "admin_id": accounts["admin-token"],
                        "viewer_id": accounts["viewer-token"],
                        "owner_enterprise": owner_enterprise,
                        "partner_enterprise": partner_enterprise,
                    },
                )
                factory_id = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Shared Factory')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                created["factories"].append(factory_id)
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type,
                             relation_status)
                        VALUES
                            (:owner_enterprise, :factory_id, 'owner', 'active'),
                            (:partner_enterprise, :factory_id, :relation_type, 'active')
                        """
                    ),
                    {
                        "owner_enterprise": owner_enterprise,
                        "partner_enterprise": partner_enterprise,
                        "factory_id": factory_id,
                        "relation_type": relation_type,
                    },
                )
                facility_id = connection.execute(
                    text(
                        """
                        INSERT INTO facility
                            (facility_name, facility_kind, country_code, city,
                             address_line, production_status)
                        VALUES
                            ('Shared Facility', 'factory', 'CN', 'Ningbo',
                             'No. 1 Shared Road', 'operating')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                created["facilities"].append(facility_id)
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile_facility
                            (factory_profile_id, facility_id, relation_type)
                        VALUES (:factory_id, :facility_id, 'production_site')
                        """
                    ),
                    {"factory_id": factory_id, "facility_id": facility_id},
                )

            yield {
                "client": client,
                "relation_type": relation_type,
                "owner_headers": {"Authorization": "Bearer owner-token"},
                "admin_headers": {"Authorization": "Bearer admin-token"},
                "viewer_headers": {"Authorization": "Bearer viewer-token"},
                "owner_enterprise": owner_enterprise,
                "partner_enterprise": partner_enterprise,
                "factory_id": factory_id,
                "facility_id": facility_id,
            }
    finally:
        with engine.begin() as connection:
            factory_ids = [str(item) for item in created["factories"]]
            enterprise_ids = [str(item) for item in created["enterprises"]]
            facility_ids = [str(item) for item in created["facilities"]]
            if factory_ids:
                connection.execute(
                    text(
                        "DELETE FROM factory_profile_facility "
                        "WHERE factory_profile_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": factory_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM enterprise_factory_relation "
                        "WHERE factory_profile_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": factory_ids},
                )
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": factory_ids},
                )
            if facility_ids:
                connection.execute(
                    text("DELETE FROM facility WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": facility_ids},
                )
            if enterprise_ids:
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


def _profile_payload(enterprise_id, name: str = "Renamed By Writer") -> dict:
    return {
        "enterprise_id": str(enterprise_id),
        "profile_name": name,
        "profile_description": "Shared factory edit attempt",
        "profile_status": "under_review",
    }


def _facility_payload(enterprise_id, name: str = "Renamed By Writer") -> dict:
    return {
        "enterprise_id": str(enterprise_id),
        "facility_name": name,
        "facility_kind": "mixed",
        "country_code": "CN",
        "city": "Ningbo",
        "address_line": "No. 2 Rewritten Road",
        "production_status": "operating",
    }


def test_non_owner_writer_cannot_edit_or_archive_shared_profile(shared_env) -> None:
    env = shared_env
    client = env["client"]
    factory_id = env["factory_id"]

    blocked_update = client.put(
        f"/api/v1/workbench/factories/{factory_id}",
        json=_profile_payload(env["partner_enterprise"], "Hijacked Factory"),
        headers=env["admin_headers"],
    )
    assert blocked_update.status_code == 403, blocked_update.text
    assert "owner enterprise relation" in blocked_update.json()["detail"]

    blocked_archive = client.post(
        f"/api/v1/workbench/factories/{factory_id}/archive",
        json={"enterprise_id": str(env["partner_enterprise"])},
        headers=env["admin_headers"],
    )
    assert blocked_archive.status_code == 403, blocked_archive.text

    owner_view = client.get(
        f"/api/v1/workbench/factories/{factory_id}",
        params={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["owner_headers"],
    )
    assert owner_view.status_code == 200, owner_view.text
    assert owner_view.json()["profile_name"] == "Shared Factory"
    assert owner_view.json()["profile_status"] == "active"


def test_owner_writer_can_edit_and_archive_shared_profile(shared_env) -> None:
    env = shared_env
    client = env["client"]
    factory_id = env["factory_id"]

    updated = client.put(
        f"/api/v1/workbench/factories/{factory_id}",
        json=_profile_payload(env["owner_enterprise"], "Owner Renamed Factory"),
        headers=env["owner_headers"],
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["profile_name"] == "Owner Renamed Factory"

    archived = client.post(
        f"/api/v1/workbench/factories/{factory_id}/archive",
        json={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["owner_headers"],
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["profile_status"] == "archived"


def test_non_owner_writer_cannot_modify_shared_facility(shared_env) -> None:
    env = shared_env
    client = env["client"]
    factory_id = env["factory_id"]
    facility_id = env["facility_id"]

    blocked_update = client.put(
        f"/api/v1/workbench/factories/{factory_id}/facilities/{facility_id}",
        json=_facility_payload(env["partner_enterprise"], "Hijacked Facility"),
        headers=env["admin_headers"],
    )
    assert blocked_update.status_code == 403, blocked_update.text

    blocked_archive = client.post(
        f"/api/v1/workbench/factories/{factory_id}/facilities/{facility_id}/archive",
        json={"enterprise_id": str(env["partner_enterprise"])},
        headers=env["admin_headers"],
    )
    assert blocked_archive.status_code == 403, blocked_archive.text

    owner_view = client.get(
        f"/api/v1/workbench/factories/{factory_id}",
        params={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["owner_headers"],
    )
    assert owner_view.status_code == 200, owner_view.text
    assert [item["facility_name"] for item in owner_view.json()["facilities"]] == [
        "Shared Facility"
    ]

    owner_update = client.put(
        f"/api/v1/workbench/factories/{factory_id}/facilities/{facility_id}",
        json=_facility_payload(env["owner_enterprise"], "Owner Facility"),
        headers=env["owner_headers"],
    )
    assert owner_update.status_code == 200, owner_update.text
    assert owner_update.json()["facility_name"] == "Owner Facility"


def test_viewer_cannot_edit_shared_profile_or_facility(shared_env) -> None:
    env = shared_env
    client = env["client"]
    factory_id = env["factory_id"]
    facility_id = env["facility_id"]

    profile_write = client.put(
        f"/api/v1/workbench/factories/{factory_id}",
        json=_profile_payload(env["partner_enterprise"]),
        headers=env["viewer_headers"],
    )
    assert profile_write.status_code == 403, profile_write.text

    facility_write = client.put(
        f"/api/v1/workbench/factories/{factory_id}/facilities/{facility_id}",
        json=_facility_payload(env["partner_enterprise"]),
        headers=env["viewer_headers"],
    )
    assert facility_write.status_code == 403, facility_write.text

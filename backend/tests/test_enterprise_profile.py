"""Integration tests for enterprise profile, factory profile and facility editing."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


@pytest.fixture
def enterprise_env(monkeypatch):
    suffix = uuid4().hex
    subjects = {
        "owner-token": f"enterprise-owner-{suffix}",
        "viewer-token": f"enterprise-viewer-{suffix}",
        "outsider-token": f"enterprise-outsider-{suffix}",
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
    created = {"enterprises": [], "factories": [], "facilities": [], "products": []}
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
                        VALUES ('Enterprise Profile Owner', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                outsider_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Enterprise Profile Outsider', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                created["enterprises"].extend([owner_enterprise, outsider_enterprise])
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:owner_id AS uuid), :owner_enterprise, 'owner', 'active', now()),
                            (CAST(:viewer_id AS uuid), :owner_enterprise, 'viewer', 'active', now()),
                            (CAST(:outsider_id AS uuid), :outsider_enterprise, 'owner', 'active', now())
                        """
                    ),
                    {
                        "owner_id": accounts["owner-token"],
                        "viewer_id": accounts["viewer-token"],
                        "outsider_id": accounts["outsider-token"],
                        "owner_enterprise": owner_enterprise,
                        "outsider_enterprise": outsider_enterprise,
                    },
                )

                def factory(name: str, enterprise_id) -> tuple[UUID, UUID]:
                    factory_id = connection.execute(
                        text(
                            """
                            INSERT INTO factory_profile (profile_name)
                            VALUES (:name)
                            RETURNING id
                            """
                        ),
                        {"name": name},
                    ).scalar_one()
                    created["factories"].append(factory_id)
                    relation_id = connection.execute(
                        text(
                            """
                            INSERT INTO enterprise_factory_relation
                                (enterprise_id, factory_profile_id, relation_type,
                                 relation_status)
                            VALUES (:enterprise_id, :factory_id, 'owner', 'active')
                            RETURNING id
                            """
                        ),
                        {"enterprise_id": enterprise_id, "factory_id": factory_id},
                    ).scalar_one()
                    return factory_id, relation_id

                archive_factory, _archive_relation = factory(
                    "Archive Ready Factory", owner_enterprise
                )
                blocked_factory, blocked_relation = factory(
                    "Blocked Factory", owner_enterprise
                )
                outsider_factory, _ = factory(
                    "Outsider Factory", outsider_enterprise
                )

                facility_id = connection.execute(
                    text(
                        """
                        INSERT INTO facility
                            (facility_name, facility_kind, country_code, city,
                             address_line, production_status)
                        VALUES
                            ('Original Facility', 'factory', 'CN', 'Dongguan',
                             'No. 1 Road', 'operating')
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
                    {"factory_id": archive_factory, "facility_id": facility_id},
                )

                blocked_product = connection.execute(
                    text(
                        """
                        INSERT INTO product (enterprise_id, product_name)
                        VALUES (:enterprise_id, 'Linked Product')
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": owner_enterprise},
                ).scalar_one()
                created["products"].append(blocked_product)
                connection.execute(
                    text(
                        """
                        INSERT INTO product_factory_relation
                            (product_id, factory_profile_id, production_relation_type,
                             enterprise_id, enterprise_factory_relation_id)
                        VALUES
                            (:product_id, :factory_id, 'self_manufactured',
                             :enterprise_id, :relation_id)
                        """
                    ),
                    {
                        "product_id": blocked_product,
                        "factory_id": blocked_factory,
                        "enterprise_id": owner_enterprise,
                        "relation_id": blocked_relation,
                    },
                )

            yield {
                "client": client,
                "owner_headers": {"Authorization": "Bearer owner-token"},
                "viewer_headers": {"Authorization": "Bearer viewer-token"},
                "outsider_headers": {"Authorization": "Bearer outsider-token"},
                "owner_enterprise": owner_enterprise,
                "outsider_enterprise": outsider_enterprise,
                "archive_factory": archive_factory,
                "blocked_factory": blocked_factory,
                "outsider_factory": outsider_factory,
                "facility_id": facility_id,
            }
    finally:
        with engine.begin() as connection:
            product_ids = [str(item) for item in created["products"]]
            factory_ids = [str(item) for item in created["factories"]]
            enterprise_ids = [str(item) for item in created["enterprises"]]
            facility_ids = [str(item) for item in created["facilities"]]
            if product_ids:
                connection.execute(
                    text(
                        "DELETE FROM product_factory_relation "
                        "WHERE product_id = ANY(CAST(:ids AS uuid[]))"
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
                    text(
                        "DELETE FROM factory_profile "
                        "WHERE id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": factory_ids},
                )
            if facility_ids:
                connection.execute(
                    text(
                        "DELETE FROM facility WHERE id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": facility_ids},
                )
            if enterprise_ids:
                connection.execute(
                    text(
                        "DELETE FROM enterprise_business_type "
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


def test_enterprise_profile_round_trip_and_roles(enterprise_env) -> None:
    env = enterprise_env
    client = env["client"]
    params = {"enterprise_id": str(env["owner_enterprise"])}

    initial = client.get(
        "/api/v1/workbench/enterprise-profile",
        params=params,
        headers=env["owner_headers"],
    )
    assert initial.status_code == 200, initial.text
    original_updated_at = initial.json()["updated_at"]
    assert initial.json()["legal_name"] == "Enterprise Profile Owner"

    updated = client.put(
        "/api/v1/workbench/enterprise-profile",
        json={
            "enterprise_id": str(env["owner_enterprise"]),
            "legal_name": "Updated Profile Enterprise",
            "country_code": "cn",
            "registration_authority": "SAMR",
            "registration_number": "91440000TEST0001",
            "legal_form": "有限责任公司",
            "registration_status": "active",
            "registered_city": "东莞",
            "profile_description": "Updated by integration test",
            "business_types": ["manufacturer", "trader"],
        },
        headers=env["owner_headers"],
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["legal_name"] == "Updated Profile Enterprise"
    assert body["country_code"] == "CN"
    assert body["business_types"] == ["manufacturer", "trader"]

    stale = client.put(
        "/api/v1/workbench/enterprise-profile",
        json={
            "enterprise_id": str(env["owner_enterprise"]),
            "legal_name": "Stale Write",
            "country_code": "CN",
            "expected_updated_at": original_updated_at,
        },
        headers=env["owner_headers"],
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["detail"]["code"] == "enterprise_profile_conflict"

    pair_violation = client.put(
        "/api/v1/workbench/enterprise-profile",
        json={
            "enterprise_id": str(env["owner_enterprise"]),
            "legal_name": "Pair Violation",
            "country_code": "CN",
            "registration_authority": "SAMR",
        },
        headers=env["owner_headers"],
    )
    assert pair_violation.status_code == 422

    viewer_write = client.put(
        "/api/v1/workbench/enterprise-profile",
        json={
            "enterprise_id": str(env["owner_enterprise"]),
            "legal_name": "Viewer Write",
            "country_code": "CN",
        },
        headers=env["viewer_headers"],
    )
    assert viewer_write.status_code == 403

    cross_tenant = client.get(
        "/api/v1/workbench/enterprise-profile",
        params=params,
        headers=env["outsider_headers"],
    )
    assert cross_tenant.status_code == 403


def test_factory_profile_update_and_archive(enterprise_env) -> None:
    env = enterprise_env
    client = env["client"]
    factory_id = env["archive_factory"]
    payload = {
        "enterprise_id": str(env["owner_enterprise"]),
        "profile_name": "Renamed Factory",
        "profile_description": "Updated profile",
        "profile_status": "under_review",
    }

    updated = client.put(
        f"/api/v1/workbench/factories/{factory_id}",
        json=payload,
        headers=env["owner_headers"],
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["profile_name"] == "Renamed Factory"
    assert updated.json()["profile_status"] == "under_review"

    viewer_write = client.put(
        f"/api/v1/workbench/factories/{factory_id}",
        json=payload,
        headers=env["viewer_headers"],
    )
    assert viewer_write.status_code == 403

    outsider_write = client.put(
        f"/api/v1/workbench/factories/{factory_id}",
        json={**payload, "enterprise_id": str(env["outsider_enterprise"])},
        headers=env["outsider_headers"],
    )
    assert outsider_write.status_code == 404

    archived = client.post(
        f"/api/v1/workbench/factories/{factory_id}/archive",
        json={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["owner_headers"],
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["profile_status"] == "archived"

    again = client.post(
        f"/api/v1/workbench/factories/{factory_id}/archive",
        json={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["owner_headers"],
    )
    assert again.status_code == 409

    edit_archived = client.put(
        f"/api/v1/workbench/factories/{factory_id}",
        json=payload,
        headers=env["owner_headers"],
    )
    assert edit_archived.status_code == 409

    listed = client.get(
        "/api/v1/workbench/factories",
        params={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["owner_headers"],
    )
    assert listed.status_code == 200
    assert str(factory_id) not in {item["factory_id"] for item in listed.json()["items"]}


def test_factory_archive_blocked_by_active_product(enterprise_env) -> None:
    env = enterprise_env
    response = env["client"].post(
        f"/api/v1/workbench/factories/{env['blocked_factory']}/archive",
        json={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["owner_headers"],
    )
    assert response.status_code == 409, response.text
    assert "product relations" in response.text


def test_facility_update_and_archive(enterprise_env) -> None:
    env = enterprise_env
    client = env["client"]
    factory_id = env["archive_factory"]
    facility_id = env["facility_id"]
    payload = {
        "enterprise_id": str(env["owner_enterprise"]),
        "facility_name": "Renamed Facility",
        "facility_kind": "mixed",
        "country_code": "CN",
        "admin_area_1": "广东省",
        "city": "深圳市",
        "address_line": "No. 88 New Road",
        "postal_code": "518000",
        "production_status": "operating",
        "notes": "Updated facility",
    }

    updated = client.put(
        f"/api/v1/workbench/factories/{factory_id}/facilities/{facility_id}",
        json=payload,
        headers=env["owner_headers"],
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["facility_name"] == "Renamed Facility"
    assert updated.json()["city"] == "深圳市"

    invalid_country = client.put(
        f"/api/v1/workbench/factories/{factory_id}/facilities/{facility_id}",
        json={**payload, "country_code": "CHN"},
        headers=env["owner_headers"],
    )
    assert invalid_country.status_code == 422

    wrong_factory = client.put(
        f"/api/v1/workbench/factories/{env['outsider_factory']}/facilities/{facility_id}",
        json=payload,
        headers=env["owner_headers"],
    )
    assert wrong_factory.status_code == 404

    archived = client.post(
        f"/api/v1/workbench/factories/{factory_id}/facilities/{facility_id}/archive",
        json={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["owner_headers"],
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["record_status"] == "archived"

    edit_archived = client.put(
        f"/api/v1/workbench/factories/{factory_id}/facilities/{facility_id}",
        json=payload,
        headers=env["owner_headers"],
    )
    assert edit_archived.status_code == 404

    detail = client.get(
        f"/api/v1/workbench/factories/{factory_id}",
        params={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["owner_headers"],
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["facilities"] == []

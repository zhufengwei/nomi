from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_factory_profile_equipment_and_declared_capacity(monkeypatch) -> None:
    suffix = uuid4()
    subjects = {
        "factory-token": f"factory-owner-{suffix}",
        "outsider-token": f"factory-outsider-{suffix}",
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
    factory_id = None
    facility_id = None

    try:
        with TestClient(create_app()) as client:
            owner = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer factory-token"},
            )
            outsider = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer outsider-token"},
            )
            assert owner.status_code == 200
            assert outsider.status_code == 200

            with engine.begin() as connection:
                owner_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Factory Workbench Owner', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                outsider_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Factory Workbench Outsider', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_ids.extend([str(owner_enterprise), str(outsider_enterprise)])
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:owner_id AS uuid), :owner_enterprise, 'owner', 'active', now()),
                            (CAST(:outsider_id AS uuid), :outsider_enterprise, 'owner', 'active', now())
                        """
                    ),
                    {
                        "owner_id": owner.json()["id"],
                        "owner_enterprise": owner_enterprise,
                        "outsider_id": outsider.json()["id"],
                        "outsider_enterprise": outsider_enterprise,
                    },
                )

            owner_headers = {"Authorization": "Bearer factory-token"}
            outsider_headers = {"Authorization": "Bearer outsider-token"}
            created = client.post(
                "/api/v1/workbench/factories",
                headers=owner_headers,
                json={
                    "enterprise_id": str(owner_enterprise),
                    "profile_name": "Huzhou Precision Factory",
                    "profile_description": "Precision machining production site",
                    "relation_type": "owner",
                    "facility_name": "Main Production Site",
                    "facility_kind": "factory",
                    "country_code": "CN",
                    "admin_area_1": "Zhejiang",
                    "city": "Huzhou",
                    "address_line": "Industrial Park Road 1",
                    "production_status": "operating",
                },
            )
            assert created.status_code == 201, created.text
            factory_id = created.json()["factory_id"]
            facility_id = created.json()["facility_id"]

            listed = client.get(
                "/api/v1/workbench/factories",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert listed.status_code == 200
            assert listed.json()["items"][0]["profile_name"] == "Huzhou Precision Factory"
            assert listed.json()["items"][0]["facilities"][0]["city"] == "Huzhou"

            equipment = client.post(
                f"/api/v1/workbench/factories/{factory_id}/equipment",
                headers=owner_headers,
                json={
                    "enterprise_id": str(owner_enterprise),
                    "facility_id": facility_id,
                    "equipment_category": "CNC machining",
                    "equipment_name": "CNC Lathe",
                    "brand": "Example Brand",
                    "model": "CL-200",
                    "quantity": 3,
                    "equipment_source": "owned",
                    "equipment_status": "in_use",
                },
            )
            assert equipment.status_code == 201, equipment.text
            assert equipment.json()["brand"] == "Example Brand"
            assert equipment.json()["model"] == "CL-200"

            equipment_list = client.get(
                f"/api/v1/workbench/factories/{factory_id}/equipment",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert equipment_list.status_code == 200
            assert len(equipment_list.json()["items"]) == 1

            capacity = client.post(
                f"/api/v1/workbench/factories/{factory_id}/capacity",
                headers=owner_headers,
                json={
                    "enterprise_id": str(owner_enterprise),
                    "capacity_type": "normal",
                    "quantity": 50000,
                    "quantity_unit": "pieces",
                    "period_type": "month",
                    "statistic_date": "2026-12-01",
                },
            )
            assert capacity.status_code == 201, capacity.text
            assert str(capacity.json()["quantity"]) == "50000.0000"

            capacity_list = client.get(
                f"/api/v1/workbench/factories/{factory_id}/capacity",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert capacity_list.status_code == 200
            assert len(capacity_list.json()["items"]) == 1

            outsider_access = client.get(
                f"/api/v1/workbench/factories/{factory_id}",
                params={"enterprise_id": str(outsider_enterprise)},
                headers=outsider_headers,
            )
            assert outsider_access.status_code == 404
    finally:
        with engine.begin() as connection:
            if factory_id:
                connection.execute(
                    text("DELETE FROM factory_capacity_record WHERE factory_profile_id = CAST(:id AS uuid)"),
                    {"id": factory_id},
                )
                connection.execute(
                    text("DELETE FROM factory_equipment_profile WHERE factory_profile_id = CAST(:id AS uuid)"),
                    {"id": factory_id},
                )
                connection.execute(
                    text("DELETE FROM factory_profile_facility WHERE factory_profile_id = CAST(:id AS uuid)"),
                    {"id": factory_id},
                )
                if facility_id:
                    connection.execute(
                        text("DELETE FROM facility WHERE id = CAST(:id AS uuid)"),
                        {"id": facility_id},
                    )
                connection.execute(
                    text("DELETE FROM enterprise_factory_relation WHERE factory_profile_id = CAST(:id AS uuid)"),
                    {"id": factory_id},
                )
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = CAST(:id AS uuid)"),
                    {"id": factory_id},
                )
            if enterprise_ids:
                connection.execute(
                    text("SELECT set_config('nomi.allow_owner_removal', 'on', true)")
                )
                connection.execute(
                    text("DELETE FROM enterprise_membership WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": enterprise_ids},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": enterprise_ids},
                )
        engine.dispose()

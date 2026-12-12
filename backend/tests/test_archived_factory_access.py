from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_archived_factory_is_hidden_from_workbench_maintenance(monkeypatch) -> None:
    suffix = uuid4()
    subject = f"archived-guard-{suffix}"

    def fake_verify(token, _settings):
        assert token == "guard-token"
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
    factory_ids: list[str] = []
    facility_ids: list[str] = []

    try:
        with TestClient(create_app()) as client:
            owner = client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer guard-token"}
            )
            assert owner.status_code == 200

            with engine.begin() as connection:
                enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Archived Guard Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_ids.append(str(enterprise_id))
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:account_id AS uuid), :enterprise_id,
                             'owner', 'active', now())
                        """
                    ),
                    {
                        "account_id": owner.json()["id"],
                        "enterprise_id": enterprise_id,
                    },
                )
            enterprise = str(enterprise_id)
            headers = {"Authorization": "Bearer guard-token"}

            created = client.post(
                "/api/v1/workbench/factories",
                headers=headers,
                json={
                    "enterprise_id": enterprise,
                    "profile_name": "Archived Guard Factory",
                    "relation_type": "owner",
                    "facility_name": "Main Site",
                    "country_code": "CN",
                    "city": "Huzhou",
                    "address_line": "Industrial Park Road 1",
                    "production_status": "operating",
                },
            )
            assert created.status_code == 201, created.text
            factory_id = created.json()["factory_id"]
            factory_ids.append(factory_id)
            facility_id = created.json()["facility_id"]
            facility_ids.append(facility_id)

            equipment = client.post(
                f"/api/v1/workbench/factories/{factory_id}/equipment",
                headers=headers,
                json={
                    "enterprise_id": enterprise,
                    "facility_id": facility_id,
                    "equipment_category": "CNC machining",
                    "equipment_name": "CNC Lathe",
                    "quantity": 2,
                },
            )
            assert equipment.status_code == 201, equipment.text
            equipment_id = equipment.json()["equipment_id"]

            capacity = client.post(
                f"/api/v1/workbench/factories/{factory_id}/capacity",
                headers=headers,
                json={
                    "enterprise_id": enterprise,
                    "capacity_type": "normal",
                    "quantity": 1000,
                    "quantity_unit": "pieces",
                    "period_type": "month",
                    "statistic_date": "2026-12-01",
                },
            )
            assert capacity.status_code == 201, capacity.text
            capacity_id = capacity.json()["capacity_record_id"]

            capabilities = client.put(
                f"/api/v1/workbench/factories/{factory_id}/capabilities",
                headers=headers,
                json={
                    "enterprise_id": enterprise,
                    "capabilities": [{"code": "oem"}],
                },
            )
            assert capabilities.status_code == 200, capabilities.text

            archived = client.post(
                f"/api/v1/workbench/factories/{factory_id}/archive",
                headers=headers,
                json={"enterprise_id": enterprise},
            )
            assert archived.status_code == 200, archived.text

            # Every ordinary read path now treats the factory as gone.
            assert (
                client.get(
                    f"/api/v1/workbench/factories/{factory_id}",
                    params={"enterprise_id": enterprise},
                    headers=headers,
                ).status_code
                == 404
            )
            listed = client.get(
                "/api/v1/workbench/factories",
                params={"enterprise_id": enterprise},
                headers=headers,
            )
            assert listed.status_code == 200
            assert all(
                item["factory_id"] != factory_id for item in listed.json()["items"]
            )
            for path in (
                f"/api/v1/workbench/factories/{factory_id}/equipment",
                f"/api/v1/workbench/factories/{factory_id}/capacity",
                f"/api/v1/workbench/factories/{factory_id}/facilities",
                f"/api/v1/workbench/factories/{factory_id}/capabilities",
            ):
                response = client.get(
                    path, params={"enterprise_id": enterprise}, headers=headers
                )
                assert response.status_code == 404, (path, response.text)

            # Every maintenance write is rejected on the archived factory.
            writes = [
                client.post(
                    f"/api/v1/workbench/factories/{factory_id}/equipment",
                    headers=headers,
                    json={
                        "enterprise_id": enterprise,
                        "equipment_category": "CNC machining",
                        "equipment_name": "Second Lathe",
                        "quantity": 1,
                    },
                ),
                client.put(
                    f"/api/v1/workbench/factories/{factory_id}/equipment/{equipment_id}",
                    headers=headers,
                    json={
                        "enterprise_id": enterprise,
                        "equipment_category": "CNC machining",
                        "equipment_name": "CNC Lathe",
                        "quantity": 3,
                    },
                ),
                client.post(
                    f"/api/v1/workbench/factories/{factory_id}"
                    f"/equipment/{equipment_id}/archive",
                    headers=headers,
                    json={"enterprise_id": enterprise},
                ),
                client.post(
                    f"/api/v1/workbench/factories/{factory_id}/capacity",
                    headers=headers,
                    json={
                        "enterprise_id": enterprise,
                        "capacity_type": "normal",
                        "quantity": 2000,
                        "quantity_unit": "pieces",
                        "period_type": "month",
                        "statistic_date": "2026-12-02",
                    },
                ),
                client.put(
                    f"/api/v1/workbench/factories/{factory_id}/capacity/{capacity_id}",
                    headers=headers,
                    json={
                        "enterprise_id": enterprise,
                        "capacity_type": "normal",
                        "quantity": 3000,
                        "quantity_unit": "pieces",
                        "period_type": "month",
                        "statistic_date": "2026-12-01",
                    },
                ),
                client.post(
                    f"/api/v1/workbench/factories/{factory_id}"
                    f"/capacity/{capacity_id}/archive",
                    headers=headers,
                    json={"enterprise_id": enterprise},
                ),
                client.post(
                    f"/api/v1/workbench/factories/{factory_id}/facilities",
                    headers=headers,
                    json={
                        "enterprise_id": enterprise,
                        "country_code": "CN",
                        "city": "Huzhou",
                        "address_line": "Industrial Park Road 2",
                    },
                ),
                client.put(
                    f"/api/v1/workbench/factories/{factory_id}"
                    f"/facilities/{facility_id}",
                    headers=headers,
                    json={
                        "enterprise_id": enterprise,
                        "facility_kind": "factory",
                        "country_code": "CN",
                        "city": "Huzhou",
                        "address_line": "Industrial Park Road 1",
                    },
                ),
                client.post(
                    f"/api/v1/workbench/factories/{factory_id}"
                    f"/facilities/{facility_id}/archive",
                    headers=headers,
                    json={"enterprise_id": enterprise},
                ),
                client.put(
                    f"/api/v1/workbench/factories/{factory_id}/capabilities",
                    headers=headers,
                    json={
                        "enterprise_id": enterprise,
                        "capabilities": [{"code": "odm"}],
                    },
                ),
            ]
            for response in writes:
                assert response.status_code == 404, response.text

            # The archive lifecycle itself stays explicit and safe.
            assert (
                client.post(
                    f"/api/v1/workbench/factories/{factory_id}/archive",
                    headers=headers,
                    json={"enterprise_id": enterprise},
                ).status_code
                == 409
            )
            assert (
                client.put(
                    f"/api/v1/workbench/factories/{factory_id}",
                    headers=headers,
                    json={
                        "enterprise_id": enterprise,
                        "profile_name": "Renamed Archived Factory",
                    },
                ).status_code
                == 409
            )

            # An active factory keeps working normally.
            active = client.post(
                "/api/v1/workbench/factories",
                headers=headers,
                json={
                    "enterprise_id": enterprise,
                    "profile_name": "Active Guard Factory",
                    "relation_type": "owner",
                    "facility_name": "Main Site",
                    "country_code": "CN",
                    "city": "Huzhou",
                    "address_line": "Industrial Park Road 3",
                    "production_status": "operating",
                },
            )
            assert active.status_code == 201, active.text
            active_factory_id = active.json()["factory_id"]
            factory_ids.append(active_factory_id)
            facility_ids.append(active.json()["facility_id"])
            assert (
                client.get(
                    f"/api/v1/workbench/factories/{active_factory_id}",
                    params={"enterprise_id": enterprise},
                    headers=headers,
                ).status_code
                == 200
            )
            active_equipment = client.post(
                f"/api/v1/workbench/factories/{active_factory_id}/equipment",
                headers=headers,
                json={
                    "enterprise_id": enterprise,
                    "equipment_category": "CNC machining",
                    "equipment_name": "Active Lathe",
                    "quantity": 1,
                },
            )
            assert active_equipment.status_code == 201, active_equipment.text
    finally:
        with engine.begin() as connection:
            if factory_ids:
                connection.execute(
                    text(
                        "DELETE FROM factory_capability_declaration "
                        "WHERE factory_profile_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": factory_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM factory_capacity_record "
                        "WHERE factory_profile_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": factory_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM factory_equipment_profile "
                        "WHERE factory_profile_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": factory_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM factory_profile_facility "
                        "WHERE factory_profile_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": factory_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM product_factory_relation "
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
            if facility_ids:
                connection.execute(
                    text("DELETE FROM facility WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": facility_ids},
                )
            if factory_ids:
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": factory_ids},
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

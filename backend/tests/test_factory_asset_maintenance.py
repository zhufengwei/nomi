from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_factory_asset_archive_and_facility_records(monkeypatch) -> None:
    suffix = uuid4()
    subjects = {
        "factory-token": f"asset-owner-{suffix}",
        "outsider-token": f"asset-outsider-{suffix}",
        "viewer-token": f"asset-viewer-{suffix}",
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
    facility_ids: list[str] = []

    try:
        with TestClient(create_app()) as client:
            owner = client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer factory-token"}
            )
            outsider = client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer outsider-token"}
            )
            viewer = client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer viewer-token"}
            )
            assert owner.status_code == outsider.status_code == viewer.status_code == 200

            with engine.begin() as connection:
                owner_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Factory Asset Owner', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                outsider_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Factory Asset Outsider', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_ids.extend(
                    [str(owner_enterprise), str(outsider_enterprise)]
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:owner_id AS uuid), :owner_enterprise, 'owner', 'active', now()),
                            (CAST(:outsider_id AS uuid), :outsider_enterprise, 'owner', 'active', now()),
                            (CAST(:viewer_id AS uuid), :owner_enterprise, 'viewer', 'active', now())
                        """
                    ),
                    {
                        "owner_id": owner.json()["id"],
                        "outsider_id": outsider.json()["id"],
                        "viewer_id": viewer.json()["id"],
                        "owner_enterprise": owner_enterprise,
                        "outsider_enterprise": outsider_enterprise,
                    },
                )

            owner_headers = {"Authorization": "Bearer factory-token"}
            outsider_headers = {"Authorization": "Bearer outsider-token"}
            viewer_headers = {"Authorization": "Bearer viewer-token"}
            enterprise = str(owner_enterprise)

            created = client.post(
                "/api/v1/workbench/factories",
                headers=owner_headers,
                json={
                    "enterprise_id": enterprise,
                    "profile_name": "Asset Maintenance Factory",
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
            facility_ids.append(created.json()["facility_id"])

            # Equipment: create response now carries facility_id.
            equipment = client.post(
                f"/api/v1/workbench/factories/{factory_id}/equipment",
                headers=owner_headers,
                json={
                    "enterprise_id": enterprise,
                    "facility_id": facility_ids[0],
                    "equipment_category": "CNC machining",
                    "equipment_name": "CNC Lathe",
                    "quantity": 3,
                    "equipment_status": "in_use",
                },
            )
            assert equipment.status_code == 201, equipment.text
            equipment_id = equipment.json()["equipment_id"]
            assert equipment.json()["facility_id"] == facility_ids[0]
            assert equipment.json()["record_status"] == "active"

            # Viewer reads but cannot archive.
            listed = client.get(
                f"/api/v1/workbench/factories/{factory_id}/equipment",
                params={"enterprise_id": enterprise},
                headers=viewer_headers,
            )
            assert listed.status_code == 200
            assert len(listed.json()["items"]) == 1
            equipment_updated_at = listed.json()["items"][0]["updated_at"]

            viewer_archive = client.post(
                f"/api/v1/workbench/factories/{factory_id}/equipment/{equipment_id}/archive",
                headers=viewer_headers,
                json={"enterprise_id": enterprise},
            )
            assert viewer_archive.status_code == 403

            # Cross-enterprise access stays hidden.
            outsider_access = client.get(
                f"/api/v1/workbench/factories/{factory_id}/equipment",
                params={"enterprise_id": str(outsider_enterprise)},
                headers=outsider_headers,
            )
            assert outsider_access.status_code == 404

            # Stale optimistic-lock value is rejected.
            stale_update = client.put(
                f"/api/v1/workbench/factories/{factory_id}/equipment/{equipment_id}",
                headers=owner_headers,
                json={
                    "enterprise_id": enterprise,
                    "equipment_category": "CNC machining",
                    "equipment_name": "CNC Lathe",
                    "quantity": 4,
                    "equipment_status": "in_use",
                    "expected_updated_at": "2020-01-01T00:00:00Z",
                },
            )
            assert stale_update.status_code == 409, stale_update.text

            archive = client.post(
                f"/api/v1/workbench/factories/{factory_id}/equipment/{equipment_id}/archive",
                headers=owner_headers,
                json={
                    "enterprise_id": enterprise,
                    "expected_updated_at": equipment_updated_at,
                },
            )
            assert archive.status_code == 200, archive.text
            assert archive.json()["record_status"] == "archived"
            assert archive.json()["archived_at"] is not None

            rearchive = client.post(
                f"/api/v1/workbench/factories/{factory_id}/equipment/{equipment_id}/archive",
                headers=owner_headers,
                json={"enterprise_id": enterprise},
            )
            assert rearchive.status_code == 409

            edit_archived = client.put(
                f"/api/v1/workbench/factories/{factory_id}/equipment/{equipment_id}",
                headers=owner_headers,
                json={
                    "enterprise_id": enterprise,
                    "equipment_category": "CNC machining",
                    "equipment_name": "CNC Lathe",
                    "quantity": 5,
                    "equipment_status": "in_use",
                },
            )
            assert edit_archived.status_code == 409

            hidden = client.get(
                f"/api/v1/workbench/factories/{factory_id}/equipment",
                params={"enterprise_id": enterprise},
                headers=owner_headers,
            )
            assert hidden.json()["items"] == []
            archived = client.get(
                f"/api/v1/workbench/factories/{factory_id}/equipment",
                params={"enterprise_id": enterprise, "include_archived": True},
                headers=owner_headers,
            )
            assert len(archived.json()["items"]) == 1
            assert archived.json()["items"][0]["record_status"] == "archived"

            # Capacity: correct, reject stale write, then withdraw.
            capacity = client.post(
                f"/api/v1/workbench/factories/{factory_id}/capacity",
                headers=owner_headers,
                json={
                    "enterprise_id": enterprise,
                    "capacity_type": "normal",
                    "quantity": 50000,
                    "quantity_unit": "pieces",
                    "period_type": "month",
                    "statistic_date": "2026-12-01",
                },
            )
            assert capacity.status_code == 201, capacity.text
            capacity_id = capacity.json()["capacity_record_id"]

            capacity_list = client.get(
                f"/api/v1/workbench/factories/{factory_id}/capacity",
                params={"enterprise_id": enterprise},
                headers=owner_headers,
            )
            capacity_updated_at = capacity_list.json()["items"][0]["updated_at"]

            corrected = client.put(
                f"/api/v1/workbench/factories/{factory_id}/capacity/{capacity_id}",
                headers=owner_headers,
                json={
                    "enterprise_id": enterprise,
                    "capacity_type": "normal",
                    "quantity": 60000,
                    "quantity_unit": "pieces",
                    "period_type": "month",
                    "statistic_date": "2026-12-01",
                    "expected_updated_at": capacity_updated_at,
                },
            )
            assert corrected.status_code == 200, corrected.text
            assert str(corrected.json()["quantity"]) == "60000.0000"

            stale_correction = client.put(
                f"/api/v1/workbench/factories/{factory_id}/capacity/{capacity_id}",
                headers=owner_headers,
                json={
                    "enterprise_id": enterprise,
                    "capacity_type": "normal",
                    "quantity": 70000,
                    "quantity_unit": "pieces",
                    "period_type": "month",
                    "statistic_date": "2026-12-01",
                    "expected_updated_at": capacity_updated_at,
                },
            )
            assert stale_correction.status_code == 409, stale_correction.text

            withdrawn = client.post(
                f"/api/v1/workbench/factories/{factory_id}/capacity/{capacity_id}/archive",
                headers=owner_headers,
                json={"enterprise_id": enterprise},
            )
            assert withdrawn.status_code == 200, withdrawn.text
            assert withdrawn.json()["record_status"] == "archived"
            assert (
                client.post(
                    f"/api/v1/workbench/factories/{factory_id}/capacity/{capacity_id}/archive",
                    headers=owner_headers,
                    json={"enterprise_id": enterprise},
                ).status_code
                == 409
            )

            capacity_hidden = client.get(
                f"/api/v1/workbench/factories/{factory_id}/capacity",
                params={"enterprise_id": enterprise},
                headers=owner_headers,
            )
            assert capacity_hidden.json()["items"] == []
            capacity_archived = client.get(
                f"/api/v1/workbench/factories/{factory_id}/capacity",
                params={"enterprise_id": enterprise, "include_archived": True},
                headers=owner_headers,
            )
            assert capacity_archived.json()["items"][0]["record_status"] == "archived"

            # A factory can keep several production sites.
            second_facility = client.post(
                f"/api/v1/workbench/factories/{factory_id}/facilities",
                headers=owner_headers,
                json={
                    "enterprise_id": enterprise,
                    "facility_name": "Second Workshop",
                    "facility_kind": "factory",
                    "country_code": "CN",
                    "city": "Huzhou",
                    "address_line": "Industrial Park Road 9",
                    "production_status": "operating",
                    "facility_relation_type": "workshop",
                },
            )
            assert second_facility.status_code == 201, second_facility.text
            second_facility_id = second_facility.json()["facility_id"]
            facility_ids.append(second_facility_id)
            assert second_facility.json()["relation_type"] == "workshop"

            facility_list = client.get(
                f"/api/v1/workbench/factories/{factory_id}/facilities",
                params={"enterprise_id": enterprise},
                headers=owner_headers,
            )
            assert facility_list.status_code == 200
            assert len(facility_list.json()["items"]) == 2

            viewer_facility = client.post(
                f"/api/v1/workbench/factories/{factory_id}/facilities",
                headers=viewer_headers,
                json={
                    "enterprise_id": enterprise,
                    "country_code": "CN",
                    "city": "Huzhou",
                    "address_line": "Industrial Park Road 11",
                },
            )
            assert viewer_facility.status_code == 403

            archived_facility = client.post(
                f"/api/v1/workbench/factories/{factory_id}/facilities/{second_facility_id}/archive",
                headers=owner_headers,
                json={"enterprise_id": enterprise},
            )
            assert archived_facility.status_code == 200, archived_facility.text

            facility_hidden = client.get(
                f"/api/v1/workbench/factories/{factory_id}/facilities",
                params={"enterprise_id": enterprise},
                headers=owner_headers,
            )
            assert len(facility_hidden.json()["items"]) == 1
            facility_archived = client.get(
                f"/api/v1/workbench/factories/{factory_id}/facilities",
                params={"enterprise_id": enterprise, "include_archived": True},
                headers=owner_headers,
            )
            assert len(facility_archived.json()["items"]) == 2
            assert {
                item["record_status"] for item in facility_archived.json()["items"]
            } == {"active", "archived"}

            # Ended relations grant neither read nor write access.
            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE enterprise_factory_relation
                        SET relation_status = 'ended'
                        WHERE factory_profile_id = CAST(:factory_id AS uuid)
                          AND enterprise_id = :enterprise_id
                        """
                    ),
                    {"factory_id": factory_id, "enterprise_id": enterprise},
                )
            ended_read = client.get(
                f"/api/v1/workbench/factories/{factory_id}/equipment",
                params={"enterprise_id": enterprise},
                headers=owner_headers,
            )
            assert ended_read.status_code == 404
            ended_write = client.post(
                f"/api/v1/workbench/factories/{factory_id}/facilities",
                headers=owner_headers,
                json={
                    "enterprise_id": enterprise,
                    "country_code": "CN",
                    "city": "Huzhou",
                    "address_line": "Industrial Park Road 13",
                },
            )
            assert ended_write.status_code == 404
    finally:
        with engine.begin() as connection:
            if factory_id:
                connection.execute(
                    text(
                        "DELETE FROM factory_capacity_record "
                        "WHERE factory_profile_id = CAST(:id AS uuid)"
                    ),
                    {"id": factory_id},
                )
                connection.execute(
                    text(
                        "DELETE FROM factory_equipment_profile "
                        "WHERE factory_profile_id = CAST(:id AS uuid)"
                    ),
                    {"id": factory_id},
                )
                connection.execute(
                    text(
                        "DELETE FROM factory_profile_facility "
                        "WHERE factory_profile_id = CAST(:id AS uuid)"
                    ),
                    {"id": factory_id},
                )
                for facility_id in facility_ids:
                    connection.execute(
                        text("DELETE FROM facility WHERE id = CAST(:id AS uuid)"),
                        {"id": facility_id},
                    )
                connection.execute(
                    text(
                        "DELETE FROM enterprise_factory_relation "
                        "WHERE factory_profile_id = CAST(:id AS uuid)"
                    ),
                    {"id": factory_id},
                )
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = CAST(:id AS uuid)"),
                    {"id": factory_id},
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
                    text(
                        "DELETE FROM enterprise "
                        "WHERE id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": enterprise_ids},
                )
        engine.dispose()

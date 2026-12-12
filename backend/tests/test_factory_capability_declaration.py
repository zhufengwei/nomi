from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_factory_capability_declaration_lifecycle(monkeypatch) -> None:
    suffix = uuid4()
    subjects = {
        "owner-token": f"cap-owner-{suffix}",
        "viewer-token": f"cap-viewer-{suffix}",
        "partner-token": f"cap-partner-{suffix}",
        "outsider-token": f"cap-outsider-{suffix}",
        "buyer-token": f"cap-buyer-{suffix}",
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
            accounts = {
                token.removesuffix("-token"): client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {token}"},
                )
                for token in subjects
            }
            assert all(response.status_code == 200 for response in accounts.values())

            with engine.begin() as connection:
                owner_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Capability Owner Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                partner_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Capability Partner Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                outsider_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Capability Outsider Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_ids.extend(
                    [
                        str(owner_enterprise),
                        str(partner_enterprise),
                        str(outsider_enterprise),
                    ]
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:owner_id AS uuid), :owner_enterprise, 'owner', 'active', now()),
                            (CAST(:viewer_id AS uuid), :owner_enterprise, 'viewer', 'active', now()),
                            (CAST(:partner_id AS uuid), :partner_enterprise, 'owner', 'active', now()),
                            (CAST(:outsider_id AS uuid), :outsider_enterprise, 'owner', 'active', now())
                        """
                    ),
                    {
                        "owner_id": accounts["owner"].json()["id"],
                        "viewer_id": accounts["viewer"].json()["id"],
                        "partner_id": accounts["partner"].json()["id"],
                        "outsider_id": accounts["outsider"].json()["id"],
                        "owner_enterprise": owner_enterprise,
                        "partner_enterprise": partner_enterprise,
                        "outsider_enterprise": outsider_enterprise,
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_directory_profile
                            (enterprise_id, visibility_scope, searchable_fields,
                             updated_by_account_id)
                        VALUES
                            (:owner_enterprise, 'platform', '["name"]'::jsonb,
                             CAST(:owner_account AS uuid))
                        """
                    ),
                    {
                        "owner_enterprise": owner_enterprise,
                        "owner_account": accounts["owner"].json()["id"],
                    },
                )

            owner_headers = {"Authorization": "Bearer owner-token"}
            viewer_headers = {"Authorization": "Bearer viewer-token"}
            partner_headers = {"Authorization": "Bearer partner-token"}
            outsider_headers = {"Authorization": "Bearer outsider-token"}
            buyer_headers = {"Authorization": "Bearer buyer-token"}
            owner_enterprise_id = str(owner_enterprise)
            partner_enterprise_id = str(partner_enterprise)

            created = client.post(
                "/api/v1/workbench/factories",
                headers=owner_headers,
                json={
                    "enterprise_id": owner_enterprise_id,
                    "profile_name": "Capability Shared Factory",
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
            facility_id = created.json()["facility_id"]

            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES (:partner, CAST(:factory_id AS uuid), 'partner')
                        """
                    ),
                    {"partner": partner_enterprise, "factory_id": factory_id},
                )

            endpoint = f"/api/v1/workbench/factories/{factory_id}/capabilities"

            declared = client.put(
                endpoint,
                headers=owner_headers,
                json={
                    "enterprise_id": owner_enterprise_id,
                    "capabilities": [
                        {"code": "oem", "note": "OEM assembly line"},
                        {"code": "odm", "note": None},
                    ],
                },
            )
            assert declared.status_code == 200, declared.text
            assert {
                item["capability_code"] for item in declared.json()["items"]
            } == {"oem", "odm"}
            assert all(
                item["source_kind"] == "self_declared"
                for item in declared.json()["items"]
            )

            # viewer reads but cannot write; partner cannot declare.
            assert (
                client.get(
                    endpoint,
                    params={"enterprise_id": owner_enterprise_id},
                    headers=viewer_headers,
                ).status_code
                == 200
            )
            assert (
                client.put(
                    endpoint,
                    headers=viewer_headers,
                    json={"enterprise_id": owner_enterprise_id, "capabilities": []},
                ).status_code
                == 403
            )
            assert (
                client.put(
                    endpoint,
                    headers=partner_headers,
                    json={
                        "enterprise_id": partner_enterprise_id,
                        "capabilities": [{"code": "oem"}],
                    },
                ).status_code
                == 403
            )
            assert (
                client.get(
                    endpoint,
                    params={"enterprise_id": str(outsider_enterprise)},
                    headers=outsider_headers,
                ).status_code
                == 404
            )
            # IDOR guard: knowing another enterprise's id must not grant read.
            assert (
                client.get(
                    endpoint,
                    params={"enterprise_id": owner_enterprise_id},
                    headers=outsider_headers,
                ).status_code
                == 403
            )

            # Duplicate codes are rejected.
            assert (
                client.put(
                    endpoint,
                    headers=owner_headers,
                    json={
                        "enterprise_id": owner_enterprise_id,
                        "capabilities": [{"code": "oem"}, {"code": "oem"}],
                    },
                ).status_code
                == 422
            )

            # Full replacement withdraws the removed code but keeps its row.
            reduced = client.put(
                endpoint,
                headers=owner_headers,
                json={
                    "enterprise_id": owner_enterprise_id,
                    "capabilities": [{"code": "oem"}],
                },
            )
            assert reduced.status_code == 200, reduced.text
            assert [item["capability_code"] for item in reduced.json()["items"]] == [
                "oem"
            ]
            with engine.begin() as connection:
                withdrawn_status = connection.execute(
                    text(
                        """
                        SELECT declaration_status
                        FROM factory_capability_declaration
                        WHERE factory_profile_id = CAST(:factory_id AS uuid)
                          AND capability_code = 'odm'
                        """
                    ),
                    {"factory_id": factory_id},
                ).scalar_one()
            assert withdrawn_status == "withdrawn"

            # Directory filters on the factory capability label, not on
            # per-product production relations.
            by_capability = client.get(
                "/api/v1/directory/factories",
                params={"capability": "oem"},
                headers=buyer_headers,
            )
            assert by_capability.status_code == 200, by_capability.text
            assert by_capability.json()["total"] == 1
            row = by_capability.json()["items"][0]
            assert row["declared_capabilities"] == ["oem"]
            assert row["production_relation_types"] == []
            assert (
                client.get(
                    "/api/v1/directory/factories",
                    params={"capability": "odm"},
                    headers=buyer_headers,
                ).json()["total"]
                == 0
            )
            assert (
                client.get(
                    "/api/v1/directory/factories",
                    params={"production_relation_type": "oem"},
                    headers=buyer_headers,
                ).json()["total"]
                == 0
            )

            cleared = client.put(
                endpoint,
                headers=owner_headers,
                json={"enterprise_id": owner_enterprise_id, "capabilities": []},
            )
            assert cleared.status_code == 200
            assert cleared.json()["items"] == []
            with engine.begin() as connection:
                retained = connection.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM factory_capability_declaration
                        WHERE factory_profile_id = CAST(:factory_id AS uuid)
                          AND declaration_status = 'withdrawn'
                        """
                    ),
                    {"factory_id": factory_id},
                ).scalar_one()
            assert retained == 2
            assert (
                client.get(
                    "/api/v1/directory/factories",
                    params={"capability": "oem"},
                    headers=buyer_headers,
                ).json()["total"]
                == 0
            )

            # Re-declare and verify directory detail carries per-enterprise
            # capabilities; then end the relation and check both surfaces.
            client.put(
                endpoint,
                headers=owner_headers,
                json={
                    "enterprise_id": owner_enterprise_id,
                    "capabilities": [{"code": "oem"}],
                },
            )
            detail = client.get(
                f"/api/v1/directory/factories/{factory_id}", headers=buyer_headers
            )
            assert detail.status_code == 200, detail.text
            owner_entry = next(
                item
                for item in detail.json()["enterprises"]
                if item["enterprise_id"] == owner_enterprise_id
            )
            assert owner_entry["declared_capabilities"] == ["oem"]

            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE enterprise_factory_relation
                        SET relation_status = 'ended'
                        WHERE factory_profile_id = CAST(:factory_id AS uuid)
                          AND enterprise_id = :owner_enterprise
                        """
                    ),
                    {"factory_id": factory_id, "owner_enterprise": owner_enterprise},
                )
            assert (
                client.get(
                    endpoint,
                    params={"enterprise_id": owner_enterprise_id},
                    headers=owner_headers,
                ).status_code
                == 404
            )
            assert (
                client.get(
                    "/api/v1/directory/factories",
                    params={"capability": "oem"},
                    headers=buyer_headers,
                ).json()["total"]
                == 0
            )
            with engine.begin() as connection:
                retained_after_end = connection.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM factory_capability_declaration
                        WHERE factory_profile_id = CAST(:factory_id AS uuid)
                        """
                    ),
                    {"factory_id": factory_id},
                ).scalar_one()
            assert retained_after_end == 2
    finally:
        with engine.begin() as connection:
            if factory_id:
                connection.execute(
                    text(
                        "DELETE FROM factory_capability_declaration "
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
                connection.execute(
                    text(
                        "DELETE FROM product_factory_relation "
                        "WHERE factory_profile_id = CAST(:id AS uuid)"
                    ),
                    {"id": factory_id},
                )
                connection.execute(
                    text(
                        "DELETE FROM enterprise_factory_relation "
                        "WHERE factory_profile_id = CAST(:id AS uuid)"
                    ),
                    {"id": factory_id},
                )
                if facility_id:
                    connection.execute(
                        text("DELETE FROM facility WHERE id = CAST(:id AS uuid)"),
                        {"id": facility_id},
                    )
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = CAST(:id AS uuid)"),
                    {"id": factory_id},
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

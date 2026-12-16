from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_factory_workbench_search_is_internal_and_opt_in(monkeypatch) -> None:
    subject = f"workbench-search-{uuid4()}"

    def fake_verify(_token, _settings):
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name="Factory Workbench Tester",
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
    enterprise_ids: list[str] = []
    factory_ids: list[str] = []
    facility_ids: list[str] = []

    try:
        with TestClient(create_app()) as client:
            identity = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer workbench-token"},
            )
            assert identity.status_code == 200, identity.text
            account_id = identity.json()["id"]

            with engine.begin() as connection:
                owner_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise
                            (legal_name, country_code, registered_city)
                        VALUES ('Owner Factory Group', 'CN', 'Huzhou')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                listed_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise
                            (legal_name, country_code, registered_city)
                        VALUES ('Listed Precision Works', 'CN', 'Suzhou')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                private_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Private Hidden Works', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_ids.extend(
                    [str(owner_enterprise), str(listed_enterprise), str(private_enterprise)]
                )

                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES (CAST(:account_id AS uuid), :enterprise_id,
                                'owner', 'active', now())
                        """
                    ),
                    {"account_id": account_id, "enterprise_id": owner_enterprise},
                )

                owner_factory = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Owner Huzhou Factory')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                factory_ids.append(str(owner_factory))
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES (:enterprise_id, :factory_id, 'owner')
                        """
                    ),
                    {"enterprise_id": owner_enterprise, "factory_id": owner_factory},
                )
                owner_facility = connection.execute(
                    text(
                        """
                        INSERT INTO facility
                            (facility_name, country_code, city, address_line)
                        VALUES ('Owner Production Site', 'CN', 'Huzhou', 'Owner Factory Road')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                facility_ids.append(str(owner_facility))
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile_facility
                            (factory_profile_id, facility_id, relation_type)
                        VALUES (:factory_id, :facility_id, 'production_site')
                        """
                    ),
                    {"factory_id": owner_factory, "facility_id": owner_facility},
                )
                owner_product = connection.execute(
                    text(
                        """
                        INSERT INTO product (enterprise_id, product_name)
                        VALUES (:enterprise_id, 'Owner Precision Part')
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": owner_enterprise},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO product_factory_relation
                            (product_id, factory_profile_id, production_relation_type,
                             enterprise_id, enterprise_factory_relation_id)
                        VALUES
                            (:product_id, :factory_id, 'self_manufactured', :enterprise_id,
                             (SELECT id FROM enterprise_factory_relation
                              WHERE enterprise_id = :enterprise_id
                                AND factory_profile_id = :factory_id
                              ORDER BY created_at, id LIMIT 1))
                        """
                    ),
                    {
                        "product_id": owner_product,
                        "factory_id": owner_factory,
                        "enterprise_id": owner_enterprise,
                    },
                )

                listed_factory = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Listed Huzhou Factory')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                private_factory = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Private Huzhou Factory')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                factory_ids.extend([str(listed_factory), str(private_factory)])

                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES
                            (:enterprise_id, :factory_id, 'owner'),
                            (:private_enterprise_id, :private_factory_id, 'owner')
                        """
                    ),
                    {
                        "enterprise_id": listed_enterprise,
                        "factory_id": listed_factory,
                        "private_enterprise_id": private_enterprise,
                        "private_factory_id": private_factory,
                    },
                )
                listed_facility = connection.execute(
                    text(
                        """
                        INSERT INTO facility
                            (facility_name, country_code, city, address_line)
                        VALUES ('Listed Production Site', 'CN', 'Huzhou', 'Industrial Road')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                private_facility = connection.execute(
                    text(
                        """
                        INSERT INTO facility
                            (facility_name, country_code, city, address_line)
                        VALUES ('Private Production Site', 'CN', 'Huzhou', 'Hidden Road')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                facility_ids.extend([str(listed_facility), str(private_facility)])
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile_facility
                            (factory_profile_id, facility_id, relation_type)
                        VALUES
                            (:listed_factory, :listed_facility, 'production_site'),
                            (:private_factory, :private_facility, 'production_site')
                        """
                    ),
                    {
                        "listed_factory": listed_factory,
                        "listed_facility": listed_facility,
                        "private_factory": private_factory,
                        "private_facility": private_facility,
                    },
                )

                listed_product = connection.execute(
                    text(
                        """
                        INSERT INTO product (enterprise_id, product_name)
                        VALUES (:enterprise_id, 'Industrial Connector')
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": listed_enterprise},
                ).scalar_one()
                private_product = connection.execute(
                    text(
                        """
                        INSERT INTO product (enterprise_id, product_name)
                        VALUES (:enterprise_id, 'Industrial Connector')
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": private_enterprise},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO product_factory_relation
                            (product_id, factory_profile_id, production_relation_type,
                             enterprise_id, enterprise_factory_relation_id)
                        VALUES
                            (:listed_product, :listed_factory, 'self_manufactured',
                             :listed_enterprise,
                             (SELECT id FROM enterprise_factory_relation
                              WHERE enterprise_id = :listed_enterprise
                                AND factory_profile_id = :listed_factory
                              ORDER BY created_at, id LIMIT 1)),
                            (:private_product, :private_factory, 'self_manufactured',
                             :private_enterprise,
                             (SELECT id FROM enterprise_factory_relation
                              WHERE enterprise_id = :private_enterprise
                                AND factory_profile_id = :private_factory
                              ORDER BY created_at, id LIMIT 1))
                        """
                    ),
                    {
                        "listed_product": listed_product,
                        "listed_factory": listed_factory,
                        "listed_enterprise": listed_enterprise,
                        "private_product": private_product,
                        "private_factory": private_factory,
                        "private_enterprise": private_enterprise,
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_directory_profile
                            (enterprise_id, visibility_scope, searchable_fields,
                             updated_by_account_id)
                        VALUES
                            (:enterprise_id, 'platform',
                             '["name", "business_types", "location", "products"]'::jsonb,
                             CAST(:account_id AS uuid))
                        """
                    ),
                    {"enterprise_id": listed_enterprise, "account_id": account_id},
                )

                # Legacy/inconsistent platform profile without the mandatory name
                # field. It must not leak the enterprise or factory name through a
                # location match; the API-level validator normally prevents this.
                legacy_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise
                            (legal_name, country_code, registered_city)
                        VALUES ('Legacy Hidden Name Works', 'CN', 'Legacy Hidden City')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_ids.append(str(legacy_enterprise))
                legacy_factory = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Legacy Hidden Factory')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                factory_ids.append(str(legacy_factory))
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES (:enterprise_id, :factory_id, 'owner')
                        """
                    ),
                    {"enterprise_id": legacy_enterprise, "factory_id": legacy_factory},
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_directory_profile
                            (enterprise_id, visibility_scope, searchable_fields,
                             updated_by_account_id)
                        VALUES
                            (:enterprise_id, 'platform', '["location"]'::jsonb,
                             CAST(:account_id AS uuid))
                        """
                    ),
                    {"enterprise_id": legacy_enterprise, "account_id": account_id},
                )

                # Partial disclosure: products only. Product names may be shown,
                # but the enterprise name and location must stay hidden.
                products_only_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise
                            (legal_name, country_code, registered_city)
                        VALUES ('Products Only Hidden Works', 'CN', 'Hidden Product City')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_ids.append(str(products_only_enterprise))
                connection.execute(
                    text(
                        """
                        INSERT INTO product (enterprise_id, product_name)
                        VALUES (:enterprise_id, 'Products Only Widget')
                        """
                    ),
                    {"enterprise_id": products_only_enterprise},
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_directory_profile
                            (enterprise_id, visibility_scope, searchable_fields,
                             updated_by_account_id)
                        VALUES
                            (:enterprise_id, 'platform', '["products"]'::jsonb,
                             CAST(:account_id AS uuid))
                        """
                    ),
                    {"enterprise_id": products_only_enterprise, "account_id": account_id},
                )

                # Partial disclosure: business types only. The match is allowed,
                # but neither the enterprise nor its location may be projected.
                types_only_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise
                            (legal_name, country_code, registered_city)
                        VALUES ('Types Only Hidden Works', 'CN', 'Hidden Type City')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_ids.append(str(types_only_enterprise))
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_business_type
                            (enterprise_id, business_type)
                        VALUES (:enterprise_id, 'other')
                        """
                    ),
                    {"enterprise_id": types_only_enterprise},
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_directory_profile
                            (enterprise_id, visibility_scope, searchable_fields,
                             updated_by_account_id)
                        VALUES
                            (:enterprise_id, 'platform', '["business_types"]'::jsonb,
                             CAST(:account_id AS uuid))
                        """
                    ),
                    {"enterprise_id": types_only_enterprise, "account_id": account_id},
                )

            headers = {"Authorization": "Bearer workbench-token"}
            equipment_created = client.post(
                f"/api/v1/workbench/factories/{owner_factory}/equipment",
                headers=headers,
                json={
                    "enterprise_id": str(owner_enterprise),
                    "equipment_category": "Machining",
                    "equipment_name": "CNC lathe",
                    "quantity": 2,
                    "equipment_source": "owned",
                    "equipment_status": "in_use",
                    "facility_id": str(owner_facility),
                },
            )
            assert equipment_created.status_code == 201, equipment_created.text
            equipment_id = equipment_created.json()["equipment_id"]
            equipment_updated = client.put(
                f"/api/v1/workbench/factories/{owner_factory}/equipment/{equipment_id}",
                headers=headers,
                json={
                    "enterprise_id": str(owner_enterprise),
                    "equipment_category": "Precision machining",
                    "equipment_name": "CNC lathe v2",
                    "quantity": 3,
                    "equipment_source": "owned",
                    "equipment_status": "idle",
                    "facility_id": str(owner_facility),
                },
            )
            assert equipment_updated.status_code == 200, equipment_updated.text
            assert equipment_updated.json()["equipment_name"] == "CNC lathe v2"
            assert float(equipment_updated.json()["quantity"]) == 3.0

            capacity_created = client.post(
                f"/api/v1/workbench/factories/{owner_factory}/capacity",
                headers=headers,
                json={
                    "enterprise_id": str(owner_enterprise),
                    "product_id": str(owner_product),
                    "capacity_type": "normal",
                    "quantity": 1000,
                    "quantity_unit": "pcs",
                    "period_type": "month",
                    "statistic_date": "2026-12-10",
                },
            )
            assert capacity_created.status_code == 201, capacity_created.text
            capacity_id = capacity_created.json()["capacity_record_id"]
            capacity_updated = client.put(
                f"/api/v1/workbench/factories/{owner_factory}/capacity/{capacity_id}",
                headers=headers,
                json={
                    "enterprise_id": str(owner_enterprise),
                    "product_id": str(owner_product),
                    "capacity_type": "actual_output",
                    "quantity": 1250,
                    "quantity_unit": "pcs",
                    "period_type": "month",
                    "statistic_date": "2026-12-10",
                },
            )
            assert capacity_updated.status_code == 200, capacity_updated.text
            assert float(capacity_updated.json()["quantity"]) == 1250.0
            assert capacity_updated.json()["capacity_type"] == "actual_output"

            cross_tenant_equipment = client.put(
                f"/api/v1/workbench/factories/{listed_factory}/equipment/{equipment_id}",
                headers=headers,
                json={
                    "enterprise_id": str(owner_enterprise),
                    "equipment_category": "Machining",
                    "equipment_name": "Tampered",
                    "quantity": 1,
                },
            )
            assert cross_tenant_equipment.status_code == 404

            organizations = client.get("/api/v1/workbench/organizations", headers=headers)
            assert organizations.status_code == 200, organizations.text
            assert any(
                item["enterprise_id"] == str(owner_enterprise)
                for item in organizations.json()["items"]
            )

            products = client.get(
                "/api/v1/workbench/search",
                params={
                    "enterprise_id": str(owner_enterprise),
                    "q": "Industrial Connector",
                    "entity_type": "product",
                },
                headers=headers,
            )
            assert products.status_code == 200, products.text
            assert products.json()["total"] == 1
            assert products.json()["items"][0]["enterprise_id"] == str(listed_enterprise)
            assert products.json()["items"][0]["name"] == "Industrial Connector"

            factories = client.get(
                "/api/v1/workbench/search",
                params={
                    "enterprise_id": str(owner_enterprise),
                    "q": "Huzhou",
                    "entity_type": "factory",
                },
                headers=headers,
            )
            assert factories.status_code == 200, factories.text
            assert [item["name"] for item in factories.json()["items"]] == [
                "Listed Huzhou Factory",
                "Owner Huzhou Factory",
            ]

            legacy_hidden = client.get(
                "/api/v1/workbench/search",
                params={
                    "enterprise_id": str(owner_enterprise),
                    "q": "Legacy Hidden City",
                    "entity_type": "all",
                },
                headers=headers,
            )
            assert legacy_hidden.status_code == 200, legacy_hidden.text
            legacy_items = legacy_hidden.json()["items"]
            assert {item["entity_type"] for item in legacy_items} == {"enterprise", "factory"}
            for item in legacy_items:
                assert item["name"] is None
                assert item["enterprise_name"] is None
                assert item["location"] == "Legacy Hidden City"

            products_only = client.get(
                "/api/v1/workbench/search",
                params={
                    "enterprise_id": str(owner_enterprise),
                    "q": "Products Only Widget",
                    "entity_type": "product",
                },
                headers=headers,
            )
            assert products_only.status_code == 200, products_only.text
            assert products_only.json()["total"] == 1
            products_only_item = products_only.json()["items"][0]
            assert products_only_item["name"] == "Products Only Widget"
            assert products_only_item["enterprise_name"] is None
            assert products_only_item["location"] is None

            types_only = client.get(
                "/api/v1/workbench/search",
                params={
                    "enterprise_id": str(owner_enterprise),
                    "q": "other",
                    "entity_type": "enterprise",
                },
                headers=headers,
            )
            assert types_only.status_code == 200, types_only.text
            types_only_item = next(
                item
                for item in types_only.json()["items"]
                if item["enterprise_id"] == str(types_only_enterprise)
            )
            assert types_only_item["name"] is None
            assert types_only_item["enterprise_name"] is None
            assert types_only_item["location"] is None
            assert types_only_item["summary"] == "other"

            hidden = client.get(
                "/api/v1/workbench/search",
                params={
                    "enterprise_id": str(owner_enterprise),
                    "q": "Private Hidden",
                    "entity_type": "enterprise",
                },
                headers=headers,
            )
            assert hidden.status_code == 200
            assert hidden.json()["total"] == 0

            own_profile = client.get(
                "/api/v1/workbench/directory-profile",
                params={"enterprise_id": str(owner_enterprise)},
                headers=headers,
            )
            assert own_profile.status_code == 200
            assert own_profile.json()["visibility_scope"] == "private"

            changed_profile = client.put(
                "/api/v1/workbench/directory-profile",
                headers=headers,
                json={
                    "enterprise_id": str(owner_enterprise),
                    "visibility_scope": "platform",
                    "searchable_fields": ["name", "products"],
                },
            )
            assert changed_profile.status_code == 200, changed_profile.text
            assert changed_profile.json()["visibility_scope"] == "platform"

            partner_detail = client.get(
                f"/api/v1/workbench/partners/{listed_enterprise}",
                params={"enterprise_id": str(owner_enterprise)},
                headers=headers,
            )
            assert partner_detail.status_code == 200, partner_detail.text
            assert partner_detail.json()["legal_name"] == "Listed Precision Works"
            assert partner_detail.json()["registered_city"] == "Suzhou"
            assert len(partner_detail.json()["products"]) == 1
            assert partner_detail.json()["products"][0]["product_name"] == "Industrial Connector"
            assert partner_detail.json()["factories"][0]["factory_name"] == "Listed Huzhou Factory"

            bookmarked = client.post(
                "/api/v1/workbench/partners",
                headers=headers,
                json={
                    "enterprise_id": str(owner_enterprise),
                    "target_enterprise_id": str(listed_enterprise),
                    "note": "Potential manufacturing partner",
                },
            )
            assert bookmarked.status_code == 201, bookmarked.text

            # Directory opt-out must revoke public name/location fields, but retain
            # the owner's private bookmark note and allow editing that existing note.
            # Simulate the target enterprise's own administrator withdrawing
            # directory visibility; the current enterprise must not be able to do this.
            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE enterprise_directory_profile
                        SET visibility_scope='private', searchable_fields='[]'::jsonb
                        WHERE enterprise_id=:enterprise_id
                        """
                    ),
                    {"enterprise_id": listed_enterprise},
                )

            partners = client.get(
                "/api/v1/workbench/partners",
                params={"enterprise_id": str(owner_enterprise)},
                headers=headers,
            )
            assert partners.status_code == 200
            assert partners.json()["items"][0]["enterprise_id"] == str(listed_enterprise)
            assert partners.json()["items"][0]["legal_name"] is None
            assert partners.json()["items"][0]["registered_city"] is None
            assert partners.json()["items"][0]["note"] == "Potential manufacturing partner"

            updated_note = client.post(
                "/api/v1/workbench/partners",
                headers=headers,
                json={
                    "enterprise_id": str(owner_enterprise),
                    "target_enterprise_id": str(listed_enterprise),
                    "note": "Follow up after directory opt-out",
                },
            )
            assert updated_note.status_code == 201, updated_note.text
            partners = client.get(
                "/api/v1/workbench/partners",
                params={"enterprise_id": str(owner_enterprise)},
                headers=headers,
            )
            assert partners.json()["items"][0]["note"] == "Follow up after directory opt-out"
            assert partners.json()["items"][0]["legal_name"] is None

            hidden_detail = client.get(
                f"/api/v1/workbench/partners/{listed_enterprise}",
                params={"enterprise_id": str(owner_enterprise)},
                headers=headers,
            )
            assert hidden_detail.status_code == 200, hidden_detail.text
            assert hidden_detail.json()["legal_name"] is None
            assert hidden_detail.json()["registered_city"] is None
            assert hidden_detail.json()["products"] == []
            assert hidden_detail.json()["note"] == "Follow up after directory opt-out"

            removed = client.delete(
                f"/api/v1/workbench/partners/{listed_enterprise}",
                params={"enterprise_id": str(owner_enterprise)},
                headers=headers,
            )
            assert removed.status_code == 204
            unavailable_detail = client.get(
                f"/api/v1/workbench/partners/{listed_enterprise}",
                params={"enterprise_id": str(owner_enterprise)},
                headers=headers,
            )
            assert unavailable_detail.status_code == 404

            denied = client.get(
                "/api/v1/workbench/search",
                params={
                    "enterprise_id": str(private_enterprise),
                    "q": "Private",
                    "entity_type": "enterprise",
                },
                headers=headers,
            )
            assert denied.status_code == 403
    finally:
        with engine.begin() as connection:
            if enterprise_ids:
                connection.execute(
                    text(
                        """
                        DELETE FROM enterprise_partner_bookmark
                        WHERE owner_enterprise_id = ANY(CAST(:ids AS uuid[]))
                           OR target_enterprise_id = ANY(CAST(:ids AS uuid[]))
                        """
                    ),
                    {"ids": enterprise_ids},
                )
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
                    text("DELETE FROM factory_equipment_profile WHERE factory_profile_id = ANY(CAST(:factory_ids AS uuid[]))"),
                    {"factory_ids": factory_ids},
                )
                connection.execute(
                    text("DELETE FROM factory_capacity_record WHERE factory_profile_id = ANY(CAST(:factory_ids AS uuid[]))"),
                    {"factory_ids": factory_ids},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM product_factory_relation
                        WHERE factory_profile_id = ANY(CAST(:factory_ids AS uuid[]))
                        """
                    ),
                    {"factory_ids": factory_ids},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM product
                        WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))
                        """
                    ),
                    {"ids": enterprise_ids},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM enterprise_business_type
                        WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))
                        """
                    ),
                    {"ids": enterprise_ids},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM factory_profile_facility
                        WHERE factory_profile_id = ANY(CAST(:factory_ids AS uuid[]))
                        """
                    ),
                    {"factory_ids": factory_ids},
                )
                connection.execute(
                    text("DELETE FROM facility WHERE id = ANY(CAST(:facility_ids AS uuid[]))"),
                    {"facility_ids": facility_ids},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM enterprise_factory_relation
                        WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))
                        """
                    ),
                    {"ids": enterprise_ids},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM factory_profile
                        WHERE id = ANY(CAST(:factory_ids AS uuid[]))
                        """
                    ),
                    {"factory_ids": factory_ids},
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

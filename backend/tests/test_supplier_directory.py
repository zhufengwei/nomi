from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_supplier_directory_is_opt_in_read_only(monkeypatch) -> None:
    suffix = uuid4()
    subjects = {
        "buyer-token": f"directory-buyer-{suffix}",
        "seller-token": f"directory-seller-{suffix}",
        "silent-token": f"directory-silent-{suffix}",
        "private-token": f"directory-private-{suffix}",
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
    listed_product_id = None
    silent_product_id = None
    private_product_id = None

    try:
        with TestClient(create_app()) as client:
            buyer = client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer buyer-token"}
            )
            seller = client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer seller-token"}
            )
            silent = client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer silent-token"}
            )
            private = client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer private-token"}
            )
            assert (
                buyer.status_code
                == seller.status_code
                == silent.status_code
                == private.status_code
                == 200
            )

            with engine.begin() as connection:
                seller_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise
                            (legal_name, country_code, registered_city,
                             registered_admin_area_1, profile_description)
                        VALUES
                            ('Directory Listed Manufacturer', 'CN', 'Huzhou',
                             'Zhejiang', 'Listed supplier profile')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                silent_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise
                            (legal_name, country_code, registered_city)
                        VALUES
                            ('Directory Silent Products Enterprise', 'CN', 'Ningbo')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                private_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise
                            (legal_name, country_code, registered_city)
                        VALUES
                            ('Directory Private Enterprise', 'CN', 'Huzhou')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_ids.extend(
                    [
                        str(seller_enterprise),
                        str(silent_enterprise),
                        str(private_enterprise),
                    ]
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_business_type
                            (enterprise_id, business_type)
                        VALUES
                            (:seller, 'manufacturer'),
                            (:seller, 'brand_owner'),
                            (:silent, 'trader'),
                            (:private, 'trader')
                        """
                    ),
                    {
                        "seller": seller_enterprise,
                        "silent": silent_enterprise,
                        "private": private_enterprise,
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_directory_profile
                            (enterprise_id, visibility_scope, searchable_fields,
                             updated_by_account_id)
                        VALUES
                            (:seller, 'platform',
                             '["name", "business_types", "products"]'::jsonb,
                             CAST(:seller_account AS uuid)),
                            (:silent, 'platform',
                             '["name"]'::jsonb,
                             CAST(:silent_account AS uuid))
                        """
                    ),
                    {
                        "seller": seller_enterprise,
                        "silent": silent_enterprise,
                        "seller_account": seller.json()["id"],
                        "silent_account": silent.json()["id"],
                    },
                )

                factory_id = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile
                            (profile_name, profile_description)
                        VALUES
                            ('Directory Shared Factory', 'OEM/ODM production site')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                seller_relation = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES (:seller, :factory_id, 'owner')
                        RETURNING id
                        """
                    ),
                    {"seller": seller_enterprise, "factory_id": factory_id},
                ).scalar_one()
                silent_relation = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES (:silent, :factory_id, 'partner')
                        RETURNING id
                        """
                    ),
                    {"silent": silent_enterprise, "factory_id": factory_id},
                ).scalar_one()
                private_relation = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES (:private, :factory_id, 'operator')
                        RETURNING id
                        """
                    ),
                    {"private": private_enterprise, "factory_id": factory_id},
                ).scalar_one()
                facility_id = connection.execute(
                    text(
                        """
                        INSERT INTO facility
                            (facility_name, facility_kind, country_code, city,
                             address_line, production_status)
                        VALUES
                            ('Directory Main Site', 'factory', 'CN', 'Huzhou',
                             'Industrial Park Road 1', 'operating')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile_facility
                            (factory_profile_id, facility_id, relation_type)
                        VALUES
                            (:factory_id, :facility_id, 'production_site')
                        """
                    ),
                    {"factory_id": factory_id, "facility_id": facility_id},
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_equipment_profile
                            (factory_profile_id, facility_id, equipment_category,
                             equipment_name, quantity, equipment_status)
                        VALUES
                            (:factory_id, :facility_id, 'CNC machining',
                             'CNC Lathe', 3, 'in_use')
                        """
                    ),
                    {"factory_id": factory_id, "facility_id": facility_id},
                )

                listed_product_id = connection.execute(
                    text(
                        """
                        INSERT INTO product
                            (enterprise_id, product_name, description, brand_name)
                        VALUES
                            (:seller, 'Directory Listed Product',
                             'Public product description', 'Nomi Demo Brand')
                        RETURNING id
                        """
                    ),
                    {"seller": seller_enterprise},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO product_factory_relation
                            (enterprise_id, product_id, factory_profile_id,
                             production_relation_type, enterprise_factory_relation_id)
                        VALUES (:seller, :product_id, :factory_id, 'oem', :relation_id)
                        """
                    ),
                    {
                        "seller": seller_enterprise,
                        "product_id": listed_product_id,
                        "factory_id": factory_id,
                        "relation_id": seller_relation,
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO product_model
                            (product_id, model_code, model_name)
                        VALUES (:product_id, 'DM-100', 'Demo Model 100')
                        """
                    ),
                    {"product_id": listed_product_id},
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO product_moq
                            (product_id, minimum_quantity, unit_code)
                        VALUES (:product_id, 50, 'pieces')
                        """
                    ),
                    {"product_id": listed_product_id},
                )

                silent_product_id = connection.execute(
                    text(
                        """
                        INSERT INTO product
                            (enterprise_id, product_name)
                        VALUES (:silent, 'Directory Hidden Product')
                        RETURNING id
                        """
                    ),
                    {"silent": silent_enterprise},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO product_factory_relation
                            (enterprise_id, product_id, factory_profile_id,
                             production_relation_type, enterprise_factory_relation_id)
                        VALUES (:silent, :product_id, :factory_id, 'odm', :relation_id)
                        """
                    ),
                    {
                        "silent": silent_enterprise,
                        "product_id": silent_product_id,
                        "factory_id": factory_id,
                        "relation_id": silent_relation,
                    },
                )

                private_product_id = connection.execute(
                    text(
                        """
                        INSERT INTO product
                            (enterprise_id, product_name)
                        VALUES (:private, 'Shared Private Product')
                        RETURNING id
                        """
                    ),
                    {"private": private_enterprise},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO product_factory_relation
                            (enterprise_id, product_id, factory_profile_id,
                             production_relation_type, enterprise_factory_relation_id)
                        VALUES (:private, :product_id, :factory_id,
                                'self_manufactured', :relation_id)
                        """
                    ),
                    {
                        "private": private_enterprise,
                        "product_id": private_product_id,
                        "factory_id": factory_id,
                        "relation_id": private_relation,
                    },
                )

            buyer_headers = {"Authorization": "Bearer buyer-token"}

            assert client.get("/api/v1/directory/enterprises").status_code == 401

            enterprises = client.get(
                "/api/v1/directory/enterprises", headers=buyer_headers
            )
            assert enterprises.status_code == 200, enterprises.text
            assert enterprises.json()["total"] == 2
            listed = enterprises.json()["items"][0]
            assert listed["legal_name"] == "Directory Listed Manufacturer"
            assert listed["business_types"] == ["brand_owner", "manufacturer"]
            # location was not opted into the searchable/display fields.
            assert listed["registered_city"] is None
            silent_listed = enterprises.json()["items"][1]
            assert silent_listed["legal_name"] == "Directory Silent Products Enterprise"
            assert silent_listed["business_types"] == []
            # P2: product count follows the products display switch.
            assert listed["product_count"] == 1
            assert silent_listed["product_count"] is None

            # F-2: filtering by a business type cannot probe enterprises that
            # did not opt into business_types.
            by_type = client.get(
                "/api/v1/directory/enterprises",
                params={"business_type": "manufacturer"},
                headers=buyer_headers,
            )
            assert by_type.json()["total"] == 1
            hidden_type = client.get(
                "/api/v1/directory/enterprises",
                params={"business_type": "trader"},
                headers=buyer_headers,
            )
            assert hidden_type.json()["total"] == 0

            by_name = client.get(
                "/api/v1/directory/enterprises",
                params={"q": "Listed Manufacturer"},
                headers=buyer_headers,
            )
            assert by_name.json()["total"] == 1
            by_hidden_city = client.get(
                "/api/v1/directory/enterprises",
                params={"q": "Huzhou"},
                headers=buyer_headers,
            )
            assert by_hidden_city.json()["total"] == 0
            by_private_name = client.get(
                "/api/v1/directory/enterprises",
                params={"q": "Private Enterprise"},
                headers=buyer_headers,
            )
            assert by_private_name.json()["total"] == 0

            detail = client.get(
                f"/api/v1/directory/enterprises/{seller_enterprise}",
                headers=buyer_headers,
            )
            assert detail.status_code == 200, detail.text
            assert detail.json()["factories"][0]["profile_name"] == "Directory Shared Factory"
            assert detail.json()["products"][0]["product_name"] == "Directory Listed Product"

            # F-1: enterprise detail must not embed products when the
            # enterprise did not opt into product display.
            silent_detail = client.get(
                f"/api/v1/directory/enterprises/{silent_enterprise}",
                headers=buyer_headers,
            )
            assert silent_detail.status_code == 200, silent_detail.text
            assert silent_detail.json()["products"] == []
            private_detail = client.get(
                f"/api/v1/directory/enterprises/{private_enterprise}",
                headers=buyer_headers,
            )
            assert private_detail.status_code == 404

            factories = client.get(
                "/api/v1/directory/factories", headers=buyer_headers
            )
            assert factories.status_code == 200, factories.text
            assert factories.json()["total"] == 2
            rows = {
                item["enterprise_name"]: item for item in factories.json()["items"]
            }
            assert rows["Directory Listed Manufacturer"]["relation_type"] == "owner"
            assert rows["Directory Listed Manufacturer"]["production_relation_types"] == [
                "oem"
            ]
            # F-3: the silent enterprise has a product relation, but its
            # products are not displayed, so no relation label leaks.
            assert rows["Directory Silent Products Enterprise"][
                "production_relation_types"
            ] == []

            by_oem = client.get(
                "/api/v1/directory/factories",
                params={"production_relation_type": "oem"},
                headers=buyer_headers,
            )
            assert by_oem.json()["total"] == 1
            by_odm = client.get(
                "/api/v1/directory/factories",
                params={"production_relation_type": "odm"},
                headers=buyer_headers,
            )
            assert by_odm.json()["total"] == 0
            by_self = client.get(
                "/api/v1/directory/factories",
                params={"production_relation_type": "self_manufactured"},
                headers=buyer_headers,
            )
            assert by_self.json()["total"] == 0

            factory_detail = client.get(
                f"/api/v1/directory/factories/{factory_id}", headers=buyer_headers
            )
            assert factory_detail.status_code == 200, factory_detail.text
            assert factory_detail.json()["facilities"][0]["city"] == "Huzhou"
            assert factory_detail.json()["equipment_categories"][0]["category"] == "CNC machining"
            enterprises_of_factory = {
                item["enterprise_id"]: item
                for item in factory_detail.json()["enterprises"]
            }
            assert set(enterprises_of_factory) == {
                str(seller_enterprise),
                str(silent_enterprise),
            }
            assert enterprises_of_factory[str(seller_enterprise)][
                "production_relation_types"
            ] == ["oem"]
            assert enterprises_of_factory[str(silent_enterprise)][
                "production_relation_types"
            ] == []

            products = client.get("/api/v1/directory/products", headers=buyer_headers)
            assert products.status_code == 200, products.text
            assert products.json()["total"] == 1
            assert products.json()["items"][0]["model_count"] == 1
            assert products.json()["items"][0]["factories"][0][
                "production_relation_type"
            ] == "oem"

            product_detail = client.get(
                f"/api/v1/directory/products/{listed_product_id}",
                headers=buyer_headers,
            )
            assert product_detail.status_code == 200, product_detail.text
            payload = product_detail.json()
            assert payload["models"][0]["model_code"] == "DM-100"
            assert payload["enterprise"]["legal_name"] == "Directory Listed Manufacturer"
            assert len(payload["moqs"]) == 1
            assert float(payload["moqs"][0]["minimum_quantity"]) == 50.0
            assert payload["moqs"][0]["unit_code"] == "pieces"
            assert payload["moqs"][0]["model_id"] is None
            assert payload["moqs"][0]["variant_id"] is None
            serialized = product_detail.text.lower()
            for forbidden in ("price", "tier", "contract", "customer_list"):
                assert forbidden not in serialized

            assert (
                client.get(
                    f"/api/v1/directory/products/{silent_product_id}",
                    headers=buyer_headers,
                ).status_code
                == 404
            )
            assert (
                client.get(
                    f"/api/v1/directory/products/{private_product_id}",
                    headers=buyer_headers,
                ).status_code
                == 404
            )
            hidden_search = client.get(
                "/api/v1/directory/products",
                params={"q": "Hidden"},
                headers=buyer_headers,
            )
            assert hidden_search.json()["total"] == 0

            assert (
                client.get(
                    "/api/v1/directory/enterprises",
                    params={"limit": 51},
                    headers=buyer_headers,
                ).status_code
                == 422
            )
            assert (
                client.get(
                    "/api/v1/directory/enterprises",
                    params={"sort": "price"},
                    headers=buyer_headers,
                ).status_code
                == 422
            )
            assert (
                client.get(
                    "/api/v1/directory/enterprises",
                    params={"q": "x"},
                    headers=buyer_headers,
                ).status_code
                == 422
            )
            assert (
                client.get(
                    "/api/v1/directory/enterprises",
                    params={"q": "%%"},
                    headers=buyer_headers,
                ).status_code
                == 200
            )
    finally:
        with engine.begin() as connection:
            if factory_id is not None:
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
            if listed_product_id is not None:
                connection.execute(
                    text("DELETE FROM product_moq WHERE product_id = :id"),
                    {"id": listed_product_id},
                )
                connection.execute(
                    text("DELETE FROM product_model WHERE product_id = :id"),
                    {"id": listed_product_id},
                )
            if facility_id is not None:
                connection.execute(
                    text("DELETE FROM facility WHERE id = :id"),
                    {"id": facility_id},
                )
            if factory_id is not None:
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = :id"),
                    {"id": factory_id},
                )
            if enterprise_ids:
                connection.execute(
                    text(
                        "DELETE FROM product WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"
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
                        "DELETE FROM enterprise_business_type "
                        "WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": enterprise_ids},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": enterprise_ids},
                )
        engine.dispose()

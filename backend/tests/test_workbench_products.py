from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_product_center_creates_models_specs_and_moq_without_price_fields(monkeypatch) -> None:
    subject = f"product-owner-{uuid4()}"
    other_subject = f"product-viewer-{uuid4()}"
    subjects = {
        "product-token": subject,
        "other-enterprise-token": other_subject,
    }

    def fake_verify(token, _settings):
        resolved_subject = subjects[token]
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=resolved_subject,
            email=f"{resolved_subject}@example.test",
            email_verified=True,
            display_name="Product Center Tester",
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
    enterprise_id = None
    other_enterprise_id = None
    factory_id = None
    facility_id = None
    product_id = None

    try:
        with TestClient(create_app()) as client:
            identity = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer product-token"},
            )
            assert identity.status_code == 200
            account_id = identity.json()["id"]
            other_identity = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer other-enterprise-token"},
            )
            assert other_identity.status_code == 200
            other_account_id = other_identity.json()["id"]

            with engine.begin() as connection:
                enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Product Center Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                other_enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES (:legal_name, 'CN')
                        RETURNING id
                        """
                    ),
                    {"legal_name": f"Other Product Enterprise {uuid4()}"},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:account_id AS uuid), :enterprise_id, 'owner', 'active', now()),
                            (CAST(:other_account_id AS uuid), :other_enterprise_id, 'owner', 'active', now())
                        """
                    ),
                    {
                        "account_id": account_id,
                        "enterprise_id": enterprise_id,
                        "other_account_id": other_account_id,
                        "other_enterprise_id": other_enterprise_id,
                    },
                )
                factory_id = connection.execute(
                    text("INSERT INTO factory_profile (profile_name) VALUES ('Product Factory') RETURNING id")
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES (:enterprise_id, :factory_id, 'owner')
                        """
                    ),
                    {"enterprise_id": enterprise_id, "factory_id": factory_id},
                )
                facility_id = connection.execute(
                    text(
                        """
                        INSERT INTO facility
                            (facility_name, facility_kind, country_code, city, address_line)
                        VALUES ('Product Factory Site', 'factory', 'CN', 'Huzhou', 'Industrial Road')
                        RETURNING id
                        """
                    )
                ).scalar_one()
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

            headers = {"Authorization": "Bearer product-token"}
            created = client.post(
                "/api/v1/workbench/products",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "product_name": "Industrial Sealing Ring",
                    "category_name": "Sealing Components",
                    "description": "Industrial elastomer sealing ring",
                    "material": "NBR",
                    "brand_name": "NOMI",
                    "factory_relations": [
                        {
                            "factory_id": str(factory_id),
                            "production_relation_type": "self_manufactured",
                        }
                    ],
                    "models": [
                        {
                            "model_code": "SR-100",
                            "model_name": "Standard model",
                            "variants": [
                                {
                                    "variant_code": "SR-100-10",
                                    "variant_name": "10 mm",
                                    "specifications": [
                                        {
                                            "attribute_name": "Inner diameter",
                                            "attribute_value": "10",
                                            "unit_code": "mm",
                                        },
                                        {
                                            "attribute_name": "Material hardness",
                                            "attribute_value": "70",
                                            "unit_code": "Shore A",
                                        },
                                    ],
                                }
                            ],
                        }
                    ],
                    "moqs": [
                        {
                            "model_index": 0,
                            "variant_index": 0,
                            "minimum_quantity": 100,
                            "unit_code": "pieces",
                            "note": "Per selected variant",
                        }
                    ],
                },
            )
            assert created.status_code == 201, created.text
            product_id = created.json()["product_id"]

            detail = client.get(
                f"/api/v1/workbench/products/{product_id}",
                params={"enterprise_id": str(enterprise_id)},
                headers=headers,
            )
            assert detail.status_code == 200, detail.text
            body = detail.json()
            assert body["product_name"] == "Industrial Sealing Ring"
            assert body["material"] == "NBR"
            assert body["categories"][0]["category_name"] == "Sealing Components"
            assert body["factories"][0]["factory_id"] == str(factory_id)
            assert body["models"][0]["variants"][0]["specifications"][0]["attribute_name"] == (
                "Inner diameter"
            )
            assert str(body["moqs"][0]["minimum_quantity"]) == "100.000000"
            assert "price_tiers" not in body
            assert "price_tier_count" not in body
            for forbidden in ("price", "currency", "amount"):
                assert not [key for key in body if forbidden in key.lower()], forbidden
            with engine.begin() as connection:
                stored_price_tiers = connection.execute(
                    text(
                        "SELECT count(*) FROM product_price_tier WHERE product_id = CAST(:id AS uuid)"
                    ),
                    {"id": product_id},
                ).scalar_one()
            assert stored_price_tiers == 0

            listed = client.get(
                "/api/v1/workbench/products",
                params={"enterprise_id": str(enterprise_id)},
                headers=headers,
            )
            assert listed.status_code == 200
            assert listed.json()["items"][0]["product_id"] == product_id
            assert listed.json()["items"][0]["model_count"] == 1
            assert listed.json()["items"][0]["moq_count"] == 1
            assert "price_tier_count" not in listed.json()["items"][0]
            assert not [
                key for key in listed.json()["items"][0] if "price" in key.lower()
            ]

            updated = client.put(
                f"/api/v1/workbench/products/{product_id}",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "product_name": "Industrial Sealing Ring V2",
                    "category_name": "Industrial Seals",
                    "description": "Updated description",
                    "material": "EPDM",
                    "brand_name": "NOMI",
                },
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["product_name"] == "Industrial Sealing Ring V2"

            # MOQ-only contract: price data must be rejected on every product write path.
            price_create = client.post(
                "/api/v1/workbench/products",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "product_name": "Product With Price",
                    "factory_relations": [
                        {
                            "factory_id": str(factory_id),
                            "production_relation_type": "self_manufactured",
                        }
                    ],
                    "price_tiers": [
                        {
                            "minimum_quantity": 10,
                            "currency_code": "USD",
                            "price_amount": "2.50",
                            "price_unit_code": "piece",
                        }
                    ],
                },
            )
            assert price_create.status_code == 422, price_create.text

            price_update = client.put(
                f"/api/v1/workbench/products/{product_id}",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "product_name": "Product With Price",
                    "category_name": None,
                    "description": None,
                    "material": None,
                    "brand_name": None,
                    "price_tiers": [],
                },
            )
            assert price_update.status_code == 422, price_update.text

            current_version = client.get(
                f"/api/v1/workbench/products/{product_id}",
                params={"enterprise_id": str(enterprise_id)},
                headers=headers,
            ).json()["configuration_version"]
            price_terms = client.put(
                f"/api/v1/workbench/products/{product_id}/commercial-terms",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "expected_configuration_version": current_version,
                    "moqs": [],
                    "price_tiers": [
                        {
                            "minimum_quantity": 10,
                            "currency_code": "USD",
                            "price_amount": "2.50",
                            "price_unit_code": "piece",
                        }
                    ],
                },
            )
            assert price_terms.status_code == 422, price_terms.text
            unchanged = client.get(
                f"/api/v1/workbench/products/{product_id}",
                params={"enterprise_id": str(enterprise_id)},
                headers=headers,
            ).json()
            assert unchanged["configuration_version"] == current_version
            assert "price_tiers" not in unchanged

            # A member of another enterprise must not enumerate or address this product.
            other_headers = {"Authorization": "Bearer other-enterprise-token"}
            other_listed = client.get(
                "/api/v1/workbench/products",
                params={"enterprise_id": str(other_enterprise_id)},
                headers=other_headers,
            )
            assert other_listed.status_code == 200
            assert other_listed.json()["items"] == []
            cross_tenant_detail = client.get(
                f"/api/v1/workbench/products/{product_id}",
                params={"enterprise_id": str(other_enterprise_id)},
                headers=other_headers,
            )
            assert cross_tenant_detail.status_code == 404, cross_tenant_detail.text
            cross_tenant_update = client.put(
                f"/api/v1/workbench/products/{product_id}",
                headers=other_headers,
                json={
                    "enterprise_id": str(other_enterprise_id),
                    "product_name": "Unauthorized overwrite",
                    "category_name": None,
                    "description": None,
                    "material": None,
                    "brand_name": None,
                },
            )
            assert cross_tenant_update.status_code == 404, cross_tenant_update.text

            invalid_factory = client.post(
                "/api/v1/workbench/products",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "product_name": "Invalid Factory Product",
                    "factory_relations": [
                        {
                            "factory_id": str(uuid4()),
                            "production_relation_type": "self_manufactured",
                        }
                    ],
                },
            )
            assert invalid_factory.status_code == 422
    finally:
        with engine.begin() as connection:
            if product_id:
                connection.execute(
                    text("DELETE FROM product_price_tier WHERE product_id = CAST(:id AS uuid)"),
                    {"id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product_moq WHERE product_id = CAST(:id AS uuid)"),
                    {"id": product_id},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM product_variant_specification
                        WHERE variant_id IN (
                            SELECT id FROM product_variant
                            WHERE product_id = CAST(:id AS uuid)
                        )
                        """
                    ),
                    {"id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product_variant WHERE product_id = CAST(:id AS uuid)"),
                    {"id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product_model WHERE product_id = CAST(:id AS uuid)"),
                    {"id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product_factory_relation WHERE product_id = CAST(:id AS uuid)"),
                    {"id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product_enterprise_category WHERE product_id = CAST(:id AS uuid)"),
                    {"id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product WHERE id = CAST(:id AS uuid)"),
                    {"id": product_id},
                )
            if enterprise_id:
                connection.execute(
                    text("DELETE FROM enterprise_product_category WHERE enterprise_id = :id"),
                    {"id": enterprise_id},
                )
            if factory_id:
                connection.execute(
                    text("DELETE FROM factory_profile_facility WHERE factory_profile_id = :id"),
                    {"id": factory_id},
                )
                if facility_id:
                    connection.execute(
                        text("DELETE FROM facility WHERE id = :id"),
                        {"id": facility_id},
                    )
                connection.execute(
                    text("DELETE FROM enterprise_factory_relation WHERE factory_profile_id = :id"),
                    {"id": factory_id},
                )
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = :id"),
                    {"id": factory_id},
                )
            if enterprise_id:
                connection.execute(
                    text("DELETE FROM enterprise_membership WHERE enterprise_id = :id"),
                    {"id": enterprise_id},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = :id"),
                    {"id": enterprise_id},
                )
            if other_enterprise_id:
                connection.execute(
                    text("DELETE FROM enterprise_membership WHERE enterprise_id = :id"),
                    {"id": other_enterprise_id},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = :id"),
                    {"id": other_enterprise_id},
                )
        engine.dispose()

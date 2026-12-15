import asyncio
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, text

from app.api.workbench_product_configuration import (
    ProductCommercialTermsUpdate,
    ProductStructureUpdate,
)
from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.db.session import dispose_engine
from app.main import create_app


def test_product_configuration_schemas_reject_invalid_terms() -> None:
    with pytest.raises(ValidationError):
        ProductCommercialTermsUpdate.model_validate(
            {
                "enterprise_id": str(uuid4()),
                "expected_configuration_version": 1,
                "price_tiers": [
                    {
                        "minimum_quantity": 100,
                        "currency_code": "USD",
                        "price_amount": "5",
                        "price_unit_code": "pcs",
                    }
                ],
            }
        )

    with pytest.raises(ValidationError):
        ProductCommercialTermsUpdate.model_validate(
            {
                "enterprise_id": str(uuid4()),
            }
        )

    with pytest.raises(ValidationError):
        ProductCommercialTermsUpdate.model_validate(
            {
                "enterprise_id": str(uuid4()),
                "expected_configuration_version": 0,
            }
        )


def test_product_structure_requires_positive_configuration_version() -> None:
    with pytest.raises(ValidationError):
        ProductStructureUpdate.model_validate(
            {
                "enterprise_id": str(uuid4()),
                "expected_configuration_version": 0,
                "factory_relations": [
                    {"factory_id": str(uuid4()), "production_relation_type": "self_manufactured"}
                ],
                "models": [],
            }
        )


def test_product_configuration_routes_are_registered() -> None:
    paths = set(create_app().openapi()["paths"])
    assert "/api/v1/workbench/products/{product_id}/structure" in paths
    assert "/api/v1/workbench/products/{product_id}/commercial-terms" in paths


def test_product_structure_and_commercial_terms_lifecycle(monkeypatch) -> None:
    suffix = uuid4()
    token = "product-configuration-owner-token"
    subject = f"product-configuration-owner-{suffix}"

    def fake_verify(_token, _settings):
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name=subject,
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
    enterprise_id = None
    factory_id = None
    product_id = None
    model_id = None
    variant_id = None

    try:
        with TestClient(create_app()) as client:
            account = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert account.status_code == 200
            headers = {"Authorization": f"Bearer {token}"}

            with engine.begin() as connection:
                enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Product Configuration Test Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:account_id AS uuid), :enterprise_id, 'owner', 'active', now())
                        """
                    ),
                    {"account_id": account.json()["id"], "enterprise_id": enterprise_id},
                )
                factory_id = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Product Configuration Factory')
                        RETURNING id
                        """
                    )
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
                product_id = connection.execute(
                    text(
                        """
                        INSERT INTO product (enterprise_id, product_name)
                        VALUES (:enterprise_id, 'Initial Product')
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": enterprise_id},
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
                        "product_id": product_id,
                        "factory_id": factory_id,
                        "enterprise_id": enterprise_id,
                    },
                )
                model_id = connection.execute(
                    text(
                        """
                        INSERT INTO product_model (product_id, model_code, model_name)
                        VALUES (:product_id, 'M-100', 'Original Model')
                        RETURNING id
                        """
                    ),
                    {"product_id": product_id},
                ).scalar_one()
                variant_id = connection.execute(
                    text(
                        """
                        INSERT INTO product_variant
                            (product_id, model_id, variant_code, variant_name)
                        VALUES (:product_id, :model_id, 'V-100', 'Original Variant')
                        RETURNING id
                        """
                    ),
                    {"product_id": product_id, "model_id": model_id},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO product_variant_specification
                            (variant_id, attribute_name, attribute_value, unit_code)
                        VALUES (:variant_id, 'Diameter', '10', 'mm')
                        """
                    ),
                    {"variant_id": variant_id},
                )
                connection.execute(
                    text(
                        """
                        UPDATE product
                        SET updated_at = TIMESTAMPTZ '2026-12-10 10:00:00.123456+00'
                        WHERE id = :product_id
                        """
                    ),
                    {"product_id": product_id},
                )

            detail_url = f"/api/v1/workbench/products/{product_id}"
            params = {"enterprise_id": str(enterprise_id)}
            initial = client.get(detail_url, params=params, headers=headers)
            assert initial.status_code == 200, initial.text
            initial_configuration_version = initial.json()["configuration_version"]
            assert initial_configuration_version == 1

            structure = client.put(
                f"{detail_url}/structure",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "expected_configuration_version": initial_configuration_version,
                    "factory_relations": [
                        {
                            "factory_id": str(factory_id),
                            "production_relation_type": "self_manufactured",
                        }
                    ],
                    "models": [
                        {
                            "model_id": str(model_id),
                            "model_code": "M-100",
                            "model_name": "Revised Model",
                            "variants": [
                                {
                                    "variant_id": str(variant_id),
                                    "variant_code": "V-100",
                                    "variant_name": "Revised Variant",
                                    "specifications": [
                                        {
                                            "attribute_name": "Diameter",
                                            "attribute_value": "12",
                                            "unit_code": "mm",
                                            "sort_order": 0,
                                        },
                                        {
                                            "attribute_name": "Material",
                                            "attribute_value": "Stainless Steel",
                                            "unit_code": None,
                                            "sort_order": 1,
                                        },
                                    ],
                                }
                            ],
                        }
                    ],
                },
            )
            assert structure.status_code == 200, structure.text
            assert structure.json()["models"][0]["model_name"] == "Revised Model"
            structure_configuration_version = structure.json()["configuration_version"]
            assert structure_configuration_version == initial_configuration_version + 1

            terms = client.put(
                f"{detail_url}/commercial-terms",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "expected_configuration_version": structure_configuration_version,
                    "moqs": [
                        {
                            "model_id": str(model_id),
                            "variant_id": str(variant_id),
                            "minimum_quantity": 100,
                            "unit_code": "pcs",
                            "note": "Initial production minimum",
                        }
                    ],
                },
            )
            assert terms.status_code == 200, terms.text
            terms_configuration_version = terms.json()["configuration_version"]
            assert terms_configuration_version == structure_configuration_version + 1

            updated = client.get(detail_url, params=params, headers=headers)
            assert updated.status_code == 200
            assert updated.json()["configuration_version"] == terms_configuration_version
            assert updated.json()["models"][0]["variants"][0]["specifications"][0][
                "attribute_value"
            ] == "12"
            assert len(updated.json()["moqs"]) == 1
            assert "price_tiers" not in terms.json()
            assert "price_tiers" not in updated.json()
            assert not [key for key in updated.json() if "price" in key.lower()]
            with engine.begin() as connection:
                stored_price_tiers = connection.execute(
                    text("SELECT count(*) FROM product_price_tier WHERE product_id = :product_id"),
                    {"product_id": product_id},
                ).scalar_one()
            assert stored_price_tiers == 0

            stale = client.put(
                f"{detail_url}/structure",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "expected_configuration_version": initial_configuration_version,
                    "factory_relations": [
                        {
                            "factory_id": str(factory_id),
                            "production_relation_type": "self_manufactured",
                        }
                    ],
                    "models": [],
                },
            )
            assert stale.status_code == 409

            protected_delete = client.put(
                f"{detail_url}/structure",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "expected_configuration_version": terms_configuration_version,
                    "factory_relations": [
                        {
                            "factory_id": str(factory_id),
                            "production_relation_type": "self_manufactured",
                        }
                    ],
                    "models": [
                        {
                            "model_id": str(model_id),
                            "model_code": "M-100",
                            "model_name": "Revised Model",
                            "variants": [],
                        }
                    ],
                },
            )
            assert protected_delete.status_code == 409
    finally:
        if product_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM product_price_tier WHERE product_id = :product_id"),
                    {"product_id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product_moq WHERE product_id = :product_id"),
                    {"product_id": product_id},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM product_variant_specification
                        WHERE variant_id IN (SELECT id FROM product_variant WHERE product_id = :product_id)
                        """
                    ),
                    {"product_id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product_variant WHERE product_id = :product_id"),
                    {"product_id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product_model WHERE product_id = :product_id"),
                    {"product_id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product_factory_relation WHERE product_id = :product_id"),
                    {"product_id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product WHERE id = :product_id"),
                    {"product_id": product_id},
                )
        if factory_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM enterprise_factory_relation WHERE factory_profile_id = :factory_id"),
                    {"factory_id": factory_id},
                )
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = :factory_id"),
                    {"factory_id": factory_id},
                )
        if enterprise_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM enterprise_membership WHERE enterprise_id = :enterprise_id"),
                    {"enterprise_id": enterprise_id},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = :enterprise_id"),
                    {"enterprise_id": enterprise_id},
                )
        engine.dispose()


def test_concurrent_product_structure_updates_allow_one_winner(monkeypatch) -> None:
    suffix = uuid4()
    token = "product-configuration-concurrency-token"
    subject = f"product-configuration-concurrency-{suffix}"

    def fake_verify(_token, _settings):
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name=subject,
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
    enterprise_id = None
    factory_id = None
    product_id = None
    headers = {"Authorization": f"Bearer {token}"}

    async def race_two_structure_updates() -> tuple[list[int], int]:
        nonlocal enterprise_id, factory_id, product_id
        # Both requests share one event loop and one application instance, so
        # the async engine/pool is never used from a foreign event loop. Each
        # request still gets its own AsyncSession from the dependency.
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        try:
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                account = await client.get("/api/v1/auth/me", headers=headers)
                assert account.status_code == 200
                with engine.begin() as connection:
                    enterprise_id = connection.execute(
                        text(
                            """
                            INSERT INTO enterprise (legal_name, country_code)
                            VALUES ('Concurrent Product Enterprise', 'CN')
                            RETURNING id
                            """
                        )
                    ).scalar_one()
                    connection.execute(
                        text(
                            """
                            INSERT INTO enterprise_membership
                                (user_account_id, enterprise_id, membership_role,
                                 membership_status, joined_at)
                            VALUES
                                (CAST(:account_id AS uuid), :enterprise_id, 'owner', 'active', now())
                            """
                        ),
                        {"account_id": account.json()["id"], "enterprise_id": enterprise_id},
                    )
                    factory_id = connection.execute(
                        text(
                            """
                            INSERT INTO factory_profile (profile_name)
                            VALUES ('Concurrent Product Factory')
                            RETURNING id
                            """
                        )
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
                    product_id = connection.execute(
                        text(
                            """
                            INSERT INTO product (enterprise_id, product_name)
                            VALUES (:enterprise_id, 'Concurrent Product')
                            RETURNING id
                            """
                        ),
                        {"enterprise_id": enterprise_id},
                    ).scalar_one()

                detail_url = f"/api/v1/workbench/products/{product_id}"
                params = {"enterprise_id": str(enterprise_id)}
                initial = await client.get(detail_url, params=params, headers=headers)
                assert initial.status_code == 200, initial.text
                expected_version = initial.json()["configuration_version"]
                payload = {
                    "enterprise_id": str(enterprise_id),
                    "expected_configuration_version": expected_version,
                    "factory_relations": [
                        {
                            "factory_id": str(factory_id),
                            "production_relation_type": "self_manufactured",
                        }
                    ],
                    "models": [],
                }
                barrier = asyncio.Barrier(2)

                async def attempt_update() -> int:
                    await barrier.wait()
                    response = await client.put(
                        f"{detail_url}/structure",
                        headers=headers,
                        json=payload,
                    )
                    return response.status_code

                status_codes = sorted(
                    await asyncio.gather(attempt_update(), attempt_update())
                )
                return status_codes, expected_version
        finally:
            # The test owns this loop's async engine; leave no connection bound
            # to a closed loop for the rest of the suite.
            await dispose_engine()

    try:
        status_codes, expected_version = asyncio.run(race_two_structure_updates())

        assert status_codes == [200, 409]
        with engine.begin() as connection:
            final_version = connection.execute(
                text(
                    "SELECT configuration_version FROM product WHERE id = :product_id"
                ),
                {"product_id": product_id},
            ).scalar_one()
            relation_count = connection.execute(
                text(
                    "SELECT count(*) FROM product_factory_relation WHERE product_id = :product_id"
                ),
                {"product_id": product_id},
            ).scalar_one()
        assert final_version == expected_version + 1
        assert relation_count == 1
    finally:
        if product_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM product_factory_relation WHERE product_id = :product_id"),
                    {"product_id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product WHERE id = :product_id"),
                    {"product_id": product_id},
                )
        if factory_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM enterprise_factory_relation WHERE factory_profile_id = :factory_id"),
                    {"factory_id": factory_id},
                )
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = :factory_id"),
                    {"factory_id": factory_id},
                )
        if enterprise_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM enterprise_membership WHERE enterprise_id = :enterprise_id"),
                    {"enterprise_id": enterprise_id},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = :enterprise_id"),
                    {"enterprise_id": enterprise_id},
                )
        engine.dispose()


def test_structure_delete_guard_preserves_legacy_price_tier_references(monkeypatch) -> None:
    suffix = uuid4()
    token = "product-configuration-legacy-tier-token"
    subject = f"product-configuration-legacy-tier-{suffix}"

    def fake_verify(_token, _settings):
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name=subject,
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
    enterprise_id = None
    factory_id = None
    product_id = None
    model_id = None
    variant_id = None

    try:
        with TestClient(create_app()) as client:
            account = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert account.status_code == 200
            headers = {"Authorization": f"Bearer {token}"}

            with engine.begin() as connection:
                enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Legacy Price Tier Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:account_id AS uuid), :enterprise_id, 'owner', 'active', now())
                        """
                    ),
                    {"account_id": account.json()["id"], "enterprise_id": enterprise_id},
                )
                factory_id = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Legacy Price Tier Factory')
                        RETURNING id
                        """
                    )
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
                product_id = connection.execute(
                    text(
                        """
                        INSERT INTO product (enterprise_id, product_name)
                        VALUES (:enterprise_id, 'Legacy Price Tier Product')
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": enterprise_id},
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
                        "product_id": product_id,
                        "factory_id": factory_id,
                        "enterprise_id": enterprise_id,
                    },
                )
                model_id = connection.execute(
                    text(
                        """
                        INSERT INTO product_model (product_id, model_code, model_name)
                        VALUES (:product_id, 'M-LEGACY', 'Legacy Referenced Model')
                        RETURNING id
                        """
                    ),
                    {"product_id": product_id},
                ).scalar_one()
                variant_id = connection.execute(
                    text(
                        """
                        INSERT INTO product_variant
                            (product_id, model_id, variant_code, variant_name)
                        VALUES (:product_id, :model_id, 'V-LEGACY', 'Legacy Referenced Variant')
                        RETURNING id
                        """
                    ),
                    {"product_id": product_id, "model_id": model_id},
                ).scalar_one()
                # Deprecated legacy rows still referenced by RESTRICT foreign keys.
                connection.execute(
                    text(
                        """
                        INSERT INTO product_price_tier
                            (product_id, model_id, variant_id, minimum_quantity,
                             currency_code, price_amount, price_unit_code)
                        VALUES
                            (:product_id, :model_id, NULL, 100, 'USD', 1.5, 'pcs'),
                            (:product_id, :model_id, :variant_id, 500, 'USD', 1.25, 'pcs')
                        """
                    ),
                    {
                        "product_id": product_id,
                        "model_id": model_id,
                        "variant_id": variant_id,
                    },
                )

            detail_url = f"/api/v1/workbench/products/{product_id}"
            params = {"enterprise_id": str(enterprise_id)}
            initial = client.get(detail_url, params=params, headers=headers)
            assert initial.status_code == 200, initial.text
            version = initial.json()["configuration_version"]

            remove_variant = client.put(
                f"{detail_url}/structure",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "expected_configuration_version": version,
                    "factory_relations": [
                        {
                            "factory_id": str(factory_id),
                            "production_relation_type": "self_manufactured",
                        }
                    ],
                    "models": [
                        {
                            "model_id": str(model_id),
                            "model_code": "M-LEGACY",
                            "model_name": "Legacy Referenced Model",
                            "variants": [],
                        }
                    ],
                },
            )
            assert remove_variant.status_code == 409, remove_variant.text
            assert "price-tier" in remove_variant.json()["detail"]
            assert "1.25" not in remove_variant.text
            assert "USD" not in remove_variant.text

            remove_model = client.put(
                f"{detail_url}/structure",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "expected_configuration_version": version,
                    "factory_relations": [
                        {
                            "factory_id": str(factory_id),
                            "production_relation_type": "self_manufactured",
                        }
                    ],
                    "models": [],
                },
            )
            assert remove_model.status_code == 409, remove_model.text
            assert "price-tier" in remove_model.json()["detail"]

            with engine.begin() as connection:
                counts = connection.execute(
                    text(
                        """
                        SELECT
                            (SELECT count(*) FROM product_model WHERE product_id = :product_id),
                            (SELECT count(*) FROM product_variant WHERE product_id = :product_id),
                            (SELECT count(*) FROM product_price_tier
                             WHERE product_id = :product_id)
                        """
                    ),
                    {"product_id": product_id},
                ).one()
                current_version = connection.execute(
                    text("SELECT configuration_version FROM product WHERE id = :product_id"),
                    {"product_id": product_id},
                ).scalar_one()
            assert tuple(counts) == (1, 1, 2)
            assert current_version == version
    finally:
        if product_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM product_price_tier WHERE product_id = :product_id"),
                    {"product_id": product_id},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM product_variant_specification
                        WHERE variant_id IN (SELECT id FROM product_variant WHERE product_id = :product_id)
                        """
                    ),
                    {"product_id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product_variant WHERE product_id = :product_id"),
                    {"product_id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product_model WHERE product_id = :product_id"),
                    {"product_id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product_factory_relation WHERE product_id = :product_id"),
                    {"product_id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product WHERE id = :product_id"),
                    {"product_id": product_id},
                )
        if factory_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "DELETE FROM enterprise_factory_relation WHERE factory_profile_id = :factory_id"
                    ),
                    {"factory_id": factory_id},
                )
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = :factory_id"),
                    {"factory_id": factory_id},
                )
        if enterprise_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM enterprise_membership WHERE enterprise_id = :enterprise_id"),
                    {"enterprise_id": enterprise_id},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = :enterprise_id"),
                    {"enterprise_id": enterprise_id},
                )
        engine.dispose()

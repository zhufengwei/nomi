"""Backend contract tests for partner-factory production relations (F-01)."""

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app

RELATION_ERROR = "cannot be declared as self_manufactured"


def test_partner_factory_cannot_be_declared_self_manufactured(monkeypatch) -> None:
    subject = f"product-contract-owner-{uuid4()}"

    def fake_verify(_token, _settings):
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name="Product Contract Tester",
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
    enterprise_id = None
    factory_id = None
    product_id = None

    try:
        with TestClient(create_app()) as client:
            identity = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer contract-token"},
            )
            assert identity.status_code == 200
            account_id = identity.json()["id"]

            with engine.begin() as connection:
                enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Product Contract Enterprise', 'CN')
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
                        VALUES (CAST(:account_id AS uuid), :enterprise_id,
                                'owner', 'active', now())
                        """
                    ),
                    {"account_id": account_id, "enterprise_id": enterprise_id},
                )
                factory_id = connection.execute(
                    text(
                        "INSERT INTO factory_profile (profile_name) "
                        "VALUES ('Partner Factory') RETURNING id"
                    )
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES (:enterprise_id, :factory_id, 'partner')
                        """
                    ),
                    {"enterprise_id": enterprise_id, "factory_id": factory_id},
                )

            headers = {"Authorization": "Bearer contract-token"}
            base_payload = {
                "enterprise_id": str(enterprise_id),
                "product_name": "Partner Produced Stool",
                "factory_relations": [
                    {
                        "factory_id": str(factory_id),
                        "production_relation_type": "self_manufactured",
                    }
                ],
                "models": [],
            }

            missing_type = client.post(
                "/api/v1/workbench/products",
                headers=headers,
                json={
                    **base_payload,
                    "factory_relations": [{"factory_id": str(factory_id)}],
                },
            )
            assert missing_type.status_code == 422, missing_type.text

            self_manufactured = client.post(
                "/api/v1/workbench/products",
                headers=headers,
                json=base_payload,
            )
            assert self_manufactured.status_code == 422, self_manufactured.text
            assert RELATION_ERROR in self_manufactured.json()["detail"]

            accepted = client.post(
                "/api/v1/workbench/products",
                headers=headers,
                json={
                    **base_payload,
                    "factory_relations": [
                        {
                            "factory_id": str(factory_id),
                            "production_relation_type": "oem",
                        }
                    ],
                },
            )
            assert accepted.status_code == 201, accepted.text
            product_id = accepted.json()["product_id"]

            structure_blocked = client.put(
                f"/api/v1/workbench/products/{product_id}/structure",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "expected_configuration_version": 1,
                    "factory_relations": [
                        {
                            "factory_id": str(factory_id),
                            "production_relation_type": "self_manufactured",
                        }
                    ],
                    "models": [],
                },
            )
            assert structure_blocked.status_code == 422, structure_blocked.text
            assert RELATION_ERROR in structure_blocked.json()["detail"]

            structure_accepted = client.put(
                f"/api/v1/workbench/products/{product_id}/structure",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "expected_configuration_version": 1,
                    "factory_relations": [
                        {
                            "factory_id": str(factory_id),
                            "production_relation_type": "oem",
                        }
                    ],
                    "models": [],
                },
            )
            assert structure_accepted.status_code == 200, structure_accepted.text
            assert (
                structure_accepted.json()["factory_relations"][0][
                    "production_relation_type"
                ]
                == "oem"
            )
    finally:
        if enterprise_id is not None:
            with engine.begin() as connection:
                if product_id is not None:
                    connection.execute(
                        text("DELETE FROM product_factory_relation WHERE product_id = :id"),
                        {"id": product_id},
                    )
                    connection.execute(
                        text("DELETE FROM product WHERE id = :id"),
                        {"id": product_id},
                    )
                connection.execute(
                    text(
                        "DELETE FROM enterprise_factory_relation "
                        "WHERE factory_profile_id = :id"
                    ),
                    {"id": factory_id},
                )
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = :id"),
                    {"id": factory_id},
                )
                connection.execute(
                    text("DELETE FROM enterprise_membership WHERE enterprise_id = :id"),
                    {"id": enterprise_id},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = :id"),
                    {"id": enterprise_id},
                )
        engine.dispose()

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_group_production_end_to_end_lifecycle(monkeypatch) -> None:
    suffix = uuid4()
    subjects = {
        "group-owner-token": f"group-owner-{suffix}",
        "group-buyer-token": f"group-buyer-{suffix}",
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
    product_id = None
    group_id = None

    try:
        with TestClient(create_app()) as client:
            owner = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer group-owner-token"},
            )
            buyer = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer group-buyer-token"},
            )
            assert owner.status_code == 200
            assert buyer.status_code == 200
            owner_headers = {"Authorization": "Bearer group-owner-token"}
            buyer_headers = {"Authorization": "Bearer group-buyer-token"}

            with engine.begin() as connection:
                owner_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Group Production Owner', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                buyer_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Group Production Buyer', 'SG')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_ids.extend([str(owner_enterprise), str(buyer_enterprise)])
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:owner_id AS uuid), :owner_enterprise, 'owner', 'active', now()),
                            (CAST(:buyer_id AS uuid), :buyer_enterprise, 'owner', 'active', now())
                        """
                    ),
                    {
                        "owner_id": owner.json()["id"],
                        "owner_enterprise": owner_enterprise,
                        "buyer_id": buyer.json()["id"],
                        "buyer_enterprise": buyer_enterprise,
                    },
                )
                factory_id = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Group Production Factory')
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
                    {"enterprise_id": owner_enterprise, "factory_id": factory_id},
                )
                product_id = connection.execute(
                    text(
                        """
                        INSERT INTO product (enterprise_id, product_name)
                        VALUES (:enterprise_id, 'Precision Connector')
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
                        "product_id": product_id,
                        "factory_id": factory_id,
                        "enterprise_id": owner_enterprise,
                    },
                )

            created = client.post(
                "/api/v1/workbench/group-productions",
                headers=owner_headers,
                json={
                    "enterprise_id": str(owner_enterprise),
                    "factory_profile_id": str(factory_id),
                    "product_id": str(product_id),
                    "title": "Precision connector joint production",
                    "target_quantity": 100,
                    "minimum_quantity": 50,
                    "quantity_unit": "pieces",
                    "visibility_scope": "platform",
                },
            )
            assert created.status_code == 201, created.text
            group_id = created.json()["group_production_id"]
            assert created.json()["status"] == "draft"

            published = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/publish",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert published.status_code == 200, published.text
            assert published.json()["status"] == "open"

            joined = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/participants",
                params={"enterprise_id": str(buyer_enterprise)},
                headers=buyer_headers,
                json={"requested_quantity": 100, "quantity_unit": "pieces"},
            )
            assert joined.status_code == 201, joined.text
            participant_id = joined.json()["participant_id"]
            assert joined.json()["status"] == "pending"

            confirmed_intent = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/participants/{participant_id}/confirm",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert confirmed_intent.status_code == 200, confirmed_intent.text
            assert confirmed_intent.json()["status"] == "confirmed"

            reached = client.get(
                f"/api/v1/workbench/group-productions/{group_id}",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert reached.status_code == 200
            assert reached.json()["status"] == "target_reached"

            assert float(reached.json()["confirmed_quantity"]) == 100
            buyer_detail = client.get(
                f"/api/v1/workbench/group-productions/{group_id}",
                params={"enterprise_id": str(buyer_enterprise)},
                headers=buyer_headers,
            )
            assert buyer_detail.status_code == 200, buyer_detail.text
            assert buyer_detail.json()["my_participation"]["participant_id"] == participant_id

            group_confirmed = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/confirm",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert group_confirmed.status_code == 200, group_confirmed.text
            assert group_confirmed.json()["status"] == "confirmed"

            order = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/participants/{participant_id}/orders",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
                json={"order_quantity": 80},
            )
            assert order.status_code == 201, order.text
            assert order.json()["order_status"] == "pending_confirmation"
            assert order.json()["terms_snapshot"]["product_name"] == "Precision Connector"

            buyer_orders = client.get(
                f"/api/v1/workbench/group-productions/{group_id}/orders",
                params={"enterprise_id": str(buyer_enterprise)},
                headers=buyer_headers,
            )
            assert buyer_orders.status_code == 200
            assert len(buyer_orders.json()["items"]) == 1

            order_id = order.json()["order_id"]
            buyer_confirms_order = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/orders/{order_id}/confirm",
                params={"enterprise_id": str(buyer_enterprise)},
                headers=buyer_headers,
            )
            assert buyer_confirms_order.status_code == 200, buyer_confirms_order.text
            assert buyer_confirms_order.json()["order_status"] == "confirmed"

            buyer_cannot_read_competitor_list = client.get(
                f"/api/v1/workbench/group-productions/{group_id}/participants",
                params={"enterprise_id": str(buyer_enterprise)},
                headers=buyer_headers,
            )
            assert buyer_cannot_read_competitor_list.status_code == 404

            started = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/start-production",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert started.status_code == 200, started.text
            assert started.json()["status"] == "in_production"

            progress = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/progress",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
                json={
                    "progress_code": "production",
                    "quantity_completed": 20,
                    "quantity_unit": "pieces",
                },
            )
            assert progress.status_code == 201, progress.text

            cancelled = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/cancel",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert cancelled.status_code == 409

            completed = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/complete",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert completed.status_code == 200, completed.text
            assert completed.json()["status"] == "completed"

            order_completed = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/orders/{order_id}/complete",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert order_completed.status_code == 200, order_completed.text
            assert order_completed.json()["order_status"] == "completed"
    finally:
        with engine.begin() as connection:
            if group_id:
                connection.execute(
                    text("DELETE FROM group_production_progress WHERE group_production_id = CAST(:id AS uuid)"),
                    {"id": group_id},
                )
                connection.execute(
                    text("DELETE FROM group_production_order WHERE group_production_id = CAST(:id AS uuid)"),
                    {"id": group_id},
                )
                connection.execute(
                    text("DELETE FROM group_production_participant WHERE group_production_id = CAST(:id AS uuid)"),
                    {"id": group_id},
                )
                connection.execute(
                    text("DELETE FROM group_production WHERE id = CAST(:id AS uuid)"),
                    {"id": group_id},
                )
            if product_id:
                connection.execute(
                    text("DELETE FROM product_factory_relation WHERE product_id = CAST(:id AS uuid)"),
                    {"id": str(product_id)},
                )
                connection.execute(
                    text("DELETE FROM product WHERE id = CAST(:id AS uuid)"),
                    {"id": str(product_id)},
                )
            if factory_id:
                connection.execute(
                    text("DELETE FROM enterprise_factory_relation WHERE factory_profile_id = CAST(:id AS uuid)"),
                    {"id": str(factory_id)},
                )
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = CAST(:id AS uuid)"),
                    {"id": str(factory_id)},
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

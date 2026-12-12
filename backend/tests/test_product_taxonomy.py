"""Integration tests for the NOMI product taxonomy backend slice (PostgreSQL 16)."""

import threading
import time
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


@pytest.fixture
def taxonomy_env(monkeypatch):
    suffix = uuid4().hex
    subjects = {
        "owner-token": f"taxonomy-owner-{suffix}",
        "viewer-token": f"taxonomy-viewer-{suffix}",
        "outsider-token": f"taxonomy-outsider-{suffix}",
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
    created = {"enterprises": [], "categories": [], "factories": [], "products": []}
    try:
        with TestClient(create_app()) as client:
            accounts = {}
            for token in subjects:
                response = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert response.status_code == 200, response.text
                accounts[token] = response.json()["id"]

            with engine.begin() as connection:
                owner_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Taxonomy Owner Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                outsider_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Taxonomy Outsider Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                created["enterprises"].extend([owner_enterprise, outsider_enterprise])
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:owner_id AS uuid), :owner_enterprise, 'owner', 'active', now()),
                            (CAST(:viewer_id AS uuid), :owner_enterprise, 'viewer', 'active', now()),
                            (CAST(:outsider_id AS uuid), :outsider_enterprise, 'owner', 'active', now())
                        """
                    ),
                    {
                        "owner_id": accounts["owner-token"],
                        "viewer_id": accounts["viewer-token"],
                        "outsider_id": accounts["outsider-token"],
                        "owner_enterprise": owner_enterprise,
                        "outsider_enterprise": outsider_enterprise,
                    },
                )

                def category(
                    code: str,
                    name: str,
                    *,
                    parent=None,
                    active: bool = True,
                    scheme: str = "NOMI",
                    version: str = "v1",
                    sort_order: int = 0,
                ) -> UUID:
                    category_id = connection.execute(
                        text(
                            """
                            INSERT INTO gnb_product_category
                                (scheme_code, scheme_version, category_code,
                                 category_name, parent_id, is_active, sort_order)
                            VALUES
                                (:scheme, :version, :code, :name, :parent, :active, :sort_order)
                            RETURNING id
                            """
                        ),
                        {
                            "scheme": scheme,
                            "version": version,
                            "code": code,
                            "name": name,
                            "parent": parent,
                            "active": active,
                            "sort_order": sort_order,
                        },
                    ).scalar_one()
                    created["categories"].append(category_id)
                    return category_id

                apparel = category("APPAREL", "服装", sort_order=10)
                tshirt = category("APPAREL_TSHIRT", "T 恤", parent=apparel, sort_order=11)
                inactive = category("APPAREL_INACTIVE", "停用分类", active=False, sort_order=12)
                external = category(
                    "EXT_1", "外部标准分类", scheme="EXTERNAL", sort_order=1
                )

                def factory(name: str, enterprise_id) -> tuple[UUID, UUID]:
                    factory_id = connection.execute(
                        text(
                            """
                            INSERT INTO factory_profile (profile_name)
                            VALUES (:name)
                            RETURNING id
                            """
                        ),
                        {"name": name},
                    ).scalar_one()
                    created["factories"].append(factory_id)
                    relation_id = connection.execute(
                        text(
                            """
                            INSERT INTO enterprise_factory_relation
                                (enterprise_id, factory_profile_id, relation_type,
                                 relation_status)
                            VALUES (:enterprise_id, :factory_id, 'owner', 'active')
                            RETURNING id
                            """
                        ),
                        {"enterprise_id": enterprise_id, "factory_id": factory_id},
                    ).scalar_one()
                    return factory_id, relation_id

                owner_factory, owner_relation = factory(
                    "Taxonomy Owner Factory", owner_enterprise
                )
                outsider_factory, outsider_relation = factory(
                    "Taxonomy Outsider Factory", outsider_enterprise
                )

                def product(name: str, enterprise_id) -> UUID:
                    product_id = connection.execute(
                        text(
                            """
                            INSERT INTO product (enterprise_id, product_name)
                            VALUES (:enterprise_id, :name)
                            RETURNING id
                            """
                        ),
                        {"enterprise_id": enterprise_id, "name": name},
                    ).scalar_one()
                    created["products"].append(product_id)
                    return product_id

                owner_product = product("Taxonomy Owner Product", owner_enterprise)
                outsider_product = product("Taxonomy Outsider Product", outsider_enterprise)

            yield {
                "client": client,
                "engine": engine,
                "owner_headers": {"Authorization": "Bearer owner-token"},
                "viewer_headers": {"Authorization": "Bearer viewer-token"},
                "outsider_headers": {"Authorization": "Bearer outsider-token"},
                "owner_enterprise": owner_enterprise,
                "outsider_enterprise": outsider_enterprise,
                "owner_product": owner_product,
                "outsider_product": outsider_product,
                "owner_factory": owner_factory,
                "owner_relation": owner_relation,
                "outsider_factory": outsider_factory,
                "outsider_relation": outsider_relation,
                "apparel": apparel,
                "tshirt": tshirt,
                "inactive": inactive,
                "external": external,
            }
    finally:
        with engine.begin() as connection:
            enterprise_ids = created["enterprises"]
            if enterprise_ids:
                connection.execute(
                    text(
                        "DELETE FROM product_gnb_category WHERE product_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": [str(item) for item in created["products"]]},
                )
                connection.execute(
                    text("DELETE FROM product WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": [str(item) for item in enterprise_ids]},
                )
                connection.execute(
                    text(
                        "DELETE FROM enterprise_product_capability "
                        "WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": [str(item) for item in enterprise_ids]},
                )
                connection.execute(
                    text(
                        "DELETE FROM enterprise_factory_relation "
                        "WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": [str(item) for item in enterprise_ids]},
                )
                connection.execute(
                    text("DELETE FROM enterprise_membership WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": [str(item) for item in enterprise_ids]},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": [str(item) for item in enterprise_ids]},
                )
            if created["factories"]:
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": [str(item) for item in created["factories"]]},
                )
            if created["categories"]:
                category_ids = [str(item) for item in created["categories"]]
                connection.execute(
                    text(
                        "UPDATE gnb_product_category SET parent_id = NULL "
                        "WHERE id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": category_ids},
                )
                connection.execute(
                    text("DELETE FROM gnb_product_category WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": category_ids},
                )
        engine.dispose()


def _category_codes(response) -> set[str]:
    return {item["category_code"] for item in response.json()["items"]}


def test_category_query_is_scheme_version_and_active_scoped(taxonomy_env) -> None:
    client = taxonomy_env["client"]
    headers = taxonomy_env["owner_headers"]

    response = client.get("/api/v1/workbench/product-categories", headers=headers)
    assert response.status_code == 200
    assert response.json()["scheme_code"] == "NOMI"
    assert response.json()["scheme_version"] == "v1"
    codes = _category_codes(response)
    assert {"APPAREL", "APPAREL_TSHIRT"} <= codes
    assert "APPAREL_INACTIVE" not in codes
    assert "EXT_1" not in codes

    with_inactive = client.get(
        "/api/v1/workbench/product-categories",
        params={"include_inactive": True},
        headers=headers,
    )
    assert "APPAREL_INACTIVE" in _category_codes(with_inactive)

    children = client.get(
        "/api/v1/workbench/product-categories",
        params={"parent_id": str(taxonomy_env["apparel"])},
        headers=headers,
    )
    assert children.status_code == 200
    assert _category_codes(children) == {"APPAREL_TSHIRT"}

    searched = client.get(
        "/api/v1/workbench/product-categories",
        params={"q": "tshirt"},
        headers=headers,
    )
    assert _category_codes(searched) == {"APPAREL_TSHIRT"}

    external_scheme = client.get(
        "/api/v1/workbench/product-categories",
        params={"scheme_code": "EXTERNAL"},
        headers=headers,
    )
    assert external_scheme.status_code == 422
    assert "published NOMI v1" in external_scheme.text

    unapproved_version = client.get(
        "/api/v1/workbench/product-categories",
        params={"scheme_version": "v2"},
        headers=headers,
    )
    assert unapproved_version.status_code == 422

    unauthenticated = client.get("/api/v1/workbench/product-categories")
    assert unauthenticated.status_code == 401


def test_classification_keeps_one_primary_and_validates_tenant(taxonomy_env) -> None:
    client = taxonomy_env["client"]
    headers = taxonomy_env["owner_headers"]
    engine = taxonomy_env["engine"]
    product_id = taxonomy_env["owner_product"]

    first = client.put(
        f"/api/v1/workbench/products/{product_id}/classification",
        json={
            "enterprise_id": str(taxonomy_env["owner_enterprise"]),
            "primary_category_id": str(taxonomy_env["tshirt"]),
        },
        headers=headers,
    )
    assert first.status_code == 200, first.text
    assert first.json()["primary_category_id"] == str(taxonomy_env["tshirt"])
    assert first.json()["confirmed_by_enterprise"] is True

    second = client.put(
        f"/api/v1/workbench/products/{product_id}/classification",
        json={
            "enterprise_id": str(taxonomy_env["owner_enterprise"]),
            "primary_category_id": str(taxonomy_env["apparel"]),
        },
        headers=headers,
    )
    assert second.status_code == 200, second.text

    with engine.begin() as connection:
        rows = connection.execute(
            text(
                """
                SELECT category_id, is_primary, confirmed_by_enterprise, confirmed_at
                FROM product_gnb_category
                WHERE product_id = :product_id
                """
            ),
            {"product_id": product_id},
        ).mappings().all()
    by_category = {str(row["category_id"]): row for row in rows}
    assert by_category[str(taxonomy_env["apparel"])]["is_primary"] is True
    assert by_category[str(taxonomy_env["apparel"])]["confirmed_by_enterprise"] is True
    assert by_category[str(taxonomy_env["tshirt"])]["is_primary"] is False
    assert sum(1 for row in rows if row["is_primary"]) == 1

    for invalid_category in (taxonomy_env["inactive"], taxonomy_env["external"]):
        rejected = client.put(
            f"/api/v1/workbench/products/{product_id}/classification",
            json={
                "enterprise_id": str(taxonomy_env["owner_enterprise"]),
                "primary_category_id": str(invalid_category),
            },
            headers=headers,
        )
        assert rejected.status_code == 422, rejected.text

    viewer = client.put(
        f"/api/v1/workbench/products/{product_id}/classification",
        json={
            "enterprise_id": str(taxonomy_env["owner_enterprise"]),
            "primary_category_id": str(taxonomy_env["tshirt"]),
        },
        headers=taxonomy_env["viewer_headers"],
    )
    assert viewer.status_code == 403

    cross_tenant = client.put(
        f"/api/v1/workbench/products/{product_id}/classification",
        json={
            "enterprise_id": str(taxonomy_env["outsider_enterprise"]),
            "primary_category_id": str(taxonomy_env["apparel"]),
        },
        headers=taxonomy_env["outsider_headers"],
    )
    assert cross_tenant.status_code == 404

    no_membership = client.put(
        f"/api/v1/workbench/products/{product_id}/classification",
        json={
            "enterprise_id": str(taxonomy_env["owner_enterprise"]),
            "primary_category_id": str(taxonomy_env["apparel"]),
        },
        headers=taxonomy_env["outsider_headers"],
    )
    assert no_membership.status_code == 403


def test_capability_declarations_are_scoped_and_do_not_create_products(taxonomy_env) -> None:
    client = taxonomy_env["client"]
    headers = taxonomy_env["owner_headers"]
    engine = taxonomy_env["engine"]
    enterprise_id = taxonomy_env["owner_enterprise"]

    with engine.begin() as connection:
        before_products = connection.execute(
            text("SELECT count(*) FROM product WHERE enterprise_id = :enterprise_id"),
            {"enterprise_id": enterprise_id},
        ).scalar_one()
        before_processes = connection.execute(
            text("SELECT count(*) FROM factory_process_capability")
        ).scalar_one()
        before_capacity = connection.execute(
            text("SELECT count(*) FROM factory_capacity_record")
        ).scalar_one()

    created = client.post(
        "/api/v1/workbench/enterprise-product-capabilities",
        json={
            "enterprise_id": str(enterprise_id),
            "category_id": str(taxonomy_env["apparel"]),
            "capability_scope": "self_performed",
            "declaration_note": "自有服装产线",
            "factory_ids": [str(taxonomy_env["owner_factory"])],
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    capability = created.json()
    assert capability["status"] == "active"
    assert capability["source_kind"] == "enterprise_declared"
    assert capability["scheme_code"] == "NOMI"
    assert capability["scheme_version"] == "v1"
    assert capability["factory_ids"] == [str(taxonomy_env["owner_factory"])]

    with engine.begin() as connection:
        linked_relation = connection.execute(
            text(
                """
                SELECT enterprise_factory_relation_id
                FROM enterprise_product_capability_factory
                WHERE capability_id = CAST(:capability_id AS uuid)
                """
            ),
            {"capability_id": capability["capability_id"]},
        ).scalar_one()
    assert str(linked_relation) == str(taxonomy_env["owner_relation"])

    enterprise_level = client.post(
        "/api/v1/workbench/enterprise-product-capabilities",
        json={
            "enterprise_id": str(enterprise_id),
            "category_id": str(taxonomy_env["tshirt"]),
            "factory_ids": [],
        },
        headers=headers,
    )
    assert enterprise_level.status_code == 201, enterprise_level.text
    assert enterprise_level.json()["factory_ids"] == []

    listed = client.get(
        "/api/v1/workbench/enterprise-product-capabilities",
        params={"enterprise_id": str(enterprise_id)},
        headers=headers,
    )
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 2

    viewer_read = client.get(
        "/api/v1/workbench/enterprise-product-capabilities",
        params={"enterprise_id": str(enterprise_id)},
        headers=taxonomy_env["viewer_headers"],
    )
    assert viewer_read.status_code == 200

    viewer_write = client.post(
        "/api/v1/workbench/enterprise-product-capabilities",
        json={
            "enterprise_id": str(enterprise_id),
            "category_id": str(taxonomy_env["apparel"]),
            "factory_ids": [],
        },
        headers=taxonomy_env["viewer_headers"],
    )
    assert viewer_write.status_code == 403

    outsider_read = client.get(
        "/api/v1/workbench/enterprise-product-capabilities",
        params={"enterprise_id": str(enterprise_id)},
        headers=taxonomy_env["outsider_headers"],
    )
    assert outsider_read.status_code == 403

    invalid_requests = [
        {
            "enterprise_id": str(enterprise_id),
            "category_id": str(taxonomy_env["inactive"]),
            "factory_ids": [],
        },
        {
            "enterprise_id": str(enterprise_id),
            "category_id": str(taxonomy_env["external"]),
            "factory_ids": [],
        },
        {
            "enterprise_id": str(enterprise_id),
            "category_id": str(taxonomy_env["apparel"]),
            "factory_ids": [str(taxonomy_env["outsider_factory"])],
        },
        {
            "enterprise_id": str(enterprise_id),
            "category_id": str(taxonomy_env["apparel"]),
            "factory_ids": [
                str(taxonomy_env["owner_factory"]),
                str(taxonomy_env["owner_factory"]),
            ],
        },
    ]
    for payload in invalid_requests:
        rejected = client.post(
            "/api/v1/workbench/enterprise-product-capabilities",
            json=payload,
            headers=headers,
        )
        assert rejected.status_code == 422, rejected.text

    updated = client.put(
        f"/api/v1/workbench/enterprise-product-capabilities/{capability['capability_id']}",
        json={
            "enterprise_id": str(enterprise_id),
            "capability_scope": "mixed",
            "declaration_note": "自有与协作混合",
            "factory_ids": [],
        },
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["capability_scope"] == "mixed"
    assert updated.json()["factory_ids"] == []

    withdrawn = client.delete(
        f"/api/v1/workbench/enterprise-product-capabilities/{capability['capability_id']}",
        params={"enterprise_id": str(enterprise_id)},
        headers=headers,
    )
    assert withdrawn.status_code == 204, withdrawn.text

    default_list = client.get(
        "/api/v1/workbench/enterprise-product-capabilities",
        params={"enterprise_id": str(enterprise_id)},
        headers=headers,
    )
    assert len(default_list.json()["items"]) == 1

    all_list = client.get(
        "/api/v1/workbench/enterprise-product-capabilities",
        params={"enterprise_id": str(enterprise_id), "include_withdrawn": True},
        headers=headers,
    )
    statuses = {item["status"] for item in all_list.json()["items"]}
    assert statuses == {"active", "withdrawn"}

    update_withdrawn = client.put(
        f"/api/v1/workbench/enterprise-product-capabilities/{capability['capability_id']}",
        json={
            "enterprise_id": str(enterprise_id),
            "capability_scope": "self_performed",
            "factory_ids": [],
        },
        headers=headers,
    )
    assert update_withdrawn.status_code == 409

    withdraw_again = client.delete(
        f"/api/v1/workbench/enterprise-product-capabilities/{capability['capability_id']}",
        params={"enterprise_id": str(enterprise_id)},
        headers=headers,
    )
    assert withdraw_again.status_code == 204

    with engine.begin() as connection:
        after_products = connection.execute(
            text("SELECT count(*) FROM product WHERE enterprise_id = :enterprise_id"),
            {"enterprise_id": enterprise_id},
        ).scalar_one()
        after_processes = connection.execute(
            text("SELECT count(*) FROM factory_process_capability")
        ).scalar_one()
        after_capacity = connection.execute(
            text("SELECT count(*) FROM factory_capacity_record")
        ).scalar_one()
    assert after_products == before_products
    assert after_processes == before_processes
    assert after_capacity == before_capacity


def test_capability_cross_tenant_update_and_withdraw_are_not_found(taxonomy_env) -> None:
    client = taxonomy_env["client"]
    headers = taxonomy_env["owner_headers"]
    enterprise_id = taxonomy_env["owner_enterprise"]

    created = client.post(
        "/api/v1/workbench/enterprise-product-capabilities",
        json={
            "enterprise_id": str(enterprise_id),
            "category_id": str(taxonomy_env["apparel"]),
            "factory_ids": [],
        },
        headers=headers,
    )
    assert created.status_code == 201
    capability_id = created.json()["capability_id"]

    outsider_update = client.put(
        f"/api/v1/workbench/enterprise-product-capabilities/{capability_id}",
        json={
            "enterprise_id": str(taxonomy_env["outsider_enterprise"]),
            "factory_ids": [],
        },
        headers=taxonomy_env["outsider_headers"],
    )
    assert outsider_update.status_code == 404

    outsider_withdraw = client.delete(
        f"/api/v1/workbench/enterprise-product-capabilities/{capability_id}",
        params={"enterprise_id": str(taxonomy_env["outsider_enterprise"])},
        headers=taxonomy_env["outsider_headers"],
    )
    assert outsider_withdraw.status_code == 404

    owner_other_enterprise = client.delete(
        f"/api/v1/workbench/enterprise-product-capabilities/{capability_id}",
        params={"enterprise_id": str(taxonomy_env["owner_enterprise"])},
        headers=taxonomy_env["outsider_headers"],
    )
    assert owner_other_enterprise.status_code == 403


def test_capability_factory_link_rejects_cross_enterprise_relation(taxonomy_env) -> None:
    client = taxonomy_env["client"]
    headers = taxonomy_env["owner_headers"]
    engine = taxonomy_env["engine"]
    enterprise_id = taxonomy_env["owner_enterprise"]

    created = client.post(
        "/api/v1/workbench/enterprise-product-capabilities",
        json={
            "enterprise_id": str(enterprise_id),
            "category_id": str(taxonomy_env["apparel"]),
            "factory_ids": [str(taxonomy_env["owner_factory"])],
        },
        headers=headers,
    )
    assert created.status_code == 201
    capability_id = created.json()["capability_id"]

    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text(
                """
                    INSERT INTO enterprise_product_capability_factory
                        (capability_id, enterprise_id,
                         enterprise_factory_relation_id)
                    VALUES
                        (CAST(:capability_id AS uuid), :enterprise_id,
                         :relation_id)
                    """
            ),
            {
                "capability_id": capability_id,
                "enterprise_id": enterprise_id,
                "relation_id": taxonomy_env["outsider_relation"],
            },
        )

    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text(
                """
                    INSERT INTO enterprise_product_capability_factory
                        (capability_id, enterprise_id,
                         enterprise_factory_relation_id)
                    VALUES
                        (CAST(:capability_id AS uuid), :enterprise_id,
                         :relation_id)
                    """
            ),
            {
                "capability_id": capability_id,
                "enterprise_id": enterprise_id,
                "relation_id": uuid4(),
            },
        )


def test_capability_update_rejects_concurrent_withdrawal(taxonomy_env) -> None:
    client = taxonomy_env["client"]
    headers = taxonomy_env["owner_headers"]
    engine = taxonomy_env["engine"]
    enterprise_id = taxonomy_env["owner_enterprise"]

    created = client.post(
        "/api/v1/workbench/enterprise-product-capabilities",
        json={
            "enterprise_id": str(enterprise_id),
            "category_id": str(taxonomy_env["apparel"]),
            "factory_ids": [],
        },
        headers=headers,
    )
    assert created.status_code == 201
    capability_id = created.json()["capability_id"]

    lock_connection = engine.connect()
    transaction = lock_connection.begin()
    thread: threading.Thread | None = None
    outcome: dict[str, object] = {}
    try:
        lock_connection.execute(
            text(
                "SELECT id FROM enterprise_product_capability "
                "WHERE id = CAST(:capability_id AS uuid) FOR UPDATE"
            ),
            {"capability_id": capability_id},
        )

        def run_update() -> None:
            try:
                response = client.put(
                    f"/api/v1/workbench/enterprise-product-capabilities/{capability_id}",
                    json={
                        "enterprise_id": str(enterprise_id),
                        "capability_scope": "mixed",
                        "factory_ids": [],
                    },
                    headers=headers,
                )
                outcome["status"] = response.status_code
                outcome["body"] = response.text
            except BaseException as exc:  # noqa: BLE001 - surface thread failures
                outcome["error"] = repr(exc)

        thread = threading.Thread(target=run_update)
        thread.start()
        time.sleep(1.0)
        assert thread.is_alive(), f"PUT should wait on the row lock; outcome={outcome}"

        lock_connection.execute(
            text(
                "UPDATE enterprise_product_capability "
                "SET status = 'withdrawn', updated_at = now() "
                "WHERE id = CAST(:capability_id AS uuid)"
            ),
            {"capability_id": capability_id},
        )
        transaction.commit()
    finally:
        if transaction.is_active:
            transaction.rollback()
        lock_connection.close()
        if thread is not None:
            thread.join(timeout=15)

    assert thread is not None
    assert not thread.is_alive(), "PUT did not finish after the lock was released"
    assert "error" not in outcome, outcome
    assert outcome["status"] == 409, outcome


def test_capability_delete_route_then_update_returns_conflict(taxonomy_env) -> None:
    client = taxonomy_env["client"]
    headers = taxonomy_env["owner_headers"]
    engine = taxonomy_env["engine"]
    enterprise_id = taxonomy_env["owner_enterprise"]

    created = client.post(
        "/api/v1/workbench/enterprise-product-capabilities",
        json={
            "enterprise_id": str(enterprise_id),
            "category_id": str(taxonomy_env["apparel"]),
            "factory_ids": [str(taxonomy_env["owner_factory"])],
        },
        headers=headers,
    )
    assert created.status_code == 201
    capability_id = created.json()["capability_id"]

    deleted = client.delete(
        f"/api/v1/workbench/enterprise-product-capabilities/{capability_id}",
        params={"enterprise_id": str(enterprise_id)},
        headers=headers,
    )
    assert deleted.status_code == 204

    update_after_delete = client.put(
        f"/api/v1/workbench/enterprise-product-capabilities/{capability_id}",
        json={
            "enterprise_id": str(enterprise_id),
            "capability_scope": "mixed",
            "factory_ids": [],
        },
        headers=headers,
    )
    assert update_after_delete.status_code == 409

    with engine.begin() as connection:
        status = connection.execute(
            text(
                "SELECT status FROM enterprise_product_capability "
                "WHERE id = CAST(:capability_id AS uuid)"
            ),
            {"capability_id": capability_id},
        ).scalar_one()
        linked_relation = connection.execute(
            text(
                "SELECT enterprise_factory_relation_id "
                "FROM enterprise_product_capability_factory "
                "WHERE capability_id = CAST(:capability_id AS uuid)"
            ),
            {"capability_id": capability_id},
        ).scalar_one()
    assert status == "withdrawn"
    assert str(linked_relation) == str(taxonomy_env["owner_relation"])

    default_list = client.get(
        "/api/v1/workbench/enterprise-product-capabilities",
        params={"enterprise_id": str(enterprise_id)},
        headers=headers,
    )
    assert default_list.json()["items"] == []


def test_capability_delete_route_waits_for_row_lock(taxonomy_env) -> None:
    client = taxonomy_env["client"]
    headers = taxonomy_env["owner_headers"]
    engine = taxonomy_env["engine"]
    enterprise_id = taxonomy_env["owner_enterprise"]

    created = client.post(
        "/api/v1/workbench/enterprise-product-capabilities",
        json={
            "enterprise_id": str(enterprise_id),
            "category_id": str(taxonomy_env["apparel"]),
            "factory_ids": [],
        },
        headers=headers,
    )
    assert created.status_code == 201
    capability_id = created.json()["capability_id"]

    lock_connection = engine.connect()
    transaction = lock_connection.begin()
    thread: threading.Thread | None = None
    outcome: dict[str, object] = {}
    blocked = False
    try:
        lock_connection.execute(
            text(
                "SELECT id FROM enterprise_product_capability "
                "WHERE id = CAST(:capability_id AS uuid) FOR UPDATE"
            ),
            {"capability_id": capability_id},
        )

        def run_delete() -> None:
            try:
                response = client.delete(
                    f"/api/v1/workbench/enterprise-product-capabilities/{capability_id}",
                    params={"enterprise_id": str(enterprise_id)},
                    headers=headers,
                )
                outcome["status"] = response.status_code
            except BaseException as exc:  # noqa: BLE001 - surface thread failures
                outcome["error"] = repr(exc)

        thread = threading.Thread(target=run_delete)
        thread.start()

        deadline = time.monotonic() + 10
        poll_connection = engine.connect()
        observed: list[dict[str, object]] = []
        try:
            while time.monotonic() < deadline:
                rows = poll_connection.execute(
                    text(
                        """
                        SELECT pid,
                               state,
                               wait_event_type,
                               wait_event,
                               left(query, 120) AS query
                        FROM pg_stat_activity
                        WHERE datname = current_database()
                        """
                    )
                ).mappings().all()
                observed = [dict(row) for row in rows]
                waiting = sum(
                    1
                    for row in rows
                    if row["wait_event_type"] == "Lock"
                    and "UPDATE ENTERPRISE_PRODUCT_CAPABILITY"
                    in (row["query"] or "").upper()
                )
                poll_connection.commit()
                if waiting:
                    blocked = True
                    break
                time.sleep(0.05)
        finally:
            poll_connection.close()
    finally:
        if transaction.is_active:
            transaction.rollback()
        lock_connection.close()
        if thread is not None:
            thread.join(timeout=15)

    assert blocked, f"DELETE route did not wait on the row lock; outcome={outcome} observed={observed}"
    assert thread is not None
    assert not thread.is_alive(), "DELETE did not finish after the lock was released"
    assert "error" not in outcome, outcome
    assert outcome["status"] == 204, outcome

    with engine.begin() as connection:
        status = connection.execute(
            text(
                "SELECT status FROM enterprise_product_capability "
                "WHERE id = CAST(:capability_id AS uuid)"
            ),
            {"capability_id": capability_id},
        ).scalar_one()
    assert status == "withdrawn"

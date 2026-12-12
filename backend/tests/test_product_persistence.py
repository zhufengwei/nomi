"""Integration tests for product classification, attributes and materials (PostgreSQL 16)."""

import json
import threading
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


@pytest.fixture
def persistence_env(monkeypatch):
    suffix = uuid4().hex
    subjects = {
        "owner-token": f"persistence-owner-{suffix}",
        "viewer-token": f"persistence-viewer-{suffix}",
        "outsider-token": f"persistence-outsider-{suffix}",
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
    created = {
        "enterprises": [],
        "categories": [],
        "products": [],
        "definitions": [],
    }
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
                        VALUES ('Persistence Owner Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                outsider_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Persistence Outsider Enterprise', 'CN')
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

                def category(code: str, name: str, parent=None) -> UUID:
                    category_id = connection.execute(
                        text(
                            """
                            INSERT INTO gnb_product_category
                                (scheme_code, scheme_version, category_code,
                                 category_name, parent_id, is_active, sort_order)
                            VALUES ('NOMI', 'v1', :code, :name, :parent, TRUE, 0)
                            RETURNING id
                            """
                        ),
                        {"code": code, "name": name, "parent": parent},
                    ).scalar_one()
                    created["categories"].append(category_id)
                    return category_id

                furniture = category("FURNITURE", "家具")
                chair = category("FURNITURE_CHAIR", "椅子", parent=furniture)
                table = category("FURNITURE_TABLE", "桌子", parent=furniture)
                no_template = category("NO_TEMPLATE_ROOT", "无模板根分类")

                definitions = {}

                def definition(
                    code: str,
                    *,
                    data_type: str,
                    label: str,
                    unit_dimension: str | None = None,
                ) -> UUID:
                    definition_id = connection.execute(
                        text(
                            """
                            INSERT INTO product_attribute_definition
                                (attribute_code, data_type, default_label, unit_dimension)
                            VALUES (:code, :data_type, :label, :unit_dimension)
                            RETURNING id
                            """
                        ),
                        {
                            "code": code,
                            "data_type": data_type,
                            "label": label,
                            "unit_dimension": unit_dimension,
                        },
                    ).scalar_one()
                    created["definitions"].append(definition_id)
                    definitions[code] = definition_id
                    return definition_id

                definition("material_finish", data_type="text", label="表面处理")
                definition("frame_color", data_type="single_select", label="框架颜色")
                definition("load_capacity", data_type="decimal", label="承重")
                definition("warranty_months", data_type="integer", label="保修月数")
                definition("size_range", data_type="range", label="尺寸范围")
                definition(
                    "package_weight",
                    data_type="measurement",
                    label="包装重量",
                    unit_dimension="mass",
                )

                connection.execute(
                    text(
                        """
                        INSERT INTO product_attribute_option
                            (attribute_definition_id, option_code, default_label, sort_order)
                        VALUES
                            (:color_id, 'black', '黑色', 1),
                            (:color_id, 'natural', '原色', 2)
                        """
                    ),
                    {"color_id": definitions["frame_color"]},
                )

                template_rows = [
                    ("material_finish", True, None, 1, json.dumps({"max_length": 40})),
                    ("frame_color", True, None, 2, json.dumps({})),
                    ("load_capacity", False, None, 3, json.dumps({"minimum": 0, "maximum": 1000})),
                    ("warranty_months", False, None, 4, json.dumps({})),
                    ("size_range", False, None, 5, json.dumps({})),
                    ("package_weight", False, "kg", 6, json.dumps({})),
                ]
                for code, required, unit, sort_order, config in template_rows:
                    connection.execute(
                        text(
                            """
                            INSERT INTO product_category_attribute
                                (category_id, attribute_definition_id, template_version,
                                 is_required, sort_order, validation_config, default_unit_code)
                            VALUES
                                (:category_id, :definition_id, 1, :required, :sort_order,
                                 CAST(:config AS jsonb), :unit)
                            """
                        ),
                        {
                            "category_id": furniture,
                            "definition_id": definitions[code],
                            "required": required,
                            "sort_order": sort_order,
                            "config": config,
                            "unit": unit,
                        },
                    )

                def product(name: str, enterprise_id, material=None) -> UUID:
                    product_id = connection.execute(
                        text(
                            """
                            INSERT INTO product (enterprise_id, product_name, material)
                            VALUES (:enterprise_id, :name, :material)
                            RETURNING id
                            """
                        ),
                        {
                            "enterprise_id": enterprise_id,
                            "name": name,
                            "material": material,
                        },
                    ).scalar_one()
                    created["products"].append(product_id)
                    return product_id

                owner_product = product("Persistence Chair", owner_enterprise)
                legacy_product = product(
                    "Persistence Legacy Product", owner_enterprise, material="legacy steel"
                )
                outsider_product = product(
                    "Persistence Outsider Product", outsider_enterprise
                )
                enterprise_only_product = product(
                    "Persistence Enterprise Only", owner_enterprise
                )
                enterprise_category = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_product_category (enterprise_id, category_name)
                        VALUES (:enterprise_id, '企业自定义椅子')
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": owner_enterprise},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO product_enterprise_category
                            (product_id, enterprise_id, category_id)
                        VALUES (:product_id, :enterprise_id, :category_id)
                        """
                    ),
                    {
                        "product_id": enterprise_only_product,
                        "enterprise_id": owner_enterprise,
                        "category_id": enterprise_category,
                    },
                )

            yield {
                "client": client,
                "engine": engine,
                "owner_headers": {"Authorization": "Bearer owner-token"},
                "viewer_headers": {"Authorization": "Bearer viewer-token"},
                "outsider_headers": {"Authorization": "Bearer outsider-token"},
                "owner_enterprise": owner_enterprise,
                "outsider_enterprise": outsider_enterprise,
                "owner_product": owner_product,
                "legacy_product": legacy_product,
                "outsider_product": outsider_product,
                "enterprise_only_product": enterprise_only_product,
                "furniture": furniture,
                "chair": chair,
                "table": table,
                "no_template": no_template,
                "definitions": definitions,
                "enterprise_category": enterprise_category,
            }
    finally:
        with engine.begin() as connection:
            product_ids = [str(item) for item in created["products"]]
            enterprise_ids = [str(item) for item in created["enterprises"]]
            category_ids = [str(item) for item in created["categories"]]
            definition_ids = [str(item) for item in created["definitions"]]
            if product_ids:
                for table in (
                    "product_attribute_value",
                    "product_material",
                    "product_gnb_category",
                    "product_enterprise_category",
                ):
                    connection.execute(
                        text(
                            f"DELETE FROM {table} "
                            "WHERE product_id = ANY(CAST(:ids AS uuid[]))"
                        ),
                        {"ids": product_ids},
                    )
                connection.execute(
                    text("DELETE FROM product WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": product_ids},
                )
            if category_ids:
                connection.execute(
                    text(
                        "DELETE FROM product_category_attribute "
                        "WHERE category_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": category_ids},
                )
            if definition_ids:
                connection.execute(
                    text(
                        "DELETE FROM product_attribute_option "
                        "WHERE attribute_definition_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": definition_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM product_attribute_definition "
                        "WHERE id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": definition_ids},
                )
            if enterprise_ids:
                connection.execute(
                    text(
                        "DELETE FROM enterprise_product_category "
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
            if category_ids:
                connection.execute(
                    text(
                        "UPDATE gnb_product_category SET parent_id = NULL "
                        "WHERE id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": category_ids},
                )
                connection.execute(
                    text(
                        "DELETE FROM gnb_product_category "
                        "WHERE id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"ids": category_ids},
                )
        engine.dispose()


def _classify(env, product_id, category_id, expected=None):
    payload = {
        "enterprise_id": str(env["owner_enterprise"]),
        "primary_category_id": str(category_id),
    }
    if expected is not None:
        payload["expected_configuration_version"] = expected
    return env["client"].put(
        f"/api/v1/workbench/products/{product_id}/classification",
        json=payload,
        headers=env["owner_headers"],
    )


def test_classification_read_status_and_version_bump(persistence_env) -> None:
    env = persistence_env
    client = env["client"]
    product_id = env["owner_product"]

    before = client.get(
        f"/api/v1/workbench/products/{product_id}",
        params={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["owner_headers"],
    )
    assert before.status_code == 200, before.text
    assert before.json()["configuration_version"] == 1
    assert before.json()["classification_status"] == "unclassified"

    updated = _classify(env, product_id, env["chair"], expected=1)
    assert updated.status_code == 200, updated.text
    assert updated.json()["configuration_version"] == 2

    classification = client.get(
        f"/api/v1/workbench/products/{product_id}/classification",
        params={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["viewer_headers"],
    )
    assert classification.status_code == 200, classification.text
    body = classification.json()
    assert body["classification_status"] == "platform_classified"
    assert body["primary_platform_category"]["category_code"] == "FURNITURE_CHAIR"
    assert body["configuration_version"] == 2

    stale = _classify(env, product_id, env["table"], expected=1)
    assert stale.status_code == 409, stale.text
    assert stale.json()["detail"]["code"] == "product_version_conflict"

    viewer_write = client.put(
        f"/api/v1/workbench/products/{product_id}/classification",
        json={
            "enterprise_id": str(env["owner_enterprise"]),
            "primary_category_id": str(env["table"]),
        },
        headers=env["viewer_headers"],
    )
    assert viewer_write.status_code == 403

    cross_tenant = client.get(
        f"/api/v1/workbench/products/{product_id}/classification",
        params={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["outsider_headers"],
    )
    assert cross_tenant.status_code == 403

    enterprise_only = client.get(
        f"/api/v1/workbench/products/{env['enterprise_only_product']}/classification",
        params={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["owner_headers"],
    )
    assert enterprise_only.status_code == 200, enterprise_only.text
    assert enterprise_only.json()["classification_status"] == "enterprise_only"
    assert enterprise_only.json()["primary_platform_category"] is None


def test_category_attribute_template_inherits_from_parent(persistence_env) -> None:
    env = persistence_env
    response = env["client"].get(
        f"/api/v1/workbench/product-categories/{env['chair']}/attributes",
        headers=env["owner_headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["inherited"] is True
    assert body["template_from"] == "FURNITURE"
    assert body["template_version"] == 1
    codes = {item["attribute_code"] for item in body["items"]}
    assert codes == {
        "material_finish",
        "frame_color",
        "load_capacity",
        "warranty_months",
        "size_range",
        "package_weight",
    }
    color = next(item for item in body["items"] if item["attribute_code"] == "frame_color")
    assert color["required"] is True
    assert {option["value"] for option in color["options"]} == {"black", "natural"}

    empty = env["client"].get(
        f"/api/v1/workbench/product-categories/{env['no_template']}/attributes",
        headers=env["owner_headers"],
    )
    assert empty.status_code == 200
    assert empty.json()["items"] == []
    assert empty.json()["template_version"] is None


def test_attributes_replace_validation_and_tenant_isolation(persistence_env) -> None:
    env = persistence_env
    client = env["client"]
    product_id = env["owner_product"]
    assert _classify(env, product_id, env["chair"], expected=1).status_code == 200

    payload = {
        "enterprise_id": str(env["owner_enterprise"]),
        "expected_configuration_version": 2,
        "values": [
            {"attribute_code": "material_finish", "value": "哑光清漆"},
            {"attribute_code": "frame_color", "value": "natural"},
            {"attribute_code": "load_capacity", "value": "120.5"},
            {"attribute_code": "warranty_months", "value": 24},
            {"attribute_code": "size_range", "value": "10~20"},
            {"attribute_code": "package_weight", "value": "3.25"},
        ],
    }
    saved = client.put(
        f"/api/v1/workbench/products/{product_id}/attributes",
        json=payload,
        headers=env["owner_headers"],
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["configuration_version"] == 3

    listed = client.get(
        f"/api/v1/workbench/products/{product_id}/attributes",
        params={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["viewer_headers"],
    )
    assert listed.status_code == 200, listed.text
    values = {item["attribute_code"]: item for item in listed.json()["items"]}
    assert values["material_finish"]["value"] == "哑光清漆"
    assert values["frame_color"]["value"] == "natural"
    assert values["warranty_months"]["value"] == "24"
    assert values["package_weight"]["unit_code"] == "kg"
    assert values["size_range"]["value_json"] == {"min": "10", "max": "20"}

    missing_required = {
        "enterprise_id": str(env["owner_enterprise"]),
        "expected_configuration_version": 3,
        "values": [{"attribute_code": "material_finish", "value": "哑光"}],
    }
    missing = client.put(
        f"/api/v1/workbench/products/{product_id}/attributes",
        json=missing_required,
        headers=env["owner_headers"],
    )
    assert missing.status_code == 422, missing.text

    invalid_option = {
        "enterprise_id": str(env["owner_enterprise"]),
        "expected_configuration_version": 3,
        "values": [
            {"attribute_code": "frame_color", "value": "red"},
        ],
    }
    bad_option = client.put(
        f"/api/v1/workbench/products/{product_id}/attributes",
        json=invalid_option,
        headers=env["owner_headers"],
    )
    assert bad_option.status_code == 422, bad_option.text

    unknown_code = {
        "enterprise_id": str(env["owner_enterprise"]),
        "expected_configuration_version": 3,
        "values": [
            {"attribute_code": "frame_color", "value": "black"},
            {"attribute_code": "unknown_attribute", "value": "x"},
        ],
    }
    unknown = client.put(
        f"/api/v1/workbench/products/{product_id}/attributes",
        json=unknown_code,
        headers=env["owner_headers"],
    )
    assert unknown.status_code == 422, unknown.text

    stale = client.put(
        f"/api/v1/workbench/products/{product_id}/attributes",
        json={
            **payload,
            "expected_configuration_version": 2,
        },
        headers=env["owner_headers"],
    )
    assert stale.status_code == 409, stale.text

    viewer_write = client.put(
        f"/api/v1/workbench/products/{product_id}/attributes",
        json={**payload, "expected_configuration_version": 3},
        headers=env["viewer_headers"],
    )
    assert viewer_write.status_code == 403

    cross_tenant = client.put(
        f"/api/v1/workbench/products/{product_id}/attributes",
        json={
            **payload,
            "enterprise_id": str(env["outsider_enterprise"]),
            "expected_configuration_version": 3,
        },
        headers=env["outsider_headers"],
    )
    assert cross_tenant.status_code == 404


def test_attributes_require_platform_category(persistence_env) -> None:
    env = persistence_env
    response = env["client"].put(
        f"/api/v1/workbench/products/{env['enterprise_only_product']}/attributes",
        json={
            "enterprise_id": str(env["owner_enterprise"]),
            "expected_configuration_version": 1,
            "values": [{"attribute_code": "frame_color", "value": "black"}],
        },
        headers=env["owner_headers"],
    )
    assert response.status_code == 422, response.text
    assert "primary category" in response.text


def test_materials_replace_keeps_legacy_text(persistence_env) -> None:
    env = persistence_env
    client = env["client"]
    product_id = env["legacy_product"]

    payload = {
        "enterprise_id": str(env["owner_enterprise"]),
        "expected_configuration_version": 1,
        "materials": [
            {"material_name": "天然藤编", "material_role": "main", "note": "清漆"},
            {"material_name": "涤纶衬布", "material_role": "auxiliary"},
        ],
    }
    saved = client.put(
        f"/api/v1/workbench/products/{product_id}/materials",
        json=payload,
        headers=env["owner_headers"],
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["configuration_version"] == 2
    assert [item["material_name"] for item in saved.json()["items"]] == [
        "天然藤编",
        "涤纶衬布",
    ]

    listed = client.get(
        f"/api/v1/workbench/products/{product_id}/materials",
        params={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["viewer_headers"],
    )
    assert listed.status_code == 200, listed.text
    assert len(listed.json()["items"]) == 2

    detail = client.get(
        f"/api/v1/workbench/products/{product_id}",
        params={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["owner_headers"],
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["material"] == "legacy steel"

    stale = client.put(
        f"/api/v1/workbench/products/{product_id}/materials",
        json={**payload, "expected_configuration_version": 1},
        headers=env["owner_headers"],
    )
    assert stale.status_code == 409, stale.text

    viewer_write = client.put(
        f"/api/v1/workbench/products/{product_id}/materials",
        json={**payload, "expected_configuration_version": 2},
        headers=env["viewer_headers"],
    )
    assert viewer_write.status_code == 403

    cross_tenant = client.put(
        f"/api/v1/workbench/products/{product_id}/materials",
        json={
            **payload,
            "enterprise_id": str(env["outsider_enterprise"]),
            "expected_configuration_version": 2,
        },
        headers=env["outsider_headers"],
    )
    assert cross_tenant.status_code == 404

    duplicate = client.put(
        f"/api/v1/workbench/products/{product_id}/materials",
        json={
            **payload,
            "expected_configuration_version": 2,
            "materials": [
                {"material_name": "藤编", "material_role": "main"},
                {"material_name": "藤编", "material_role": "main"},
            ],
        },
        headers=env["owner_headers"],
    )
    assert duplicate.status_code == 422, duplicate.text


def test_classification_concurrent_writers_allow_one_winner(persistence_env) -> None:
    env = persistence_env
    client = env["client"]
    product_id = env["owner_product"]
    barrier = threading.Barrier(2)
    outcomes: list[dict[str, object]] = []

    def run(category_id) -> None:
        barrier.wait(timeout=10)
        response = _classify(env, product_id, category_id, expected=1)
        outcomes.append({"status": response.status_code, "body": response.text})

    threads = [
        threading.Thread(target=run, args=(env["chair"],)),
        threading.Thread(target=run, args=(env["table"],)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert all(not thread.is_alive() for thread in threads)
    statuses = sorted(item["status"] for item in outcomes)
    assert statuses == [200, 409], outcomes

    detail = client.get(
        f"/api/v1/workbench/products/{product_id}",
        params={"enterprise_id": str(env["owner_enterprise"])},
        headers=env["owner_headers"],
    )
    assert detail.json()["configuration_version"] == 2
    assert detail.json()["classification_status"] == "platform_classified"


def test_material_schema_rejects_blank_name(persistence_env) -> None:
    env = persistence_env
    response = env["client"].put(
        f"/api/v1/workbench/products/{env['owner_product']}/materials",
        json={
            "enterprise_id": str(env["owner_enterprise"]),
            "expected_configuration_version": 1,
            "materials": [{"material_name": "   ", "material_role": "main"}],
        },
        headers=env["owner_headers"],
    )
    assert response.status_code == 422

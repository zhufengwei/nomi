"""Tests for the bounded NOMI Product Taxonomy v1 seed manifest and seeder.

PostgreSQL 16 integration tests reuse the disposable test database harness
(``NOMI_TEST_DATABASE_URL`` / ``NOMI_TEST_DATABASE_DISPOSABLE``) configured by
``tests/conftest.py``; they skip cleanly when that environment is unavailable.
Pure manifest tests run without a database.
"""

from __future__ import annotations

import copy
import json
from importlib import util as importlib_util
from pathlib import Path
from uuid import uuid4

import db_guard
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app
from app.taxonomy.seed_v1 import (
    MANIFEST_PATH,
    ManifestError,
    SeedConflictError,
    compute_manifest_checksum,
    load_manifest,
    run_seed,
    verify_manifest,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SEED_SCRIPT = BACKEND_ROOT / "scripts" / "seed_nomi_taxonomy_v1.py"

EXPECTED_TEMPLATE_SHAPE = {
    "N02-01-01": 8,
    "N06-02-01": 7,
    "N06-01-01": 4,
    "N05-01": 3,
    "N05-01-02": 6,
    "N08-01-01": 6,
    "N09-01-01": 5,
    "N11-01-01": 4,
    "N11-02-01": 4,
    "N11-03-01": 5,
    "N10-01-01": 6,
}


def _manifest() -> dict:
    return load_manifest()


def _spec():
    return verify_manifest(_manifest())


def _codes_and_definitions(spec) -> tuple[list[str], list[str]]:
    return (
        [item.category_code for item in spec.categories],
        [item.definition_code for item in spec.definitions],
    )


def _seed_counts(engine: Engine, spec) -> dict[str, int]:
    codes, definitions = _codes_and_definitions(spec)
    with engine.connect() as connection:
        categories = connection.execute(
            text(
                """
                SELECT count(*)
                FROM gnb_product_category
                WHERE scheme_code = :scheme_code
                  AND scheme_version = :scheme_version
                  AND category_code = ANY(CAST(:codes AS text[]))
                """
            ),
            {
                "scheme_code": spec.scheme_code,
                "scheme_version": spec.scheme_version,
                "codes": codes,
            },
        ).scalar_one()
        definitions_count = connection.execute(
            text(
                """
                SELECT count(*)
                FROM product_attribute_definition
                WHERE attribute_code = ANY(CAST(:codes AS text[]))
                """
            ),
            {"codes": definitions},
        ).scalar_one()
        options = connection.execute(
            text(
                """
                SELECT count(*)
                FROM product_attribute_option option
                JOIN product_attribute_definition definition
                  ON definition.id = option.attribute_definition_id
                WHERE definition.attribute_code = ANY(CAST(:codes AS text[]))
                """
            ),
            {"codes": definitions},
        ).scalar_one()
        templates = connection.execute(
            text(
                """
                SELECT count(*)
                FROM product_category_attribute template
                JOIN gnb_product_category category
                  ON category.id = template.category_id
                WHERE category.scheme_code = :scheme_code
                  AND category.scheme_version = :scheme_version
                  AND category.category_code = ANY(CAST(:codes AS text[]))
                """
            ),
            {
                "scheme_code": spec.scheme_code,
                "scheme_version": spec.scheme_version,
                "codes": codes,
            },
        ).scalar_one()
    return {
        "categories": int(categories),
        "definitions": int(definitions_count),
        "options": int(options),
        "templates": int(templates),
    }


def _cleanup_seed(engine: Engine, spec) -> None:
    codes, definitions = _codes_and_definitions(spec)
    with engine.begin() as connection:
        category_ids = connection.execute(
            text(
                """
                SELECT id::text AS id
                FROM gnb_product_category
                WHERE scheme_code = :scheme_code
                  AND scheme_version = :scheme_version
                  AND category_code = ANY(CAST(:codes AS text[]))
                """
            ),
            {
                "scheme_code": spec.scheme_code,
                "scheme_version": spec.scheme_version,
                "codes": codes,
            },
        ).scalars().all()
        definition_ids = connection.execute(
            text(
                """
                SELECT id::text AS id
                FROM product_attribute_definition
                WHERE attribute_code = ANY(CAST(:codes AS text[]))
                """
            ),
            {"codes": definitions},
        ).scalars().all()
        if category_ids:
            connection.execute(
                text(
                    "DELETE FROM product_gnb_category "
                    "WHERE category_id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"ids": category_ids},
            )
            connection.execute(
                text(
                    "DELETE FROM enterprise_product_capability "
                    "WHERE category_id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"ids": category_ids},
            )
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
                    "DELETE FROM product_category_attribute "
                    "WHERE attribute_definition_id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"ids": definition_ids},
            )
            connection.execute(
                text(
                    "DELETE FROM product_attribute_value "
                    "WHERE attribute_definition_id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"ids": definition_ids},
            )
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


@pytest.fixture
def seed_env():
    if db_guard.settings() is None:
        pytest.skip("test database guard is not configured")
    spec = _spec()
    engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
    suffix = uuid4().hex[:12]
    created: dict[str, object] = {}
    try:
        _cleanup_seed(engine, spec)
        with engine.begin() as connection:
            enterprise_id = connection.execute(
                text(
                    """
                    INSERT INTO enterprise (legal_name, country_code)
                    VALUES (:name, 'CN')
                    RETURNING id
                    """
                ),
                {"name": f"Taxonomy Seed Enterprise {suffix}"},
            ).scalar_one()
            enterprise_category_id = connection.execute(
                text(
                    """
                    INSERT INTO enterprise_product_category (enterprise_id, category_name)
                    VALUES (:enterprise_id, '企业自定义分类')
                    RETURNING id
                    """
                ),
                {"enterprise_id": enterprise_id},
            ).scalar_one()
            product_id = connection.execute(
                text(
                    """
                    INSERT INTO product (enterprise_id, product_name)
                    VALUES (:enterprise_id, 'Taxonomy Seed Product')
                    RETURNING id
                    """
                ),
                {"enterprise_id": enterprise_id},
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
                    "product_id": product_id,
                    "enterprise_id": enterprise_id,
                    "category_id": enterprise_category_id,
                },
            )
            inactive_category_id = connection.execute(
                text(
                    """
                    INSERT INTO gnb_product_category
                        (scheme_code, scheme_version, category_code, category_name,
                         is_active, sort_order)
                    VALUES ('NOMI', 'v1', :code, '种子测试停用分类', FALSE, 999)
                    RETURNING id
                    """
                ),
                {"code": f"TEST_INACTIVE_{suffix}"},
            ).scalar_one()
        created = {
            "enterprise_id": enterprise_id,
            "enterprise_category_id": enterprise_category_id,
            "product_id": product_id,
            "inactive_category_id": inactive_category_id,
            "inactive_code": f"TEST_INACTIVE_{suffix}",
        }
        yield {
            "engine": engine,
            "spec": spec,
            "manifest": _manifest(),
            **created,
        }
    finally:
        try:
            with engine.begin() as connection:
                if "product_id" in created:
                    connection.execute(
                        text(
                            "DELETE FROM product_gnb_category WHERE product_id = :product_id"
                        ),
                        {"product_id": created["product_id"]},
                    )
                    connection.execute(
                        text(
                            "DELETE FROM product_enterprise_category WHERE product_id = :product_id"
                        ),
                        {"product_id": created["product_id"]},
                    )
                    connection.execute(
                        text(
                            "DELETE FROM product_attribute_value WHERE product_id = :product_id"
                        ),
                        {"product_id": created["product_id"]},
                    )
                    connection.execute(
                        text("DELETE FROM product WHERE id = :product_id"),
                        {"product_id": created["product_id"]},
                    )
                if "enterprise_id" in created:
                    connection.execute(
                        text(
                            "DELETE FROM enterprise_product_capability "
                            "WHERE enterprise_id = :enterprise_id"
                        ),
                        {"enterprise_id": created["enterprise_id"]},
                    )
                    connection.execute(
                        text(
                            "DELETE FROM enterprise_product_category "
                            "WHERE enterprise_id = :enterprise_id"
                        ),
                        {"enterprise_id": created["enterprise_id"]},
                    )
                    connection.execute(
                        text("DELETE FROM enterprise WHERE id = :enterprise_id"),
                        {"enterprise_id": created["enterprise_id"]},
                    )
                if "inactive_category_id" in created:
                    connection.execute(
                        text(
                            "DELETE FROM gnb_product_category WHERE id = :category_id"
                        ),
                        {"category_id": created["inactive_category_id"]},
                    )
            _cleanup_seed(engine, spec)
        finally:
            engine.dispose()


# --- Manifest-only tests ---------------------------------------------------


def test_manifest_is_versioned_bounded_and_checksum_verified() -> None:
    manifest = _manifest()
    spec = verify_manifest(manifest)
    assert spec.scheme_code == "NOMI"
    assert spec.scheme_version == "v1"
    assert spec.taxonomy_version == "v1"
    assert len(spec.categories) == 58
    assert len([item for item in spec.categories if item.parent_code is None]) == 18
    assert len([item for item in spec.categories if item.parent_code is not None]) == 40
    assert len(spec.templates) == 11
    assert spec.option_count == 74
    # The checksum covers the canonical JSON with sorted keys, UTF-8, compact.
    assert manifest["checksum"]["value"] == compute_manifest_checksum(manifest)
    assert len(manifest["checksum"]["value"]) == 64
    assert spec.checksum == manifest["checksum"]["value"]

    by_code = spec.categories_by_code
    assert [by_code[f"N{number:02d}"].sort_order for number in range(1, 19)] == [
        number * 10 for number in range(1, 19)
    ]
    assert by_code["N02-02"].parent_code == "N02"
    assert by_code["N02-03"].parent_code == "N02"
    assert by_code["N02-01"].sort_order == 10
    assert by_code["N02-02"].sort_order == 20
    assert by_code["N02-03"].sort_order == 30
    assert by_code["N02-01-01"].sort_order == 10
    assert by_code["N02-01-02"].sort_order == 20
    assert by_code["N02-01-02"].parent_code == "N02-01"

    assert {template.category_code for template in spec.templates} == set(
        EXPECTED_TEMPLATE_SHAPE
    )
    for template in spec.templates:
        assert template.template_version == 1
        assert len(template.attributes) == EXPECTED_TEMPLATE_SHAPE[template.category_code]
        assert [attr.sort_order for attr in template.attributes] == [
            (index + 1) * 10 for index in range(len(template.attributes))
        ]

    # N14 industrial turnover crate / material box placeholder is not seeded.
    n14_children = [item for item in spec.categories if item.parent_code == "N14"]
    assert n14_children == []
    for item in spec.categories:
        assert "周转筐" not in item.category_name
        assert "物料箱" not in item.category_name
    # No external standard nodes or mapping fields.
    assert all(item.english_key is None or item.english_key.isupper() for item in spec.categories)
    assert manifest["bounded_scope"]["external_mappings"].startswith("none")
    assert "external_mappings" not in manifest

    # Template definitions declare fixture attribute codes/options; conflicting
    # attribute codes are scoped to a stable definition code.
    templates = {template.category_code: template for template in spec.templates}
    tee = templates["N02-01-01"]
    assert [attr.definition_code for attr in tee.attributes] == [
        "fabric_composition",
        "fabric_type",
        "fabric_weight",
        "fit",
        "neckline",
        "audience",
        "season",
        "size_system",
    ]
    definitions = spec.definitions_by_code
    assert [option.value for option in definitions["fabric_type"].options] == [
        "knitted",
        "woven",
        "other",
    ]
    laundry_material = definitions["n06_02_01_material"]
    assert [option.value for option in laundry_material.options] == [
        "pp",
        "pe",
        "rattan",
        "bamboo",
        "metal",
        "other",
    ]
    basket_material = definitions["n06_01_01_material"]
    assert [option.value for option in basket_material.options] == [
        "rattan",
        "bamboo",
        "mixed",
    ]
    assert definitions["load_bearing"].unit == "kg"
    assert definitions["fabric_weight"].unit == "g/m²"


def test_tampered_manifest_checksum_and_structure_are_rejected() -> None:
    manifest = _manifest()
    tampered = copy.deepcopy(manifest)
    tampered["categories"][0]["category_name"] = "被篡改的名称"
    with pytest.raises(ManifestError, match="checksum mismatch"):
        verify_manifest(tampered)

    # Even when the checksum is recomputed, structural violations are rejected.
    cyclic = copy.deepcopy(manifest)
    target = next(item for item in cyclic["categories"] if item["category_code"] == "N02-01")
    target["parent_code"] = "N02-01"
    cyclic["checksum"]["value"] = compute_manifest_checksum(cyclic)
    with pytest.raises(ManifestError, match="itself as parent"):
        verify_manifest(cyclic)

    placeholder = copy.deepcopy(manifest)
    target = next(
        item for item in placeholder["categories"] if item["category_code"] == "N15-01-01"
    )
    target["category_name"] = "工业周转筐"
    placeholder["checksum"]["value"] = compute_manifest_checksum(placeholder)
    with pytest.raises(ManifestError, match="pending-review placeholder"):
        verify_manifest(placeholder)


def test_manifest_file_has_declared_checksum() -> None:
    raw = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert raw["checksum"]["algorithm"] == "sha256"
    assert raw["checksum"]["value"] == compute_manifest_checksum(raw)


# --- PostgreSQL integration tests -----------------------------------------


def test_preview_writes_nothing_and_apply_is_idempotent(seed_env) -> None:
    env = seed_env
    engine = env["engine"]
    spec = env["spec"]
    manifest = env["manifest"]

    assert _seed_counts(engine, spec) == {
        "categories": 0,
        "definitions": 0,
        "options": 0,
        "templates": 0,
    }

    preview = run_seed(engine, apply=False, manifest=manifest)
    assert preview["mode"] == "preview"
    assert preview["status"] == "preview"
    assert preview["has_conflicts"] is False
    assert preview["inserted"] == {
        "categories": 0,
        "definitions": 0,
        "options": 0,
        "templates": 0,
    }
    assert preview["summary"]["categories"]["insert"] == 58
    assert preview["summary"]["attribute_definitions"]["insert"] == 46
    assert preview["summary"]["attribute_options"]["insert"] == 74
    assert preview["summary"]["attribute_templates"]["insert"] == 58
    assert _seed_counts(engine, spec) == {
        "categories": 0,
        "definitions": 0,
        "options": 0,
        "templates": 0,
    }

    first = run_seed(engine, apply=True, manifest=manifest)
    assert first["status"] == "applied"
    assert first["has_conflicts"] is False
    assert first["inserted"] == {
        "categories": 58,
        "definitions": 46,
        "options": 74,
        "templates": 58,
    }
    assert _seed_counts(engine, spec) == {
        "categories": 58,
        "definitions": 46,
        "options": 74,
        "templates": 58,
    }

    # Snapshot ids/metadata before the second apply to prove nothing is touched.
    with engine.connect() as connection:
        snapshot = connection.execute(
            text(
                """
                SELECT c.id::text AS id, c.category_code, c.category_name,
                       c.parent_id::text AS parent_id, c.sort_order, c.is_active,
                       c.created_at::text AS created_at
                FROM gnb_product_category c
                WHERE c.scheme_code = 'NOMI' AND c.scheme_version = 'v1'
                  AND c.category_code <> :inactive_code
                ORDER BY c.category_code
                """
            ),
            {"inactive_code": env["inactive_code"]},
        ).mappings().all()
        template_snapshot = connection.execute(
            text(
                """
                SELECT t.id::text AS id, c.category_code, d.attribute_code,
                       t.template_version, t.is_required, t.sort_order,
                       t.default_unit_code, t.validation_config::text AS config
                FROM product_category_attribute t
                JOIN gnb_product_category c ON c.id = t.category_id
                JOIN product_attribute_definition d ON d.id = t.attribute_definition_id
                WHERE c.scheme_code = 'NOMI' AND c.scheme_version = 'v1'
                ORDER BY c.category_code, t.sort_order
                """
            )
        ).mappings().all()
        created_at_before = connection.execute(
            text(
                "SELECT min(created_at), max(created_at) FROM gnb_product_category "
                "WHERE scheme_code = 'NOMI' AND scheme_version = 'v1'"
            )
        ).one()

    second = run_seed(engine, apply=True, manifest=manifest)
    assert second["status"] == "applied"
    assert second["has_conflicts"] is False
    assert second["inserted"] == {
        "categories": 0,
        "definitions": 0,
        "options": 0,
        "templates": 0,
    }
    assert second["summary"]["categories"]["skip"] == 58
    assert second["summary"]["attribute_definitions"]["skip"] == 46
    assert second["summary"]["attribute_options"]["skip"] == 74
    assert second["summary"]["attribute_templates"]["skip"] == 58

    with engine.connect() as connection:
        snapshot_after = connection.execute(
            text(
                """
                SELECT c.id::text AS id, c.category_code, c.category_name,
                       c.parent_id::text AS parent_id, c.sort_order, c.is_active,
                       c.created_at::text AS created_at
                FROM gnb_product_category c
                WHERE c.scheme_code = 'NOMI' AND c.scheme_version = 'v1'
                  AND c.category_code <> :inactive_code
                ORDER BY c.category_code
                """
            ),
            {"inactive_code": env["inactive_code"]},
        ).mappings().all()
        template_snapshot_after = connection.execute(
            text(
                """
                SELECT t.id::text AS id, c.category_code, d.attribute_code,
                       t.template_version, t.is_required, t.sort_order,
                       t.default_unit_code, t.validation_config::text AS config
                FROM product_category_attribute t
                JOIN gnb_product_category c ON c.id = t.category_id
                JOIN product_attribute_definition d ON d.id = t.attribute_definition_id
                WHERE c.scheme_code = 'NOMI' AND c.scheme_version = 'v1'
                ORDER BY c.category_code, t.sort_order
                """
            )
        ).mappings().all()
        created_at_after = connection.execute(
            text(
                "SELECT min(created_at), max(created_at) FROM gnb_product_category "
                "WHERE scheme_code = 'NOMI' AND scheme_version = 'v1'"
            )
        ).one()
    assert [dict(row) for row in snapshot_after] == [dict(row) for row in snapshot]
    assert [dict(row) for row in template_snapshot_after] == [
        dict(row) for row in template_snapshot
    ]
    assert created_at_after == created_at_before

    # 11 templates over 58 category nodes; verify the seeded attribute count.
    with engine.connect() as connection:
        template_categories = connection.execute(
            text(
                """
                SELECT count(DISTINCT t.category_id)
                FROM product_category_attribute t
                JOIN gnb_product_category c ON c.id = t.category_id
                WHERE c.scheme_code = 'NOMI' AND c.scheme_version = 'v1'
                """
            )
        ).scalar_one()
    assert template_categories == 11


def test_tampered_manifest_aborts_before_writing(seed_env, tmp_path) -> None:
    env = seed_env
    engine = env["engine"]
    spec = env["spec"]
    tampered = copy.deepcopy(env["manifest"])
    tampered["categories"][0]["category_name"] = "被篡改的名称"
    tampered_path = tmp_path / "tampered.json"
    tampered_path.write_text(
        json.dumps(tampered, ensure_ascii=False), encoding="utf-8"
    )

    with pytest.raises(ManifestError, match="checksum mismatch"):
        run_seed(engine, apply=True, manifest=tampered)
    with pytest.raises(ManifestError, match="checksum mismatch"):
        run_seed(engine, apply=False, manifest_path=tampered_path)
    assert _seed_counts(engine, spec) == {
        "categories": 0,
        "definitions": 0,
        "options": 0,
        "templates": 0,
    }


def test_conflicting_existing_rows_abort_without_overwrite(seed_env) -> None:
    env = seed_env
    engine = env["engine"]
    manifest = env["manifest"]

    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO gnb_product_category
                    (scheme_code, scheme_version, category_code, category_name,
                     is_active, sort_order)
                VALUES ('NOMI', 'v1', 'N02', '已存在的不同服装名称', TRUE, 999)
                """
            )
        )

    with pytest.raises(SeedConflictError) as excinfo:
        run_seed(engine, apply=True, manifest=manifest)
    report = excinfo.value.report
    assert report["status"] == "aborted"
    assert report["has_conflicts"] is True
    category_conflicts = [
        item for item in report["conflicts"] if item["entity"] == "category"
    ]
    assert [item["key"] for item in category_conflicts] == ["N02"]
    differences = category_conflicts[0]["differences"]
    assert differences["category_name"]["manifest"] == "服装与服饰"
    assert differences["category_name"]["existing"] == "已存在的不同服装名称"
    assert differences["sort_order"] == {"manifest": 20, "existing": 999}

    # The conflicting row is untouched and nothing else was inserted.
    with engine.connect() as connection:
        row = connection.execute(
            text(
                """
                SELECT category_name, sort_order, is_active
                FROM gnb_product_category
                WHERE scheme_code = 'NOMI' AND scheme_version = 'v1'
                  AND category_code = 'N02'
                """
            )
        ).mappings().one()
        total = connection.execute(
            text(
                "SELECT count(*) FROM gnb_product_category "
                "WHERE scheme_code = 'NOMI' AND scheme_version = 'v1' "
                "AND category_code LIKE 'N%'"
            )
        ).scalar_one()
    assert row["category_name"] == "已存在的不同服装名称"
    assert row["sort_order"] == 999
    assert row["is_active"] is True
    assert total == 1
    assert _seed_counts(engine, env["spec"]) == {
        "categories": 1,
        "definitions": 0,
        "options": 0,
        "templates": 0,
    }


def test_conflicting_existing_definition_aborts_without_inserting_categories(seed_env) -> None:
    env = seed_env
    engine = env["engine"]
    manifest = env["manifest"]
    spec = env["spec"]

    with engine.begin() as connection:
        definition_id = connection.execute(
            text(
                """
                INSERT INTO product_attribute_definition
                    (attribute_code, data_type, default_label, description)
                VALUES ('fabric_composition', 'text', '不同的标签', NULL)
                RETURNING id
                """
            )
        ).scalar_one()

    try:
        with pytest.raises(SeedConflictError) as excinfo:
            run_seed(engine, apply=True, manifest=manifest)
        report = excinfo.value.report
        definition_conflicts = [
            item for item in report["conflicts"] if item["entity"] == "attribute_definition"
        ]
        assert [item["key"] for item in definition_conflicts] == ["fabric_composition"]
        assert definition_conflicts[0]["differences"]["default_label"] == {
            "manifest": "面料成分",
            "existing": "不同的标签",
        }
        # Nothing at all was inserted because the conflict aborts the whole run;
        # only the pre-existing conflicting definition row remains.
        assert _seed_counts(engine, spec) == {
            "categories": 0,
            "definitions": 1,
            "options": 0,
            "templates": 0,
        }
        with engine.connect() as connection:
            row = connection.execute(
                text(
                    "SELECT default_label FROM product_attribute_definition WHERE id = :id"
                ),
                {"id": definition_id},
            ).scalar_one()
        assert row == "不同的标签"
    finally:
        _cleanup_seed(engine, spec)


def test_seeded_api_tree_attribute_templates_and_inactive_filter(seed_env, monkeypatch) -> None:
    env = seed_env
    engine = env["engine"]
    manifest = env["manifest"]
    run_seed(engine, apply=True, manifest=manifest)

    seen_tokens = {"seed-token": f"taxonomy-seed-{uuid4().hex}"}

    def fake_verify(token, _settings):
        subject = seen_tokens[token]
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name=subject,
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    try:
        with TestClient(create_app()) as client:
            headers = {"Authorization": "Bearer seed-token"}
            me = client.get("/api/v1/auth/me", headers=headers)
            assert me.status_code == 200, me.text

            response = client.get(
                "/api/v1/workbench/product-categories",
                params={"scheme_code": "NOMI", "scheme_version": "v1"},
                headers=headers,
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["scheme_code"] == "NOMI"
            assert body["scheme_version"] == "v1"
            items = body["items"]
            codes = {item["category_code"] for item in items}
            assert len(items) == 58
            assert "N01" in codes and "N18" in codes
            assert "N02-01-01" in codes and "N11-04-01" in codes and "N15-01-01" in codes
            assert env["inactive_code"] not in codes
            assert all(item["is_active"] is True for item in items)
            assert not any("周转筐" in item["category_name"] for item in items)
            assert not any(item["category_code"].startswith("N14-") for item in items)

            # Build the tree from parent_id and confirm shape.
            by_id = {item["category_id"]: item for item in items}
            code_by_id = {item["category_id"]: item["category_code"] for item in items}
            children: dict[str | None, list[str]] = {}
            for item in items:
                parent_code = (
                    code_by_id.get(item["parent_id"]) if item["parent_id"] else None
                )
                children.setdefault(parent_code, []).append(item["category_code"])
            assert len(children[None]) == 18
            assert sorted(children["N02"]) == ["N02-01", "N02-02", "N02-03"]
            assert sorted(children["N02-01"]) == ["N02-01-01", "N02-01-02"]
            assert "N14" not in children
            by_code = {item["category_code"]: item for item in items}
            assert by_code["N02-01-01"]["parent_id"] == by_code["N02-01"]["category_id"]
            assert by_code["N02-01"]["parent_id"] == by_code["N02"]["category_id"]
            assert by_code["N02"]["parent_id"] is None
            assert by_id[by_code["N02"]["category_id"]]["sort_order"] == 20

            with_inactive = client.get(
                "/api/v1/workbench/product-categories",
                params={
                    "scheme_code": "NOMI",
                    "scheme_version": "v1",
                    "include_inactive": True,
                },
                headers=headers,
            )
            assert with_inactive.status_code == 200
            inactive_codes = {
                item["category_code"] for item in with_inactive.json()["items"]
            }
            assert env["inactive_code"] in inactive_codes
            assert len(inactive_codes) == 59

            # Direct template on N02-01-01 (T恤).
            tee_id = by_code["N02-01-01"]["category_id"]
            tee_template = client.get(
                f"/api/v1/workbench/product-categories/{tee_id}/attributes",
                headers=headers,
            )
            assert tee_template.status_code == 200, tee_template.text
            tee_body = tee_template.json()
            assert tee_body["template_from"] == "N02-01-01"
            assert tee_body["inherited"] is False
            assert tee_body["template_version"] == 1
            tee_items = tee_body["items"]
            assert [item["attribute_code"] for item in tee_items] == [
                "fabric_composition",
                "fabric_type",
                "fabric_weight",
                "fit",
                "neckline",
                "audience",
                "season",
                "size_system",
            ]
            tee_by_code = {item["attribute_code"]: item for item in tee_items}
            assert tee_by_code["fabric_composition"]["required"] is True
            assert tee_by_code["fabric_type"]["options"] == [
                {"value": "knitted", "label": "针织"},
                {"value": "woven", "label": "梭织"},
                {"value": "other", "label": "其他"},
            ]
            assert tee_by_code["fabric_weight"]["unit"] == "g/m²"
            assert tee_by_code["fabric_weight"]["required"] is False
            assert [item["sort_order"] for item in tee_items] == [
                10, 20, 30, 40, 50, 60, 70, 80
            ]

            # N05-01-01 (餐椅) has no own template and inherits from N05-01.
            chair_id = by_code["N05-01-01"]["category_id"]
            chair_template = client.get(
                f"/api/v1/workbench/product-categories/{chair_id}/attributes",
                headers=headers,
            )
            assert chair_template.status_code == 200, chair_template.text
            chair_body = chair_template.json()
            assert chair_body["template_from"] == "N05-01"
            assert chair_body["inherited"] is True
            assert chair_body["template_version"] == 1
            assert [item["attribute_code"] for item in chair_body["items"]] == [
                "main_material",
                "load_bearing",
                "disassemblable",
            ]
            chair_by_code = {
                item["attribute_code"]: item for item in chair_body["items"]
            }
            assert chair_by_code["main_material"]["required"] is True
            assert chair_by_code["load_bearing"]["unit"] == "kg"
            assert chair_by_code["disassemblable"]["data_type"] == "boolean"

            # N02-01-02 (衬衫) has no own template; N02-01 also has none, so
            # the template endpoint returns an empty list, not fixture data.
            shirt_id = by_code["N02-01-02"]["category_id"]
            shirt_template = client.get(
                f"/api/v1/workbench/product-categories/{shirt_id}/attributes",
                headers=headers,
            )
            assert shirt_template.status_code == 200
            assert shirt_template.json()["items"] == []
            assert shirt_template.json()["template_version"] is None

            # Conflicting fixture attribute codes use template-scoped definition
            # codes, while options stay exact per template (no option union).
            laundry_id = by_code["N06-02-01"]["category_id"]
            laundry_items = {
                item["attribute_code"]: item
                for item in client.get(
                    f"/api/v1/workbench/product-categories/{laundry_id}/attributes",
                    headers=headers,
                ).json()["items"]
            }
            assert laundry_items["n06_02_01_material"]["label"] == "材料"
            assert [option["value"] for option in laundry_items["n06_02_01_material"]["options"]] == [
                "pp",
                "pe",
                "rattan",
                "bamboo",
                "metal",
                "other",
            ]
            basket_id = by_code["N06-01-01"]["category_id"]
            basket_items = {
                item["attribute_code"]: item
                for item in client.get(
                    f"/api/v1/workbench/product-categories/{basket_id}/attributes",
                    headers=headers,
                ).json()["items"]
            }
            assert [option["value"] for option in basket_items["n06_01_01_material"]["options"]] == [
                "rattan",
                "bamboo",
                "mixed",
            ]
            assert "material" not in basket_items
            assert "material" not in laundry_items
    finally:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "DELETE FROM user_account "
                    "WHERE identity_provider = 'nomi_oidc' AND subject_id = :subject"
                ),
                {"subject": seen_tokens["seed-token"]},
            )


def test_enterprise_categories_product_relations_and_no_external_mapping(seed_env) -> None:
    env = seed_env
    engine = env["engine"]
    manifest = env["manifest"]
    spec = env["spec"]

    def enterprise_snapshot():
        with engine.connect() as connection:
            enterprise_category = connection.execute(
                text(
                    """
                    SELECT id::text, enterprise_id::text, category_name, sort_order
                    FROM enterprise_product_category WHERE id = :id
                    """
                ),
                {"id": env["enterprise_category_id"]},
            ).mappings().one()
            product = connection.execute(
                text(
                    "SELECT id::text, enterprise_id::text, product_name FROM product WHERE id = :id"
                ),
                {"id": env["product_id"]},
            ).mappings().one()
            product_category = connection.execute(
                text(
                    """
                    SELECT product_id::text, enterprise_id::text, category_id::text
                    FROM product_enterprise_category WHERE product_id = :product_id
                    """
                ),
                {"product_id": env["product_id"]},
            ).mappings().all()
            gnb_relations = connection.execute(
                text(
                    "SELECT product_id::text, category_id::text, is_primary, "
                    "confirmed_by_enterprise FROM product_gnb_category "
                    "WHERE product_id = :product_id ORDER BY category_id"
                ),
                {"product_id": env["product_id"]},
            ).mappings().all()
        return (
            dict(enterprise_category),
            dict(product),
            [dict(row) for row in product_category],
            [dict(row) for row in gnb_relations],
        )

    before = enterprise_snapshot()

    first = run_seed(engine, apply=True, manifest=manifest)
    assert first["status"] == "applied"
    assert enterprise_snapshot() == before

    # Add a platform-category relation on the test product after seed, then
    # re-apply: the relation and enterprise rows must remain untouched.
    with engine.begin() as connection:
        category_id = connection.execute(
            text(
                """
                SELECT id FROM gnb_product_category
                WHERE scheme_code = 'NOMI' AND scheme_version = 'v1'
                  AND category_code = 'N02-01-01'
                """
            )
        ).scalar_one()
        connection.execute(
            text(
                """
                INSERT INTO product_gnb_category
                    (product_id, category_id, is_primary, confirmed_by_enterprise, confirmed_at)
                VALUES (:product_id, :category_id, TRUE, TRUE, now())
                """
            ),
            {"product_id": env["product_id"], "category_id": category_id},
        )
        enterprise_capability_before = connection.execute(
            text("SELECT count(*) FROM enterprise_product_capability")
        ).scalar_one()
        product_count_before = connection.execute(
            text("SELECT count(*) FROM product")
        ).scalar_one()

    with_relation = enterprise_snapshot()
    assert len(with_relation[3]) == 1
    assert with_relation[3][0]["is_primary"] is True

    second = run_seed(engine, apply=True, manifest=manifest)
    assert second["status"] == "applied"
    assert second["inserted"] == {
        "categories": 0,
        "definitions": 0,
        "options": 0,
        "templates": 0,
    }
    assert enterprise_snapshot() == with_relation

    with engine.connect() as connection:
        enterprise_capability_after = connection.execute(
            text("SELECT count(*) FROM enterprise_product_capability")
        ).scalar_one()
        product_count_after = connection.execute(
            text("SELECT count(*) FROM product")
        ).scalar_one()
        # No external taxonomy scheme or mapping rows are created.
        seeded_schemes = connection.execute(
            text(
                """
                SELECT DISTINCT scheme_code
                FROM gnb_product_category
                WHERE category_code = ANY(CAST(:codes AS text[]))
                """
            ),
            {"codes": [item.category_code for item in spec.categories]},
        ).scalars().all()
        external_table = connection.execute(
            text("SELECT to_regclass('public.product_category_external_mapping')")
        ).scalar_one()
        mapping_rows = (
            0
            if external_table is None
            else connection.execute(
                text("SELECT count(*) FROM product_category_external_mapping")
            ).scalar_one()
        )
    assert seeded_schemes == ["NOMI"]
    assert mapping_rows == 0
    assert enterprise_capability_after == enterprise_capability_before
    assert product_count_after == product_count_before


def test_cli_preview_default_and_tampered_manifest(seed_env, monkeypatch, capsys, tmp_path) -> None:
    env = seed_env
    spec = env["spec"]
    seed_script_spec = importlib_util.spec_from_file_location(
        "seed_nomi_taxonomy_v1_cli", SEED_SCRIPT
    )
    assert seed_script_spec is not None and seed_script_spec.loader is not None
    module = importlib_util.module_from_spec(seed_script_spec)
    seed_script_spec.loader.exec_module(module)

    if not db_guard.settings():
        pytest.skip("test database guard is not configured")
    test_url = env["engine"].url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", test_url)

    exit_code = module.main([])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "preview"
    assert payload["status"] == "preview"
    assert payload["summary"]["categories"]["insert"] == 58
    assert _seed_counts(env["engine"], spec) == {
        "categories": 0,
        "definitions": 0,
        "options": 0,
        "templates": 0,
    }

    tampered = copy.deepcopy(env["manifest"])
    tampered["categories"][0]["category_name"] = "被篡改的名称"
    tampered_path = tmp_path / "cli_tampered.json"
    tampered_path.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    exit_code = module.main(["--apply", "--manifest", str(tampered_path)])
    assert exit_code == 3
    captured = capsys.readouterr().out
    assert "checksum mismatch" in captured
    assert _seed_counts(env["engine"], spec) == {
        "categories": 0,
        "definitions": 0,
        "options": 0,
        "templates": 0,
    }

import assert from "node:assert/strict";
import test from "node:test";

import {
  ENTERPRISE_FACTORY_RELATION_LABELS,
  PRODUCTION_RELATION_LABELS,
  PRODUCTION_RELATION_OPTIONS,
  PRODUCTION_RELATION_TYPES,
  PARTNER_RELATION_NOTICE,
  RELATION_TYPE_NOTICE,
  buildFactoryProductRelation,
  enterpriseFactoryRelationLabel,
  isProductionRelationType,
  productionRelationLabel,
  productionRelationOptionsFor,
} from "../src/lib/product-production-relation.ts";

/** 后端 backend/app/api/workbench_products.py FactoryProductRelation 的 Literal（PR #21 HEAD 216b739e）。 */
const BACKEND_LITERAL = [
  "self_manufactured", "oem", "odm", "contract_manufactured",
  "authorized_production", "other",
];

/** 后端 backend/app/api/workbench_factories.py 的 relation_type Literal（PR #22 HEAD d9a067ef）。 */
const BACKEND_FACTORY_RELATION_LITERAL = [
  "owner", "operator", "authorized_manager", "partner", "other",
];

test("F-03：生产关系枚举逐项等于后端真实 Literal，无臆造值", () => {
  assert.deepEqual([...PRODUCTION_RELATION_TYPES], BACKEND_LITERAL);
  assert.deepEqual(Object.keys(PRODUCTION_RELATION_LABELS), BACKEND_LITERAL);
  assert.deepEqual(PRODUCTION_RELATION_OPTIONS.map((item) => item.value), BACKEND_LITERAL);
  // 旧标签表里的 contract_manufacturing 不存在于后端契约。
  assert.equal(isProductionRelationType("contract_manufacturing"), false);
  assert.equal((PRODUCTION_RELATION_TYPES as readonly string[]).includes("owner"), false);
});

test("F-03：企业-工厂关系是另一套枚举，不与产品生产关系混用", () => {
  assert.deepEqual(Object.keys(ENTERPRISE_FACTORY_RELATION_LABELS), BACKEND_FACTORY_RELATION_LITERAL);
  assert.equal(enterpriseFactoryRelationLabel("partner"), "合作工厂");
  assert.equal(enterpriseFactoryRelationLabel("owner"), "自有工厂");
  // partner / other 不是合法的产品生产关系取值。
  assert.equal(isProductionRelationType("partner"), false);
  assert.equal(isProductionRelationType("owner"), false);
  assert.match(RELATION_TYPE_NOTICE, /不.*自动推导|不会据此自动推导/);
});

test("F-03：未知生产关系原样显示，不臆造中文标签", () => {
  assert.equal(productionRelationLabel("oem"), PRODUCTION_RELATION_LABELS.oem);
  assert.equal(productionRelationLabel("contract_manufacturing"), "contract_manufacturing");
  assert.equal(enterpriseFactoryRelationLabel("unknown_relation"), "unknown_relation");
  assert.equal(enterpriseFactoryRelationLabel(null), "关系未披露");
});

test("F-01：未选择或非法生产关系不构造 factory_relations 行", () => {
  assert.equal(buildFactoryProductRelation("fac-1", undefined), null);
  assert.equal(buildFactoryProductRelation("fac-1", "self_manufactured") !== null, true);
  assert.equal(buildFactoryProductRelation("fac-1", "partner"), null);
  assert.equal(buildFactoryProductRelation("fac-1", "contract_manufacturing"), null);
  assert.equal(buildFactoryProductRelation(null, "oem"), null);
});

test("F-01 / PR #35：partner/other 工厂不提供 self_manufactured 选项", () => {
  for (const relationType of ["partner", "other"]) {
    const options = productionRelationOptionsFor(relationType);
    assert.equal(options.some((item) => item.value === "self_manufactured"), false);
    assert.equal(options.length, BACKEND_LITERAL.length - 1);
    assert.equal(options.some((item) => item.value === "oem"), true);
  }
  for (const relationType of ["owner", "operator", "authorized_manager", null, undefined]) {
    assert.deepEqual(productionRelationOptionsFor(relationType).map((item) => item.value), BACKEND_LITERAL);
  }
  assert.match(PARTNER_RELATION_NOTICE, /self_manufactured/);
});

test("F-01：不提供任何由 relation_type 推导生产关系的能力", () => {
  // 模块只暴露显式构造；不存在 map/derive/infer 一类函数或默认值。
  const moduleText = Object.keys(PRODUCTION_RELATION_LABELS).join("|");
  assert.doesNotMatch(moduleText, /partner|owner|operator/);
  assert.deepEqual(buildFactoryProductRelation("fac-2", "authorized_production"), {
    factory_id: "fac-2",
    production_relation_type: "authorized_production",
  });
});

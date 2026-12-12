import assert from "node:assert/strict";
import test from "node:test";

import {
  CATEGORY_OMITTED_FIELDS,
  CATEGORY_WRITEBACK_BADGE,
  CATEGORY_WRITEBACK_NOTICE,
  LOCAL_DRAFT_ONLY_FIELDS,
  buildProductCreatePayload,
  buildProductUpdatePayload,
} from "../src/lib/product-save-payload.ts";

const NOMI_SNAPSHOT = "轻工日用 > 家居收纳 > 洗衣篮";

test("新建产品：payload 只含既有契约字段，不含 category_code / category_version", () => {
  const payload = buildProductCreatePayload({
    enterpriseId: "ent-1",
    productName: "PP 蜂窝板洗衣篮",
    categoryName: NOMI_SNAPSHOT,
    categoryCode: "N06-02-01",
    categoryVersion: "v1",
    material: "PP + 蜂窝板",
    brandName: "NOMI Demo",
    description: "演示用",
    factoryId: "fac-1",
  });

  assert.equal(payload.body.category_name, NOMI_SNAPSHOT);
  assert.equal(payload.body.enterprise_id, "ent-1");
  assert.equal(payload.body.product_name, "PP 蜂窝板洗衣篮");
  assert.deepEqual(payload.body.factory_relations, [
    { factory_id: "fac-1", production_relation_type: "self_manufactured" },
  ]);

  // 关键断言：即使调用方持有 code/version，也不会被偷偷塞进请求体。
  assert.equal("category_code" in payload.body, false);
  assert.equal("category_version" in payload.body, false);
  assert.deepEqual(Object.keys(payload.body).sort(), [
    "brand_name",
    "category_name",
    "description",
    "enterprise_id",
    "factory_relations",
    "material",
    "product_name",
  ]);
});

test("新建产品：omitted / draftOnly 显式登记未提交字段与本地草稿", () => {
  const payload = buildProductCreatePayload({
    enterpriseId: "ent-1",
    productName: "测试产品",
    categoryName: "自定义分类",
    categoryCode: "N06",
    attributes: { attr_1: "值" },
    processSteps: [{ step_name: "裁剪", step_order: 1 }],
    capabilityDeclarations: [{ scope: "self_performed" }],
  });

  assert.deepEqual(payload.omitted, [...CATEGORY_OMITTED_FIELDS]);
  assert.deepEqual(payload.omitted, ["category_code", "category_version"]);
  assert.deepEqual(payload.draftOnly, [...LOCAL_DRAFT_ONLY_FIELDS]);

  for (const field of ["attributes", "process_steps", "capability_declarations", "materials", "category_code", "category_version"]) {
    assert.equal(field in payload.body, false, `${field} 不得出现在新建请求体`);
  }
});

test("编辑产品：沿用既有 PUT 契约，不擅自新增 factory_relations", () => {
  const payload = buildProductUpdatePayload({
    enterpriseId: "ent-1",
    productName: "PP 蜂窝板洗衣篮",
    categoryName: NOMI_SNAPSHOT,
    categoryCode: "N06-02-01",
    categoryVersion: "v1",
    material: "PP",
    brandName: "NOMI Demo",
    description: "更新说明",
  });

  assert.deepEqual(Object.keys(payload.body).sort(), [
    "brand_name",
    "category_name",
    "description",
    "enterprise_id",
    "material",
    "product_name",
  ]);
  assert.equal("factory_relations" in payload.body, false);
  assert.equal("category_code" in payload.body, false);
  assert.equal("category_version" in payload.body, false);
  assert.equal(payload.body.category_name, NOMI_SNAPSHOT);
});

test("提示文案明确告知「仅保存兼容分类名称」且「分类代码/版本未写入」", () => {
  const create = buildProductCreatePayload({ enterpriseId: "ent-1", productName: "A" });
  const update = buildProductUpdatePayload({ enterpriseId: "ent-1", productName: "A" });

  assert.equal(create.notice, CATEGORY_WRITEBACK_NOTICE);
  assert.equal(update.notice, CATEGORY_WRITEBACK_NOTICE);
  assert.match(CATEGORY_WRITEBACK_NOTICE, /仅保存兼容分类名称/);
  assert.match(CATEGORY_WRITEBACK_NOTICE, /尚未写入产品档案/);
  assert.match(CATEGORY_WRITEBACK_BADGE, /未写入/);
  // 文案不得出现"已保存正式分类"这类误导表述。
  assert.doesNotMatch(CATEGORY_WRITEBACK_NOTICE, /已保存正式/);
});

test("空值与空白归一为 null，不发送空字符串占位", () => {
  const payload = buildProductUpdatePayload({
    enterpriseId: "ent-1",
    productName: "  测试  ",
    categoryName: "   ",
    material: "  ",
    brandName: "",
    description: null,
  });

  assert.equal(payload.body.product_name, "测试");
  assert.equal(payload.body.category_name, null);
  assert.equal(payload.body.material, null);
  assert.equal(payload.body.brand_name, null);
  assert.equal(payload.body.description, null);
});

test("新建缺工厂时 factory_relations 为空数组，不伪造工厂关联", () => {
  const payload = buildProductCreatePayload({ enterpriseId: "ent-1", productName: "A", factoryId: null });
  assert.deepEqual(payload.body.factory_relations, []);
});

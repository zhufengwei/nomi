import assert from "node:assert/strict";
import test from "node:test";

import {
  CATEGORY_OMITTED_FIELDS,
  CATEGORY_WRITEBACK_BADGE,
  CATEGORY_WRITEBACK_NOTICE,
  LOCAL_DRAFT_ONLY_FIELDS,
  buildProductCreatePayload,
  buildProductUpdatePayload,
  productBasicsEditBlockReason,
  sanitizeRevisionProductRows,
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
    // F-01：生产关系由用户明确选择，构造层不再回退到后端默认值。
    productionRelationType: "self_manufactured",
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

test("提示文案说明「平台分类走 /classification」且「本表单只提交企业自定义文本」", () => {
  const create = buildProductCreatePayload({ enterpriseId: "ent-1", productName: "A" });
  const update = buildProductUpdatePayload({ enterpriseId: "ent-1", productName: "A" });

  assert.equal(create.notice, CATEGORY_WRITEBACK_NOTICE);
  assert.equal(update.notice, CATEGORY_WRITEBACK_NOTICE);
  assert.match(CATEGORY_WRITEBACK_NOTICE, /classification/);
  assert.match(CATEGORY_WRITEBACK_NOTICE, /primary_category_id/);
  assert.match(CATEGORY_WRITEBACK_NOTICE, /企业自定义分类文本/);
  // F-04：后端 _get_or_create_category 会新增/复用 enterprise_product_category。
  assert.match(CATEGORY_WRITEBACK_NOTICE, /新增或复用企业分类字典项/);
  assert.doesNotMatch(CATEGORY_WRITEBACK_NOTICE, /不会改动企业分类字典/);
  assert.match(CATEGORY_WRITEBACK_BADGE, /平台主分类/);
  // 文案不得出现"已保存正式分类"这类误导表述。
  assert.doesNotMatch(CATEGORY_WRITEBACK_NOTICE, /已保存正式/);
  // 工艺路线是唯一仍未持久化的草稿字段（后端无字段/端点）。
  assert.deepEqual([...LOCAL_DRAFT_ONLY_FIELDS], ["process_steps"]);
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

test("F-01：指定工厂但未明确选择生产关系，拒绝构造 payload，不回退 self_manufactured", () => {
  assert.throws(
    () => buildProductCreatePayload({ enterpriseId: "ent-1", productName: "A", factoryId: "fac-1" }),
    /明确选择产品与工厂的生产关系/,
  );
  assert.throws(
    () => buildProductCreatePayload({ enterpriseId: "ent-1", productName: "A", factoryId: "fac-1", productionRelationType: "contract_manufacturing" }),
    /明确选择产品与工厂的生产关系/,
  );
});

test("F-01：合作工厂 + 用户明确选择 oem，按选择写入且不推导自有生产", () => {
  const payload = buildProductCreatePayload({
    enterpriseId: "ent-1",
    productName: "A",
    factoryId: "fac-partner",
    productionRelationType: "oem",
  });
  assert.deepEqual(payload.body.factory_relations, [
    { factory_id: "fac-partner", production_relation_type: "oem" },
  ]);
  assert.doesNotMatch(JSON.stringify(payload.body), /self_manufactured/);
});


test("入库快照清洗：带 NOMI code 的行，路径名称随 code 一并清除", () => {
  const cleaned = sanitizeRevisionProductRows([
    { product_name: "洗衣篮", category_code: "N06-02-01", category_version: "v1", category_name: "家居与收纳用品 / 洗衣收纳 / 洗衣篮" },
  ]);
  assert.equal(cleaned[0].category_code, null);
  assert.equal(cleaned[0].category_version, null);
  assert.equal(cleaned[0].category_name, null);
  assert.equal(cleaned[0].product_name, "洗衣篮");
});

test("入库快照清洗：企业自定义文本即使等于一级/中间分类名，也不得被清空", () => {
  // 旧实现按「名称命中 fixture 全路径」清空名称，会把这类合法企业文本一起删掉
  const cases = [
    "家居与收纳用品",
    "家居与收纳用品 / 洗衣收纳",
    "家具",
    "企业自有分类：藤编系列",
  ];
  const cleaned = sanitizeRevisionProductRows(
    cases.map((name, index) => ({ product_name: `P${index}`, category_code: null, category_name: name })),
  );
  assert.deepEqual(cleaned.map((row) => row.category_name), cases);
  assert.deepEqual(cleaned.map((row) => row.category_code), [null, null, null, null]);
});

test("入库快照清洗：code 为空串（表单默认值）按企业自定义文本处理", () => {
  const cleaned = sanitizeRevisionProductRows([{ product_name: "P", category_code: "", category_name: "家居与收纳" }]);
  assert.equal(cleaned[0].category_name, "家居与收纳");
  assert.equal(cleaned[0].category_code, null);
});

test("编辑基本资料门禁：未设置任何分类时允许保存（与新建一致，D-8）", () => {
  for (const taxonomySource of ["not_published", "contract_fixture", "api"] as const) {
    assert.equal(
      productBasicsEditBlockReason({ productName: "NOMI Browser Product Updated", categoryCode: null, taxonomySource }),
      null,
      `taxonomySource=${taxonomySource} 时分类为空不得阻断基本资料更新`,
    );
  }
  // 空字符串 code 同样视为未选择
  assert.equal(
    productBasicsEditBlockReason({ productName: "P", categoryCode: "", taxonomySource: "not_published" }),
    null,
  );
});

test("编辑基本资料门禁：空白产品名称仍被拒绝", () => {
  assert.equal(
    productBasicsEditBlockReason({ productName: "   ", categoryCode: null, taxonomySource: "api" }),
    "产品名称不能为空",
  );
});

test("编辑基本资料门禁：显式选择不可写入的平台分类仍被拒绝（样例/未发布）", () => {
  for (const taxonomySource of ["not_published", "contract_fixture"] as const) {
    const reason = productBasicsEditBlockReason({ productName: "P", categoryCode: "N06-02-01", taxonomySource });
    assert.ok(reason && reason.length > 0, `taxonomySource=${taxonomySource} 必须给出拒绝原因`);
  }
  assert.equal(
    productBasicsEditBlockReason({ productName: "P", categoryCode: "N06-02-01", taxonomySource: "api" }),
    null,
  );
});

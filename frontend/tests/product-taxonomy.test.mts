import assert from "node:assert/strict";
import test from "node:test";

import {
  CAPABILITY_DISCLAIMER,
  NOMI_TAXONOMY_FIXTURE,
  attributeTemplateFor,
  buildCategoryTree,
  categoryByCode,
  categoryPath,
  categoryPathLabel,
  createCapabilityDeclaration,
  legacyCategoryCompat,
  moveProcessStep,
  normalizeProcessSteps,
  validateProcessSteps,
} from "../src/lib/product-taxonomy.ts";

test("分类样例：编码唯一、父节点存在、方案固定为 NOMI/v1、18 个一级分类", () => {
  const codes = new Set(NOMI_TAXONOMY_FIXTURE.map((item) => item.code));
  assert.equal(codes.size, NOMI_TAXONOMY_FIXTURE.length, "分类编码必须唯一");
  for (const item of NOMI_TAXONOMY_FIXTURE) {
    assert.equal(item.scheme_code, "NOMI");
    assert.equal(item.scheme_version, "v1");
    if (item.parent_code !== null) {
      assert.ok(codes.has(item.parent_code), `父分类不存在：${item.code} -> ${item.parent_code}`);
    }
  }
  assert.equal(NOMI_TAXONOMY_FIXTURE.filter((item) => item.parent_code === null).length, 18);
});

test("classify path 与显示名来自分类树，不拼装材料/工艺", () => {
  assert.deepEqual(categoryPath("N02-01-01").map((item) => item.name), ["服装与服饰", "上衣", "T 恤"]);
  assert.equal(categoryPathLabel("N06-02-01"), "家居与收纳用品 / 洗衣收纳 / 洗衣篮");
  assert.equal(categoryPathLabel("N99"), "");
  assert.equal(categoryByCode("N99"), null);
});

test("分类树：只输出启用节点，层级挂在正确父节点下", () => {
  const tree = buildCategoryTree();
  const clothing = tree.find((node) => node.value === "N02");
  assert.ok(clothing?.children?.length, "服装应包含二级分类");
  assert.deepEqual(clothing?.children?.map((node) => node.value), ["N02-01", "N02-02", "N02-03"]);
  const hidden = buildCategoryTree([{ code: "X1", name: "停用", parent_code: null, scheme_code: "NOMI", scheme_version: "v1", is_active: false }]);
  assert.deepEqual(hidden, []);
});

test("分类变更会切换属性模板，且不同分类字段不混用", () => {
  const tshirt = attributeTemplateFor("N02-01-01");
  const laundryBasket = attributeTemplateFor("N06-02-01");
  assert.ok(tshirt && laundryBasket);
  assert.equal(tshirt.template_from, "N02-01-01");
  assert.equal(tshirt.inherited, false);
  const tshirtCodes = tshirt.items.map((item) => item.attribute_code);
  const basketCodes = laundryBasket.items.map((item) => item.attribute_code);
  assert.ok(tshirtCodes.includes("fabric_composition"));
  assert.ok(!basketCodes.includes("fabric_composition"), "洗衣篮不应出现服装属性");
  assert.ok(basketCodes.includes("stackable"));
  assert.ok(!tshirtCodes.includes("stackable"), "T 恤不应出现收纳属性");
});

test("子类未配置模板时向上继承最近祖先，并标记 inherited", () => {
  const inherited = attributeTemplateFor("N05-01-01");
  assert.ok(inherited);
  assert.equal(inherited.template_from, "N05-01");
  assert.equal(inherited.inherited, true);
  const own = attributeTemplateFor("N05-01-02");
  assert.ok(own);
  assert.equal(own.template_from, "N05-01-02");
  assert.equal(own.inherited, false);
  assert.ok(own.items.some((item) => item.attribute_code === "surface"), "办公椅应有独立模板字段");
});

test("无模板分类返回 null，不编造字段", () => {
  assert.equal(attributeTemplateFor("N03"), null);
  assert.equal(attributeTemplateFor("N99"), null);
  assert.equal(attributeTemplateFor(null), null);
});

test("企业自定义分类：原名保留，仅同名时给建议且不自动改写", () => {
  const matched = legacyCategoryCompat("T 恤");
  assert.equal(matched.label, "T 恤");
  assert.equal(matched.suggested_code, "N02-01-01");
  assert.equal(matched.suggestion_only, true);

  const custom = legacyCategoryCompat("  手工藤篮（自有叫法）  ");
  assert.equal(custom.label, "手工藤篮（自有叫法）");
  assert.equal(custom.suggested_code, null);
  assert.equal(legacyCategoryCompat("").label, "");
});

test("工序排序：上移/下移保持其余顺序，越界不改变列表", () => {
  const steps = [
    { process_name: "裁剪" },
    { process_name: "缝制" },
    { process_name: "质检" },
  ];
  assert.deepEqual(moveProcessStep(steps, 2, 0).map((item) => item.process_name), ["质检", "裁剪", "缝制"]);
  assert.deepEqual(moveProcessStep(steps, 0, 1).map((item) => item.process_name), ["缝制", "裁剪", "质检"]);
  assert.deepEqual(moveProcessStep(steps, 0, 0), steps);
  assert.deepEqual(moveProcessStep(steps, -1, 2).map((item) => item.process_name), ["裁剪", "缝制", "质检"]);
  assert.deepEqual(moveProcessStep(steps, 0, 5).map((item) => item.process_name), ["裁剪", "缝制", "质检"]);
});

test("工序规范化：过滤空行、按当前顺序重排 step_order", () => {
  const normalized = normalizeProcessSteps([
    { process_name: "  裁剪 ", process_description: " 按纸样 " },
    { process_name: "   " },
    { process_name: "缝制", process_description: "" },
  ]);
  assert.deepEqual(normalized, [
    { process_name: "裁剪", process_description: "按纸样", step_order: 1 },
    { process_name: "缝制", process_description: "", step_order: 2 },
  ]);
});

test("工序校验：空列表、缺名称、重名都被拒绝", () => {
  assert.deepEqual(validateProcessSteps([]), ["至少需要一道工序"]);
  assert.deepEqual(validateProcessSteps([{ process_name: "  " }]), ["第 1 道工序缺少名称"]);
  const duplicated = validateProcessSteps([{ process_name: "缝制" }, { process_name: "缝制" }]);
  assert.equal(duplicated.length, 1);
  assert.match(duplicated[0], /工序名称重复/);
  assert.deepEqual(validateProcessSteps([{ process_name: "裁剪" }, { process_name: "缝制" }]), []);
});

test("企业可生产产品类型是独立声明：无产品字段、标注自主申报、不自动创建产品", () => {
  const declaration = createCapabilityDeclaration({
    category_code: "N06-02-01",
    category_label: "家居与收纳用品 / 洗衣收纳 / 洗衣篮",
    capability_scope: "mixed",
    declaration_note: "注塑自制，编织外协",
    factory_profile_id: "f-1",
  });
  assert.equal(declaration.source_kind, "enterprise_declared");
  assert.equal(declaration.status, "draft");
  assert.equal(declaration.category_version, "v1");
  assert.equal(declaration.capability_scope, "mixed");
  assert.ok(!("product_id" in declaration), "能力声明不得携带产品档案字段");
  assert.ok(!("verified" in declaration));
  assert.equal(CAPABILITY_DISCLAIMER, "企业自主申报，非 NOMI 认证");
  const withoutFactory = createCapabilityDeclaration({ category_code: "N08-01-01", category_label: "塑料与橡胶制品 / 日用塑料容器 / 塑料水桶" });
  assert.equal(withoutFactory.factory_profile_id, null, "工厂关联可选");
  assert.equal(withoutFactory.capability_scope, "self_performed");
});

/**
 * 真实 API 接线的纯逻辑单测（PR #21 契约映射）。
 *
 * 只测「输入什么、映射成什么」：不发请求、不碰 DOM。请求路径与载荷形状由
 * e2e/run-e2e.mjs 的 S13 在真实浏览器里断言，两者不互相替代。
 */
import assert from "node:assert/strict";
import test from "node:test";

import { ApiError, apiErrorServerDetail } from "../src/lib/api.ts";
import {
  attributeTemplateApiPath,
  categoryIdOf,
  mapAttributeTemplate,
  mapAttributeTemplateItem,
  NOMI_TAXONOMY_FIXTURE,
  type NomiCategory,
} from "../src/lib/product-taxonomy.ts";

const API_CATEGORIES: NomiCategory[] = [
  { category_id: "11111111-1111-1111-1111-111111111111", code: "N06", name: "家居与收纳用品", parent_code: null, scheme_code: "NOMI", scheme_version: "v1", is_active: true },
  { category_id: "22222222-2222-2222-2222-222222222222", code: "N06-02", name: "洗衣收纳", parent_code: "N06", scheme_code: "NOMI", scheme_version: "v1", is_active: true },
  { category_id: "33333333-3333-3333-3333-333333333333", code: "N06-02-01", name: "洗衣篮", parent_code: "N06-02", scheme_code: "NOMI", scheme_version: "v1", is_active: true },
];

test("属性模板路径：走 workbench 前缀并对 category_id 编码", () => {
  assert.equal(
    attributeTemplateApiPath("33333333-3333-3333-3333-333333333333"),
    "workbench/product-categories/33333333-3333-3333-3333-333333333333/attributes",
  );
  assert.match(attributeTemplateApiPath("a/b"), /^workbench\/product-categories\/a%2Fb\/attributes$/);
});

test("平台分类 ID 只来自接口数据；契约样例没有 UUID，必须返回 null", () => {
  assert.equal(categoryIdOf("N06-02-01", API_CATEGORIES), "33333333-3333-3333-3333-333333333333");
  // fixture 节点没有 category_id —— 拿它去请求模板只会 404/422，所以这里必须为 null
  assert.equal(categoryIdOf("N06-02-01", NOMI_TAXONOMY_FIXTURE), null);
  assert.equal(categoryIdOf(null, API_CATEGORIES), null);
  assert.equal(categoryIdOf("不存在", API_CATEGORIES), null);
});

test("属性模板条目：未知 data_type 降级为 text，不臆造数字控件", () => {
  const mapped = mapAttributeTemplateItem({
    attribute_code: "weird",
    label: "未知类型字段",
    data_type: "geo_point",
    required: true,
  });
  assert.ok(mapped);
  assert.equal(mapped.data_type, "text");
  assert.equal(mapped.required, true);

  // 缺 code 或 label 的条目直接丢弃，不用占位名糊上去
  assert.equal(mapAttributeTemplateItem({ label: "无 code" }), null);
  assert.equal(mapAttributeTemplateItem({ attribute_code: "no_label" }), null);
});

test("属性模板选项：数组与字典两种形态都能映射，空选项不返回 options", () => {
  const list = mapAttributeTemplateItem({
    attribute_code: "material",
    label: "材料",
    data_type: "single_select",
    options: [{ value: "pp", label: "PP" }, { value: "" , label: "空值应丢弃" }],
  });
  assert.deepEqual(list?.options, [{ value: "pp", label: "PP" }]);

  const dict = mapAttributeTemplateItem({
    attribute_code: "forming",
    label: "成型方式",
    data_type: "single_select",
    options: { injection: "注塑", weaving: "编织" },
  });
  assert.deepEqual(dict?.options, [
    { value: "injection", label: "注塑" },
    { value: "weaving", label: "编织" },
  ]);

  const none = mapAttributeTemplateItem({ attribute_code: "note", label: "备注", data_type: "text", options: [] });
  assert.equal("options" in (none as object), false);
});

test("属性模板整体映射：空 items 视为「该分类没有模板」，不生成空壳对象", () => {
  assert.equal(mapAttributeTemplate({ items: [] }, "N06-02-01"), null);
  assert.equal(mapAttributeTemplate(null, "N06-02-01"), null);

  const template = mapAttributeTemplate({
    template_from: "N06-02",
    inherited: true,
    items: [
      { attribute_code: "volume", label: "容量", data_type: "measurement", unit: "L" },
      { attribute_code: "bad" },
    ],
  }, "N06-02-01");
  assert.ok(template);
  assert.equal(template.category_code, "N06-02-01");
  assert.equal(template.template_from, "N06-02");
  assert.equal(template.inherited, true);
  assert.equal(template.items.length, 1, "缺 label 的条目必须被丢弃");
  assert.equal(template.items[0].unit, "L");
});

test("服务端 detail 原文：字符串、对象 message 都能取出，非 ApiError 返回 null", () => {
  assert.equal(apiErrorServerDetail(new ApiError(409, "A model referenced by images cannot be removed")),
    "A model referenced by images cannot be removed");
  assert.equal(apiErrorServerDetail(new ApiError(409, { code: "product_version_conflict", message: "Product configuration changed" })),
    "Product configuration changed");
  assert.equal(apiErrorServerDetail(new ApiError(422, null)), null);
  assert.equal(apiErrorServerDetail(new Error("boom")), null);
  assert.equal(apiErrorServerDetail("plain string"), null);
});

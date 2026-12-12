import assert from "node:assert/strict";
import test from "node:test";

import {
  TAXONOMY_API_PATH,
  loadProductTaxonomy,
  mapApiCategories,
  mapApiCategory,
} from "../src/lib/product-taxonomy.ts";
import { NOMI_TAXONOMY_FIXTURE } from "../src/lib/product-taxonomy.ts";

// PR #19 `docs/product/PRODUCT_TAXONOMY_API_CONTRACT_V1.md` §1 是唯一权威：
// 路由在 workbench/ 下，响应扁平且只有 parent_id。
const CONTRACT_PATH = "workbench/product-categories?scheme_code=NOMI&scheme_version=v1";

test("契约路径与 PR #19 §1 完全一致（前缀 workbench/，参数 scheme_code+scheme_version）", () => {
  assert.equal(TAXONOMY_API_PATH, CONTRACT_PATH);
  assert.ok(!TAXONOMY_API_PATH.startsWith("platform/"), "不得停留在旧 platform/ 前缀");
});

test("接口契约命中时使用 api 数据源，不显示契约样例提示", async () => {
  let requested = "";
  const result = await loadProductTaxonomy(async (path) => {
    requested = path;
    return {
      items: [
        { category_code: "N02", category_name: "服装与服饰", parent_id: null },
        { category_code: "N02-01", category_name: "上衣", parent_id: "uuid-n02" },
      ],
    };
  });
  assert.equal(requested, TAXONOMY_API_PATH);
  assert.equal(requested, CONTRACT_PATH);
  assert.equal(result.source, "api");
  assert.equal(result.notice, "");
  assert.deepEqual(result.categories.map((item) => item.code), ["N02", "N02-01"]);
});

test("扁平响应按 parent_id 还原父子关系，不因缺少 parent_code 退化为平铺", async () => {
  const result = await loadProductTaxonomy(async () => ({
    scheme_code: "NOMI",
    scheme_version: "v1",
    items: [
      { category_id: "uuid-n06", category_code: "N06", category_name: "家居与收纳用品", parent_id: null },
      { category_id: "uuid-n06-02", category_code: "N06-02", category_name: "洗衣收纳", parent_id: "uuid-n06" },
      { category_id: "uuid-n06-02-01", category_code: "N06-02-01", category_name: "洗衣篮", parent_id: "uuid-n06-02" },
    ],
  }));
  const byCode = new Map(result.categories.map((item) => [item.code, item]));
  assert.equal(byCode.get("N06")?.parent_code, null);
  assert.equal(byCode.get("N06-02")?.parent_code, "N06");
  assert.equal(byCode.get("N06-02-01")?.parent_code, "N06-02");
  assert.equal(byCode.get("N06-02-01")?.category_id, "uuid-n06-02-01");
});

test("parent_id 乱序返回时仍能正确解析父节点", () => {
  const categories = mapApiCategories([
    { category_id: "c", category_code: "N02-01-01", category_name: "T 恤", parent_id: "b" },
    { category_id: "b", category_code: "N02-01", category_name: "上衣", parent_id: "a" },
    { category_id: "a", category_code: "N02", category_name: "服装与服饰", parent_id: null },
  ]);
  assert.deepEqual(categories.map((item) => [item.code, item.parent_code]), [
    ["N02-01-01", "N02-01"],
    ["N02-01", "N02"],
    ["N02", null],
  ]);
});

test("parent_id 指向未知节点时视为根节点，不臆造父级", () => {
  const categories = mapApiCategories([
    { category_id: "x", category_code: "N99", category_name: "未知挂载点", parent_id: "uuid-missing" },
  ]);
  assert.equal(categories.length, 1);
  assert.equal(categories[0].parent_code, null);
});

test("显式 parent_code 优先于 parent_id 解析结果（兼容字段）", () => {
  const mapped = mapApiCategory(
    { category_code: "N06-02", category_name: "洗衣收纳", parent_code: "N06", parent_id: "uuid-other" },
    () => "N07",
  );
  assert.equal(mapped?.parent_code, "N06");
});

test("接口未就绪时明确降级为 contract_fixture，并保留错误信息", async () => {
  const result = await loadProductTaxonomy(async () => {
    throw new Error("404 mock route not found");
  });
  assert.equal(result.source, "contract_fixture");
  assert.deepEqual(result.categories, NOMI_TAXONOMY_FIXTURE);
  assert.match(result.notice, /未就绪|契约样例/);
  assert.match(String(result.api_error), /404/);
});

test("接口返回空分类 = 尚未发布：不降级、不回退样例、不返回任何可选分类", async () => {
  const result = await loadProductTaxonomy(async () => ({ scheme_code: "NOMI", scheme_version: "v1", items: [] }));
  assert.equal(result.source, "not_published");
  assert.deepEqual(result.categories, []);
  assert.equal(result.api_error, "empty_items");
  assert.match(result.notice, /尚未发布/);
  assert.match(result.notice, /taxonomy not published/);
});

test("异常条目被丢弃，不臆造分类节点", async () => {
  const result = await loadProductTaxonomy(async () => ({
    items: [
      { category_code: "", category_name: "缺编码" },
      { category_code: "N01", category_name: "   " },
      { category_code: " N01 ", category_name: " 纺织与面料 ", parent_code: "  " },
    ],
  }));
  assert.equal(result.source, "api");
  assert.equal(result.categories.length, 1);
  assert.equal(result.categories[0].code, "N01");
  assert.equal(result.categories[0].name, "纺织与面料");
  assert.equal(result.categories[0].parent_code, null);
  assert.equal(result.categories[0].is_active, true);
});

test("mapApiCategory：is_active=false 保留停用语义，缺失字段返回 null", () => {
  assert.equal(mapApiCategory({ category_name: "缺编码" }), null);
  assert.equal(mapApiCategory({ category_code: "N01" }), null);
  const inactive = mapApiCategory({ category_code: "N01", category_name: "纺织", is_active: false });
  assert.equal(inactive?.is_active, false);
  assert.equal(inactive?.category_id, undefined);
});

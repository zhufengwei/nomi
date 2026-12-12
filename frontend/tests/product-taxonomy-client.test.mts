import assert from "node:assert/strict";
import test from "node:test";

import { TAXONOMY_API_PATH, loadProductTaxonomy, mapApiCategory } from "../src/lib/product-taxonomy.ts";
import { NOMI_TAXONOMY_FIXTURE } from "../src/lib/product-taxonomy.ts";

test("接口契约命中时使用 api 数据源，不显示契约样例提示", async () => {
  let requested = "";
  const result = await loadProductTaxonomy(async (path) => {
    requested = path;
    return {
      items: [
        { category_code: "N02", category_name: "服装与服饰", parent_code: null },
        { category_code: "N02-01", category_name: "上衣", parent_code: "N02" },
      ],
    };
  });
  assert.equal(requested, TAXONOMY_API_PATH);
  assert.equal(result.source, "api");
  assert.equal(result.notice, "");
  assert.deepEqual(result.categories.map((item) => item.code), ["N02", "N02-01"]);
  assert.equal(result.categories[1].parent_code, "N02");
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

test("接口返回空分类时也降级，并给出 empty_items 标记", async () => {
  const result = await loadProductTaxonomy(async () => ({ items: [] }));
  assert.equal(result.source, "contract_fixture");
  assert.equal(result.api_error, "empty_items");
  assert.match(result.notice, /空分类/);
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
});

import assert from "node:assert/strict";
import test from "node:test";

import {
  MOQ_DISCLOSURE_NOTICE,
  directoryMoqOf,
  directoryMoqsOf,
  moqDisplayText,
} from "../src/lib/product-directory-moq.ts";

test("F-06：响应带 moq 时展示最小起订量，且只渲染数量与单位", () => {
  const moq = directoryMoqOf({
    product_id: "p-1",
    product_name: "PP 蜂窝板洗衣篮",
    moq: { minimum_quantity: 500, unit_code: "pcs" },
  });
  assert.deepEqual(moq, { minimum_quantity: 500, unit_code: "pcs" });
  assert.equal(moqDisplayText(moq), "最小起订量 500 pcs");
});

test("F-06：响应带 moqs 列表时取首个有效项", () => {
  const moq = directoryMoqOf({
    product_id: "p-1",
    product_name: "藤编收纳篮",
    moqs: [
      { minimum_quantity: "200", unit_code: "sets", note: "整箱" },
      { minimum_quantity: 1000, unit_code: "pcs" },
    ],
  });
  assert.equal(moqDisplayText(moq), "最小起订量 200 sets");
});

test("F-06：后端当前响应无 MOQ 字段时不造假，返回 null", () => {
  // GET /workbench/partners/{id} 与 /supplier-directory/products 的真实形状
  assert.equal(directoryMoqOf({ product_id: "p-1", product_name: "洗衣篮" }), null);
  assert.equal(directoryMoqOf(null), null);
  assert.equal(directoryMoqOf(undefined), null);
  assert.equal(moqDisplayText(null), null);
  assert.equal(directoryMoqOf({ moq: { minimum_quantity: 0, unit_code: "pcs" } }), null);
  assert.equal(directoryMoqOf({ moq: { minimum_quantity: 100, unit_code: "" } }), null);
  assert.equal(directoryMoqOf({ moqs: [{ minimum_quantity: "abc", unit_code: "pcs" }] }), null);
});

test("F-06：PR #35 目录产品详情响应形状（moqs 数组）可取出全部 MOQ", () => {
  // GET /directory/products/{id} 的真实 moqs 元素形状
  const detail = {
    product_id: "dir-prod-1",
    product_name: "PP 蜂窝板洗衣篮",
    moqs: [
      { model_id: null, variant_id: null, minimum_quantity: "500", unit_code: "pcs" },
      { model_id: "model-1", variant_id: null, minimum_quantity: 2000, unit_code: "sets" },
      { model_id: null, variant_id: null, minimum_quantity: 0, unit_code: "pcs" },
    ],
  };
  const moqs = directoryMoqsOf(detail);
  assert.deepEqual(moqs, [
    { minimum_quantity: "500", unit_code: "pcs" },
    { minimum_quantity: 2000, unit_code: "sets" },
  ]);
  assert.deepEqual(moqs.map((item) => moqDisplayText(item)), [
    "最小起订量 500 pcs", "最小起订量 2000 sets",
  ]);
  // 列表接口与 partner detail 响应都没有 moqs
  assert.deepEqual(directoryMoqsOf({ product_id: "p", product_name: "n" }), []);
});

test("F-06：价格相关字段永不被读取或渲染", () => {
  const product = {
    product_id: "p-1",
    product_name: "洗衣篮",
    moq: { minimum_quantity: 500, unit_code: "pcs" },
    price_tiers: [{ minimum_quantity: 500, price_amount: "12.50", currency_code: "CNY" }],
    price_amount: "12.50",
    currency_code: "CNY",
  };
  assert.equal(moqDisplayText(directoryMoqOf(product)), "最小起订量 500 pcs");
  assert.match(MOQ_DISCLOSURE_NOTICE, /只展示最小起订量（MOQ）/);
  assert.match(MOQ_DISCLOSURE_NOTICE, /不展示阶梯价格/);
  assert.doesNotMatch(moqDisplayText(directoryMoqOf(product)) || "", /12\.50|CNY|price/);
});

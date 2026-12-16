/**
 * NOMI-PR41-MOQ-ONLY-SCOPE-001 契约守卫。
 *
 * 产品中心是 MOQ-only：产品界面不得收集、提交或渲染任何价格 / 价格档位字段，
 * mock 后端也不得在列表或详情响应中携带价格字段。此测试为纯静态守卫，
 * 与后端 pytest（API 拒绝/不返回价格数据）互补，不替代浏览器 E2E。
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const pageSource = readFileSync(
  new URL("../src/app/workbench/products/page.tsx", import.meta.url),
  "utf8",
);
const mockSource = readFileSync(new URL("../e2e/mock-server.mjs", import.meta.url), "utf8");

const FORBIDDEN_PRODUCT_PRICE_TOKENS = [
  "price_tier",
  "priceTier",
  "price_amount",
  "currency_code",
  "visibility_scope",
  "价格阶梯",
  "价格披露",
  "币种",
  "单价",
];

test("产品中心页面不包含任何价格/价格档位字段或表单文案", () => {
  for (const token of FORBIDDEN_PRODUCT_PRICE_TOKENS) {
    assert.equal(
      pageSource.includes(token),
      false,
      `products/page.tsx 不应再出现价格契约片段：${token}`,
    );
  }
});

test("产品中心页面仍保留 MOQ、型号规格、图片与共享编辑门禁", () => {
  assert.match(pageSource, /最小起订量（MOQ）/);
  assert.match(pageSource, /商业条款|commercial-terms/);
  assert.match(pageSource, /型号与规格/);
  assert.match(pageSource, /产品图片/);
  assert.match(pageSource, /productBasicsEditBlockReason/);
  assert.match(pageSource, /saveProductBasics/);
  assert.match(pageSource, /<Button onClick={openTermsEditor}>编辑 MOQ<\/Button>/);
});

test("mock 后端产品列表/详情响应不含价格字段，但保留 MOQ 与型号规格", () => {
  for (const token of ["price_tier_count", "price_tiers", "price_amount", "currency_code", "价格阶梯"]) {
    assert.equal(mockSource.includes(token), false, `mock-server.mjs 不应再出现：${token}`);
  }
  assert.match(mockSource, /moq_count: 0/);
  assert.match(mockSource, /moqs: \[\{ moq_id: "moq-1"/);
});

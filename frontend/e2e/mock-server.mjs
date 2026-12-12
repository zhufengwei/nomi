/**
 * NOMI products UI E2E —— 本地 mock 后端（零第三方依赖，仅 Node 内置模块）
 *
 * 目的：让 `node e2e/run-e2e.mjs` 能在无数据库、无外网、无真实凭证的条件下，
 * 复现产品中心 / 入库申请页面需要的读接口与写请求捕获。
 *
 * 边界（不得混淆）：这是 **mock**，不是真实后端联调。它只校验「前端发出的请求
 * 形状与路径」和「页面在给定响应下的渲染与交互」，不代表后端行为正确。
 *
 * 启动：PORT=18091 RECORD_DIR=<tmp> node e2e/mock-server.mjs
 * 特殊端点（仅供 driver 使用，不属于产品契约）：
 *   GET  /__health    探活
 *   GET  /__requests  返回已捕获的写请求记录
 *   POST /__reset     清空记录
 */
import { createServer } from "node:http";

const PORT = Number(process.env.PORT || 18091);
const HOST = "127.0.0.1";

const ACCOUNT = { id: "acc-mock-1", email: "owner@example.test", display_name: "测试所有者" };
const ORGS = {
  items: [{
    enterprise_id: "ent-1",
    legal_name: "示例精密制造（苏州）有限公司",
    membership_role: "owner",
    business_types: "机械制造",
    factory_count: 2,
  }],
};
const FACTORIES = { items: [
  { factory_id: "fac-1", profile_name: "苏州一号工厂" },
  { factory_id: "fac-2", profile_name: "越南协作工厂" },
]};
const PRODUCTS = { items: [{
  product_id: "prod-1",
  product_name: "PP 蜂窝板洗衣篮",
  category_name: "企业自有分类：塑料收纳",
  material: "PP + 蜂窝板",
  brand_name: "NOMI Demo",
  model_count: 1,
  image_count: 0,
  moq_count: 0,
  price_tier_count: 0,
  updated_at: "2026-12-12T03:00:00Z",
}]};
const PRODUCT_DETAIL = {
  product_id: "prod-1",
  product_name: "PP 蜂窝板洗衣篮",
  updated_at: "2026-12-12T03:00:00Z",
  configuration_version: 3,
  description: "用于演示分类树、属性模板、材料与工艺路线区块。",
  material: "PP + 蜂窝板",
  brand_name: "NOMI Demo",
  categories: [{ category_id: "cat-legacy-1", category_name: "企业自有分类：塑料收纳" }],
  factories: [{
    factory_id: "fac-1", factory_name: "苏州一号工厂",
    production_relation_type: "self_manufactured", relation_status: "active",
  }],
  models: [{
    model_id: "model-1", model_code: "WL-40", model_name: "40L 标准款",
    variants: [{
      variant_id: "var-1", variant_code: "WL-40-GY", variant_name: "灰色",
      specifications: [{ attribute_name: "容量", attribute_value: "40", unit_code: "L" }],
    }],
  }],
  moqs: [],
  price_tiers: [],
  images: [],
};
const APPLICATION = {
  id: "app-1", application_kind: "new_supplier", enterprise_id: "ent-1",
  target_factory_profile_id: null, status: "draft", current_revision_no: 0,
  created_at: "2026-12-11T02:00:00Z", updated_at: "2026-12-11T02:00:00Z",
};
const APPLICATION_DETAIL = {
  ...APPLICATION,
  steps: ["enterprise", "factory", "products", "equipment_capacity", "quality_qualification", "site_media"]
    .map((code) => ({ step_code: code, step_status: "empty", draft_payload: {}, updated_at: "2026-12-11T02:00:00Z" })),
};

/**
 * 分类用契约真实形状（PR #19 PRODUCT_TAXONOMY_API_CONTRACT_V1 §1）：
 * 扁平列表 + parent_id(UUID)，**故意不带 parent_code** —— 前端必须自行建树。
 * 覆盖两棵子树，供「属性模板随分类切换」用例使用。
 */
const CATEGORY_ITEMS = [
  { category_id: "cat-n06", category_code: "N06", category_name: "家居与收纳用品", parent_id: null, is_active: true, sort_order: 10 },
  { category_id: "cat-n06-02", category_code: "N06-02", category_name: "洗衣收纳", parent_id: "cat-n06", is_active: true, sort_order: 20 },
  { category_id: "cat-n06-02-01", category_code: "N06-02-01", category_name: "洗衣篮", parent_id: "cat-n06-02", is_active: true, sort_order: 30 },
  { category_id: "cat-n02", category_code: "N02", category_name: "服装与服饰", parent_id: null, is_active: true, sort_order: 40 },
  { category_id: "cat-n02-01", category_code: "N02-01", category_name: "上衣", parent_id: "cat-n02", is_active: true, sort_order: 50 },
  { category_id: "cat-n02-01-01", category_code: "N02-01-01", category_name: "T 恤", parent_id: "cat-n02-01", is_active: true, sort_order: 60 },
];

let requests = [];

function record(entry) {
  requests.push(entry);
}

function json(res, status, payload) {
  const raw = Buffer.from(JSON.stringify(payload), "utf8");
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": raw.length,
  });
  res.end(raw);
}

function readBody(req) {
  return new Promise((resolve) => {
    const chunks = [];
    req.on("data", (chunk) => chunks.push(chunk));
    req.on("end", () => resolve(Buffer.concat(chunks)));
  });
}

function isMultipart(req) {
  return String(req.headers["content-type"] || "").startsWith("multipart/form-data");
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url, `http://${HOST}:${PORT}`);
  const path = url.pathname;
  const method = req.method || "GET";

  if (path === "/__health") return json(res, 200, { ok: true });
  if (path === "/__requests") return json(res, 200, { items: requests });
  if (path === "/__reset") { requests = []; return json(res, 200, { ok: true }); }

  if (!String(req.headers.authorization || "").startsWith("Bearer ")) {
    return json(res, 401, { detail: "Authentication required" });
  }

  if (path === "/api/v1/auth/me") return json(res, 200, ACCOUNT);
  if (path === "/api/v1/workbench/organizations") return json(res, 200, ORGS);
  if (path === "/api/v1/workbench/factories") return json(res, 200, FACTORIES);

  if (path === "/api/v1/workbench/product-categories") {
    return json(res, 200, { scheme_code: "NOMI", scheme_version: "v1", items: CATEGORY_ITEMS });
  }

  if (path === "/api/v1/supplier-applications") return json(res, 200, { items: [APPLICATION] });
  if (path.startsWith("/api/v1/supplier-applications/app-1")) {
    if (path.endsWith("/attachments")) return json(res, 200, { items: [] });
    if (path.includes("/steps/")) {
      const raw = await readBody(req);
      record({
        method, path, kind: "application-step",
        contentType: String(req.headers["content-type"] || ""),
        body: raw.length ? JSON.parse(raw.toString("utf8")) : null,
      });
      return json(res, 200, { ok: true });
    }
    return json(res, 200, APPLICATION_DETAIL);
  }

  // ---- 产品图片上传：intent → 上传 → 绑定，逐段捕获，用于协议断言 ----
  const imageIntent = path.match(/^\/api\/v1\/workbench\/products\/([^/]+)\/images\/upload-intents$/);
  if (imageIntent && method === "POST") {
    const raw = await readBody(req);
    record({
      method, path, kind: "image-upload-intent", productId: imageIntent[1],
      contentType: String(req.headers["content-type"] || ""),
      body: raw.length ? JSON.parse(raw.toString("utf8")) : null,
    });
    return json(res, 200, { upload_path: "/api/v1/uploads/mock-image-1", upload_token: "mock-upload-token-1" });
  }

  if (path === "/api/v1/uploads/mock-image-1" && method === "POST") {
    const raw = await readBody(req);
    const text = raw.toString("latin1");
    record({
      method, path, kind: "image-upload-binary",
      contentType: String(req.headers["content-type"] || ""),
      uploadToken: req.headers["x-upload-token"] || null,
      bytes: raw.length,
      hasPngSignature: text.includes("\x89PNG"),
      hasFilename: text.includes("e2e-fixture.png"),
    });
    return json(res, 201, {
      file_asset_id: "file-asset-1",
      file_asset_version_id: "file-asset-version-1",
      status: "ready",
    });
  }

  const imageBind = path.match(/^\/api\/v1\/workbench\/products\/([^/]+)\/images$/);
  if (imageBind && method === "POST") {
    const raw = await readBody(req);
    record({
      method, path, kind: "image-bind", productId: imageBind[1],
      contentType: String(req.headers["content-type"] || ""),
      body: raw.length ? JSON.parse(raw.toString("utf8")) : null,
    });
    return json(res, 201, { image_id: "image-1" });
  }

  if (path === "/api/v1/workbench/products" && method === "POST") {
    const raw = await readBody(req);
    record({
      method, path, kind: "product-create",
      contentType: String(req.headers["content-type"] || ""),
      body: raw.length ? JSON.parse(raw.toString("utf8")) : null,
    });
    return json(res, 201, { product_id: "prod-new-1" });
  }

  const productPut = path.match(/^\/api\/v1\/workbench\/products\/([^/]+)$/);
  if (productPut && method === "PUT") {
    const raw = await readBody(req);
    record({
      method, path, kind: "product-update", productId: productPut[1],
      contentType: String(req.headers["content-type"] || ""),
      body: raw.length ? JSON.parse(raw.toString("utf8")) : null,
    });
    return json(res, 200, { ok: true });
  }

  if (path === "/api/v1/workbench/products") return json(res, 200, PRODUCTS);
  if (path === "/api/v1/workbench/products/prod-1") return json(res, 200, PRODUCT_DETAIL);

  if (isMultipart(req)) await readBody(req);
  return json(res, 404, { detail: `mock route not found: ${method} ${path}` });
});

server.listen(PORT, HOST, () => {
  console.log(`[mock] listening on http://${HOST}:${PORT}`);
});

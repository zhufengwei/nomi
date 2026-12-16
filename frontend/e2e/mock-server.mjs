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
  items: [
    {
      enterprise_id: "ent-1",
      legal_name: "示例精密制造（苏州）有限公司",
      membership_role: "owner",
      business_types: "机械制造",
      factory_count: 2,
    },
    {
      // 第二家企业只用于「切换企业后草稿不得串台」用例（S7）；产品目录为空。
      enterprise_id: "ent-2",
      legal_name: "示例家居用品（宁波）有限公司",
      membership_role: "owner",
      business_types: "家居用品",
      factory_count: 0,
    },
  ],
};
// relation_type 对齐后端 GET /workbench/factories 返回的 efr.relation_type：
// fac-1 为自有工厂，fac-2 为合作工厂（用于 F-01 不推导生产关系的回归）。
// F-06：采购目录产品详情（PR #35 契约），moqs 只在详情返回，且不含任何价格字段。
const DIRECTORY_PRODUCT_DETAIL = {
  product_id: "dir-prod-1",
  product_name: "PP 蜂窝板洗衣篮",
  brand_name: "NOMI Demo",
  description: "目录展示用产品描述",
  enterprise: { enterprise_id: "ent-1", legal_name: "示例精密制造（苏州）有限公司" },
  primary_platform_category: null,
  factories: [{ factory_id: "fac-1", factory_name: "苏州一号工厂", production_relation_type: "oem" }],
  models: [{ model_code: "WL-40", model_name: "40L 标准款" }],
  moqs: [
    { model_id: null, variant_id: null, minimum_quantity: 500, unit_code: "pcs" },
    { model_id: "model-1", variant_id: null, minimum_quantity: 2000, unit_code: "sets" },
  ],
};
// 企业搜索返回产品行，用于打开目录产品详情抽屉。
const SEARCH_RESPONSE = {
  items: [{
    entity_type: "product", entity_id: "dir-prod-1", name: "PP 蜂窝板洗衣篮",
    enterprise_id: "ent-1", enterprise_name: "示例精密制造（苏州）有限公司",
    location: null, summary: "塑料收纳",
  }],
  total: 1, limit: 20, offset: 0,
};
// 工厂档案页的「生产地点」列直接对 facilities 做 .map()，字段不能缺省；
// 这里补齐列所需的最小字段，供 S12/S14 的「工厂档案可达」与桌面侧栏用例使用。
// 这是修测试夹具，不是放宽产品断言，也不代表真实后端一定返回这些字段。
const FACTORIES = { items: [
  {
    factory_id: "fac-1", profile_name: "苏州一号工厂",
    profile_description: "示例自有工厂", relation_type: "owner", facilities: [],
    equipment_count: 0, capacity_record_count: 0, profile_status: "active",
  },
  {
    factory_id: "fac-2", profile_name: "越南协作工厂",
    profile_description: "示例合作工厂", relation_type: "partner", facilities: [],
    equipment_count: 0, capacity_record_count: 0, profile_status: "active",
  },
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
  // PR #21 契约字段：平台主分类与分类状态。初始为 enterprise_only（只有企业自定义分类）。
  primary_platform_category: null,
  classification_status: "enterprise_only",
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
  moqs: [{ moq_id: "moq-1", model_id: "model-1", variant_id: null, minimum_quantity: 500, unit_code: "pcs", note: "外销整柜" }],
  images: [],
};

/**
 * 可写状态：让「保存后回读」能真的看到变化，而不是每次都返回同一份常量。
 * 每个成功的写操作推进 configuration_version，和真实后端的乐观锁语义一致。
 */
const STATE = {
  configurationVersion: 3,
  platformCategory: null,
  attributes: [],            // [{ attribute_code, default_label, value, unit_code }]
  materials: [],             // [{ material_name, material_role, note }]
  capabilities: [],          // 能力声明
};

/** 属性模板：只给 N06-02-01（洗衣篮）配一份，其余分类返回空模板。 */
const ATTRIBUTE_TEMPLATES = {
  "cat-N06-02-01": [
    { attribute_code: "material", label: "材料", data_type: "single_select", required: true, unit: null,
      options: [{ value: "pp", label: "PP" }, { value: "pe", label: "PE" }, { value: "rattan", label: "藤" }], description: null, sort_order: 10 },
    { attribute_code: "forming", label: "成型方式", data_type: "single_select", required: true, unit: null,
      options: [{ value: "injection", label: "注塑" }, { value: "weaving", label: "编织" }], description: null, sort_order: 20 },
    { attribute_code: "volume", label: "容量", data_type: "measurement", required: false, unit: "L",
      options: null, description: null, sort_order: 30 },
    { attribute_code: "stackable", label: "可叠放", data_type: "boolean", required: false, unit: null,
      options: null, description: null, sort_order: 40 },
  ],
};

function detailPayload() {
  return {
    ...PRODUCT_DETAIL,
    configuration_version: STATE.configurationVersion,
    primary_platform_category: STATE.platformCategory,
    classification_status: STATE.platformCategory ? "platform_classified" : "enterprise_only",
  };
}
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
 *
 * 节点集合与 PR #18 规范核对过的样例一致（见 src/lib/product-taxonomy.ts 与
 * tests/product-taxonomy-spec.test.mts）：材料/工艺不作为节点，装配件归 N11。
 * 工业周转筐**故意不在列表里**：规范裁定 C 要求它不分配正式编码、不可检索、
 * 不供企业选择，S1c 用例据此断言它不可选。
 */
const TAXONOMY_SEED = [
  ["N02", "服装与服饰", null],
  ["N02-01", "上衣", "N02"],
  ["N02-01-01", "T 恤", "N02-01"],
  ["N05", "家具", null],
  ["N05-01", "椅类", "N05"],
  ["N05-01-02", "办公椅", "N05-01"],
  ["N06", "家居与收纳用品", null],
  ["N06-01", "家居篮", "N06"],
  ["N06-01-01", "藤编家居篮", "N06-01"],
  ["N06-02", "洗衣收纳", "N06"],
  ["N06-02-01", "洗衣篮", "N06-02"],
  ["N06-03", "储物容器", "N06"],
  ["N06-03-01", "储物箱", "N06-03"],
  ["N06-03-02", "收纳盒", "N06-03"],
  ["N06-04", "购物收纳", "N06"],
  ["N06-04-01", "购物篮", "N06-04"],
  ["N08", "塑料与橡胶制品", null],
  ["N08-01", "日用塑料容器", "N08"],
  ["N08-01-01", "塑料水桶", "N08-01"],
  ["N09", "金属与五金制品", null],
  ["N09-01", "建筑与家具五金", "N09"],
  ["N09-01-01", "金属合页（独立零售）", "N09-01"],
  ["N11", "机械零部件", null],
  ["N11-01", "连接与固定件", "N11"],
  ["N11-01-01", "卡扣", "N11-01"],
  ["N11-02", "结构支撑件", "N11"],
  ["N11-02-01", "支架", "N11-02"],
  ["N11-03", "传动件", "N11"],
  ["N11-03-01", "轴类零件", "N11-03"],
  ["N15", "竹木藤与工艺制品", null],
  ["N15-01", "工艺摆件", "N15"],
  ["N15-01-01", "藤编摆件", "N15-01"],
];

const CATEGORY_ITEMS = TAXONOMY_SEED.map(([code, name, parent], index) => ({
  category_id: `cat-${code}`,
  category_code: code,
  category_name: name,
  parent_id: parent ? `cat-${parent}` : null,
  is_active: true,
  sort_order: (index + 1) * 10,
}));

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
  if (path === "/__reset") {
    requests = [];
    STATE.configurationVersion = 3;
    STATE.platformCategory = null;
    STATE.attributes = [];
    STATE.materials = [];
    STATE.capabilities = [];
    return json(res, 200, { ok: true });
  }

  if (!String(req.headers.authorization || "").startsWith("Bearer ")) {
    return json(res, 401, { detail: "Authentication required" });
  }

  if (path === "/api/v1/auth/me") return json(res, 200, ACCOUNT);
  if (path === "/api/v1/workbench/organizations") return json(res, 200, ORGS);
  if (path === "/api/v1/workbench/factories") return json(res, 200, FACTORIES);
  // 工作台概览页（首页）读取的汇总数据；缺了它首页会退化成错误页，
  // S12 的「首页侧栏高度」与 S14b 的「工作台概览可达」都依赖真实汇总形状。
  if (path === "/api/v1/workbench/summary") {
    return json(res, 200, {
      enterprise_name: "示例精密制造（苏州）有限公司",
      product_count: 3,
      factory_count: 1,
      partner_count: 2,
      incoming_request_count: 0,
      sent_request_count: 0,
      unread_conversation_count: 1,
    });
  }

  if (path === "/api/v1/workbench/product-categories") {
    /**
     * TAXONOMY_MODE 让同一份 mock 能模拟三种分类数据源，供 fail-closed 用例复跑：
     * - 默认（不设）：正常返回 NOMI v1 扁平分类 → 前端 source = api
     * - `empty`：返回 items: [] → 前端 source = not_published
     * - `error`：返回 503 → 前端回退 source = contract_fixture
     * 三种都不是「平台已发布分类」，后两种下前端必须禁用选择器且不写入快照。
     */
    const mode = String(process.env.TAXONOMY_MODE || "").trim();
    if (mode === "error") return json(res, 503, { detail: "taxonomy service unavailable (e2e)" });
    if (mode === "empty") return json(res, 200, { scheme_code: "NOMI", scheme_version: "v1", items: [] });
    return json(res, 200, { scheme_code: "NOMI", scheme_version: "v1", items: CATEGORY_ITEMS });
  }

  if (path === "/api/v1/supplier-applications") return json(res, 200, { items: [APPLICATION] });
  // 严格匹配：未知子路径一律 404（UI-RV-09）。宽泛前缀兜底会把前端调错端点掩盖成 200。
  if (path === "/api/v1/supplier-applications/app-1") return json(res, 200, APPLICATION_DETAIL);
  if (path === "/api/v1/supplier-applications/app-1/attachments") return json(res, 200, { items: [] });
  if (/^\/api\/v1\/supplier-applications\/app-1\/steps\/[a-z_]+\/?$/.test(path)) {
    const raw = await readBody(req);
    record({
      method, path, kind: "application-step",
      contentType: String(req.headers["content-type"] || ""),
      body: raw.length ? JSON.parse(raw.toString("utf8")) : null,
    });
    return json(res, 200, { ok: true });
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
    return json(res, 200, {
      upload_session_id: "mock-session-1",
      upload_path: "/api/v1/workbench/upload-sessions/mock-session-1/content",
      upload_token: "mock-upload-token-1",
    });
  }

  if (path === "/api/v1/workbench/upload-sessions/mock-session-1/content" && method === "POST") {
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
    // 真实后端的 PUT 会推进 configuration_version 并在响应里返回它；
    // 后续分类/属性写入据此带上 expected_configuration_version，这里同样兑现。
    STATE.configurationVersion += 1;
    return json(res, 200, { ok: true, configuration_version: STATE.configurationVersion });
  }

  // ---- PR #21 契约：属性模板 / 属性值 / 材料 / 分类写入 / 能力声明 / 结构 ----
  const categoryAttributes = path.match(/^\/api\/v1\/workbench\/product-categories\/([^/]+)\/attributes$/);
  if (categoryAttributes && method === "GET") {
    const categoryId = decodeURIComponent(categoryAttributes[1]);
    const items = ATTRIBUTE_TEMPLATES[categoryId] || [];
    return json(res, 200, {
      category_id: categoryId,
      template_from_category_id: items.length ? categoryId : null,
      template_from: items.length ? (CATEGORY_ITEMS.find((item) => item.category_id === categoryId)?.category_code ?? null) : null,
      template_version: items.length ? 1 : null,
      inherited: false,
      items,
    });
  }

  const classification = path.match(/^\/api\/v1\/workbench\/products\/([^/]+)\/classification$/);
  if (classification) {
    const productId = classification[1];
    if (method === "GET") {
      return json(res, 200, {
        product_id: productId,
        primary_category_id: STATE.platformCategory ? STATE.platformCategory.category_id : null,
        classification_status: STATE.platformCategory ? "platform_classified" : "enterprise_only",
      });
    }
    if (method !== "PUT") return json(res, 405, { detail: `method not allowed: ${method}` });
    const body = JSON.parse((await readBody(req)).toString("utf8") || "{}");
    record({ method, path, kind: "product-classification", productId, body });
    if (body.expected_configuration_version != null && body.expected_configuration_version !== STATE.configurationVersion) {
      return json(res, 409, {
        detail: {
          code: "product_version_conflict",
          message: "Product configuration changed; reload before saving",
          current_configuration_version: STATE.configurationVersion,
        },
      });
    }
    const category = CATEGORY_ITEMS.find((item) => item.category_id === body.primary_category_id);
    if (!category) return json(res, 422, { detail: "Category must be an active NOMI v1 category" });
    STATE.configurationVersion += 1;
    STATE.platformCategory = {
      category_id: category.category_id,
      category_code: category.category_code,
      category_name: category.category_name,
      is_primary: true,
      confirmed_by_enterprise: true,
      confirmed_at: "2026-12-12T09:00:00Z",
    };
    return json(res, 200, {
      product_id: productId,
      primary_category_id: category.category_id,
      confirmed_by_enterprise: true,
      confirmed_at: STATE.platformCategory.confirmed_at,
      configuration_version: STATE.configurationVersion,
    });
  }

  const attributes = path.match(/^\/api\/v1\/workbench\/products\/([^/]+)\/attributes$/);
  if (attributes) {
    if (method === "GET") return json(res, 200, { items: STATE.attributes });
    if (method === "PUT") {
      const body = JSON.parse((await readBody(req)).toString("utf8") || "{}");
      record({ method, path, kind: "product-attributes", productId: attributes[1], body });
      if (!STATE.platformCategory) {
        return json(res, 422, { detail: "A confirmed NOMI primary category is required before saving attributes" });
      }
      const template = ATTRIBUTE_TEMPLATES[STATE.platformCategory.category_id] || [];
      const byCode = new Map(template.map((item) => [item.attribute_code, item]));
      for (const value of body.values || []) {
        if (!byCode.has(value.attribute_code)) {
          return json(res, 422, { detail: `Unknown attribute codes for this template: ${value.attribute_code}` });
        }
      }
      for (const definition of template) {
        const provided = (body.values || []).find((value) => value.attribute_code === definition.attribute_code);
        if (definition.required && (!provided || String(provided.value ?? "").trim() === "")) {
          return json(res, 422, { detail: `${definition.label} is required` });
        }
      }
      STATE.attributes = (body.values || []).map((value) => ({
        attribute_code: value.attribute_code,
        default_label: byCode.get(value.attribute_code)?.label || value.attribute_code,
        value: value.value,
        unit_code: byCode.get(value.attribute_code)?.unit || null,
      }));
      STATE.configurationVersion += 1;
      return json(res, 200, {
        items: STATE.attributes,
        configuration_version: STATE.configurationVersion,
        updated_at: "2026-12-12T09:00:00Z",
      });
    }
  }

  const materials = path.match(/^\/api\/v1\/workbench\/products\/([^/]+)\/materials$/);
  if (materials) {
    if (method === "GET") return json(res, 200, { items: STATE.materials });
    if (method === "PUT") {
      const body = JSON.parse((await readBody(req)).toString("utf8") || "{}");
      record({ method, path, kind: "product-materials", productId: materials[1], body });
      if (body.expected_configuration_version != null && body.expected_configuration_version !== STATE.configurationVersion) {
        return json(res, 409, {
          detail: {
            code: "product_version_conflict",
            message: "Product configuration changed; reload before saving",
            current_configuration_version: STATE.configurationVersion,
          },
        });
      }
      const seen = new Set();
      for (const material of body.materials || []) {
        const key = `${String(material.material_name).toLowerCase()}|${material.material_role}`;
        if (seen.has(key)) return json(res, 422, { detail: "Duplicate material entries are not allowed" });
        seen.add(key);
      }
      STATE.materials = (body.materials || []).map((material) => ({
        material_name: material.material_name,
        material_role: material.material_role,
        note: material.note ?? null,
      }));
      STATE.configurationVersion += 1;
      return json(res, 200, {
        items: STATE.materials,
        configuration_version: STATE.configurationVersion,
        updated_at: "2026-12-12T09:00:00Z",
      });
    }
  }

  const structure = path.match(/^\/api\/v1\/workbench\/products\/([^/]+)\/structure$/);
  if (structure && method === "PUT") {
    const body = JSON.parse((await readBody(req)).toString("utf8") || "{}");
    record({ method, path, kind: "product-structure", productId: structure[1], body });
    // mock 认为 model-1 被 MOQ 引用：整批替换时若把它删掉，返回与真实后端一致的原因。
    const keptModel = (body.models || []).some((model) => model.model_id === "model-1");
    if (!keptModel) {
      return json(res, 409, {
        detail: "A model referenced by group production, images or MOQ cannot be removed",
      });
    }
    if (body.expected_configuration_version != null && body.expected_configuration_version !== STATE.configurationVersion) {
      return json(res, 409, {
        detail: {
          code: "product_version_conflict",
          message: "Product configuration changed; reload before saving",
          current_configuration_version: STATE.configurationVersion,
        },
      });
    }
    STATE.configurationVersion += 1;
    return json(res, 200, { ok: true, configuration_version: STATE.configurationVersion });
  }

  if (path === "/api/v1/workbench/enterprise-product-capabilities") {
    const enterpriseId = url.searchParams.get("enterprise_id");
    if (method === "GET") {
      return json(res, 200, { items: STATE.capabilities.filter((item) => item.enterprise_id === enterpriseId) });
    }
    if (method === "POST") {
      const body = JSON.parse((await readBody(req)).toString("utf8") || "{}");
      record({ method, path, kind: "capability-create", body });
      const category = CATEGORY_ITEMS.find((item) => item.category_id === body.category_id);
      if (!category) return json(res, 422, { detail: "Category must be an active NOMI v1 category" });
      const unknownFactory = (body.factory_ids || []).find((id) => !FACTORIES.items.some((factory) => factory.factory_id === id));
      if (unknownFactory) {
        return json(res, 422, { detail: "Every factory must have an active relation with this enterprise" });
      }
      const row = {
        capability_id: `cap-${STATE.capabilities.length + 1}`,
        enterprise_id: body.enterprise_id,
        category_id: category.category_id,
        category_code: category.category_code,
        category_name: category.category_name,
        capability_scope: body.capability_scope || "self_performed",
        declaration_note: body.declaration_note ?? null,
        source_kind: "enterprise_declared",
        status: "active",
        declared_at: "2026-12-12T09:00:00Z",
        updated_at: "2026-12-12T09:00:00Z",
        factory_ids: body.factory_ids || [],
      };
      STATE.capabilities.push(row);
      return json(res, 201, row);
    }
  }

  const capabilityItem = path.match(/^\/api\/v1\/workbench\/enterprise-product-capabilities\/([^/]+)$/);
  if (capabilityItem) {
    const capabilityId = capabilityItem[1];
    const existing = STATE.capabilities.find((item) => item.capability_id === capabilityId);
    if (!existing) return json(res, 404, { detail: "Capability not found" });
    if (method === "PUT") {
      const body = JSON.parse((await readBody(req)).toString("utf8") || "{}");
      record({ method, path, kind: "capability-update", capabilityId, body });
      const unknownFactory = (body.factory_ids || []).find((id) => !FACTORIES.items.some((factory) => factory.factory_id === id));
      if (unknownFactory) {
        return json(res, 422, { detail: "Every factory must have an active relation with this enterprise" });
      }
      existing.capability_scope = body.capability_scope || existing.capability_scope;
      existing.declaration_note = body.declaration_note ?? null;
      existing.factory_ids = body.factory_ids || [];
      existing.updated_at = "2026-12-12T09:10:00Z";
      return json(res, 200, existing);
    }
    if (method === "DELETE") {
      record({ method, path, kind: "capability-withdraw", capabilityId });
      existing.status = "withdrawn";
      return json(res, 200, { capability_id: capabilityId, status: "withdrawn" });
    }
  }

  // 产品目录按 enterprise_id 隔离：ent-2 没有产品，用于验证切换企业后不残留上一家的数据
  if (path === "/api/v1/workbench/products") {
    const enterpriseId = url.searchParams.get("enterprise_id");
    return json(res, 200, enterpriseId === "ent-1" ? PRODUCTS : { items: [] });
  }
  if (path === "/api/v1/workbench/products/prod-1") return json(res, 200, detailPayload());

  // F-06 真实调用链：GET /directory/products/{id} 返回 moqs（无价格字段）
  const directoryProduct = path.match(/^\/api\/v1\/directory\/products\/([^/]+)$/);
  if (directoryProduct && method === "GET") {
    record({ method, path, kind: "directory-product-detail", productId: directoryProduct[1] });
    return json(res, 200, DIRECTORY_PRODUCT_DETAIL);
  }
  if (path === "/api/v1/workbench/search") {
    record({ method, path, kind: "search" });
    return json(res, 200, SEARCH_RESPONSE);
  }

  if (isMultipart(req)) await readBody(req);
  return json(res, 404, { detail: `mock route not found: ${method} ${path}` });
});

server.listen(PORT, HOST, () => {
  console.log(`[mock] listening on http://${HOST}:${PORT}`);
});

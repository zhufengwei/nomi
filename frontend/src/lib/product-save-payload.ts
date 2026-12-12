/**
 * 产品档案新建 / 编辑请求体构造。
 *
 * 契约现状（PR #20 base `71a1342`）：后端 `POST /workbench/products` 与
 * `PUT /workbench/products/{id}` 只接收 `category_name`（兼容分类名称）。
 * NOMI 主分类写入端点（`PUT /workbench/products/{id}/classification`）尚未
 * 合并进该基线（PR #19 仍为 Draft），所以前端**没有**可用的
 * `category_code` / `category_version` 持久化通道。
 *
 * 为避免"用户以为已保存正式 NOMI 分类"，这里把缺失字段显式登记为
 * `omitted`，并把提示文案集中在一处，UI 与测试共用同一字符串。
 *
 * 本模块刻意保持零依赖，便于 `node --experimental-strip-types` 直接单测。
 */

export const CATEGORY_WRITEBACK_NOTICE =
  "当前仅保存兼容分类名称；NOMI 分类代码/版本尚未写入产品档案，待分类写入 API 接通后生效。";

/** 选择器内联徽标，避免只读详情处的说明被忽略。 */
export const CATEGORY_WRITEBACK_BADGE = "分类代码未写入档案";

/** 因后端写入端点未就绪而未提交的分类字段。 */
export const CATEGORY_OMITTED_FIELDS = ["category_code", "category_version"] as const;

/** 纯前端本地草稿，任何情况下都不进入产品档案请求。 */
export const LOCAL_DRAFT_ONLY_FIELDS = [
  "attributes",
  "process_steps",
  "capability_declarations",
  "materials",
] as const;

export interface ProductSaveDraft {
  enterpriseId: string;
  productName: string;
  /** 实际提交的兼容分类名称：NOMI 路径快照，或企业自定义文本。 */
  categoryName?: string | null;
  /** 仅用于属性模板切换与展示，当前契约不接收。 */
  categoryCode?: string | null;
  /** 仅用于展示与快照标注，当前契约不接收。 */
  categoryVersion?: string | null;
  material?: string | null;
  brandName?: string | null;
  description?: string | null;
  /** 新建时必填的实际生产工厂。 */
  factoryId?: string | null;
  /** 以下均为本地草稿，构造时会显式丢弃。 */
  attributes?: Record<string, unknown>;
  processSteps?: unknown[];
  capabilityDeclarations?: unknown[];
}

export interface ProductSavePayload {
  body: Record<string, unknown>;
  /** 因契约未就绪而没有提交的字段，用于 UI 提示与测试断言。 */
  omitted: string[];
  /** 本地草稿字段，永远不出现于 body。 */
  draftOnly: string[];
  notice: string;
}

function trimmed(value?: string | null): string | null {
  const next = (value ?? "").trim();
  return next.length > 0 ? next : null;
}

function baseBody(draft: ProductSaveDraft): Record<string, unknown> {
  return {
    enterprise_id: draft.enterpriseId,
    product_name: draft.productName.trim(),
    category_name: trimmed(draft.categoryName),
    material: trimmed(draft.material),
    brand_name: trimmed(draft.brandName),
    description: trimmed(draft.description),
  };
}

function envelope(body: Record<string, unknown>): ProductSavePayload {
  return {
    body,
    omitted: [...CATEGORY_OMITTED_FIELDS],
    draftOnly: [...LOCAL_DRAFT_ONLY_FIELDS],
    notice: CATEGORY_WRITEBACK_NOTICE,
  };
}

/** 新建产品档案：保留既有 `factory_relations` 契约。 */
export function buildProductCreatePayload(draft: ProductSaveDraft): ProductSavePayload {
  const body = baseBody(draft);
  body.factory_relations = draft.factoryId
    ? [{ factory_id: draft.factoryId, production_relation_type: "self_manufactured" }]
    : [];
  return envelope(body);
}

/** 编辑产品基本资料：既有契约不接收 `factory_relations`，不擅自新增。 */
export function buildProductUpdatePayload(draft: ProductSaveDraft): ProductSavePayload {
  return envelope(baseBody(draft));
}

/** 入库申请 revision 快照里的一行产品；只声明清洗需要的三个字段。 */
export interface RevisionProductRow {
  category_code?: string | null;
  category_version?: string | null;
  category_name?: string | null;
  [key: string]: unknown;
}

/**
 * 非 `api` 分类来源时的入库快照清洗（finding UI-RV-04 复核项）。
 *
 * 之前的实现按「分类名称是否命中 fixture 全路径集合」决定清不清 `category_name`，
 * 但企业自定义分类完全可能就叫「家具」「家居与收纳用品」这类一级/中间名，
 * 名称匹配会把合法企业文本一起删掉。这里改为**按来源判定**：
 *
 * - `category_code` 非空 = 该行的名称是从 NOMI 选择器写入的路径快照（选择器在
 *   写入 code 的同时写入 `categoryPathLabel`），因此名称也属样例派生，必须清；
 * - `category_code` 为空 = 名称来自企业自定义输入（或历史文本），原样保留。
 *
 * 无论哪种情况，`category_code` / `category_version` 都不进快照：非 api 来源
 * 的编码没有平台发布背书，写进 revision 会让复审方误以为编码已生效。
 */
export function sanitizeRevisionProductRows<T extends RevisionProductRow>(rows: T[]): T[] {
  return rows.map((row) => {
    const pickedFromNomi = typeof row.category_code === "string" && row.category_code.trim().length > 0;
    return {
      ...row,
      category_code: null,
      category_version: null,
      category_name: pickedFromNomi ? null : (row.category_name ?? null),
    };
  });
}

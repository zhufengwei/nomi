/**
 * 产品档案新建 / 编辑请求体构造。
 *
 * 接线后（PR #21 `efa0bb7`，依赖未验收）的写入分工：
 * - **平台分类**走 `PUT /workbench/products/{id}/classification`（`primary_category_id`），
 *   不经过本模块，也不写兼容分类名称；
 * - 本模块的 `category_name` 只承载**企业自定义分类文本**（D-8 `enterprise_only`）。
 *   把 NOMI 路径写进 `category_name` 会在后端新增/复用企业分类字典项，
 *   与「平台分类独立记录」的新契约冲突，因此这里不再接受路径快照。
 * - 属性 / 材料 / 工艺路线各有独立端点（属性、材料）或尚未实现（工艺路线），
 *   同样不进本模块。
 *
 * 本模块只依赖同目录纯 TS 模块，便于 `node --experimental-strip-types` 直接单测。
 */

import {
  buildFactoryProductRelation,
  isProductionRelationType,
} from "./product-production-relation.ts";
import {
  canPersistCategory,
  categoryPersistBlockReason,
  type CategorySourceKind,
} from "./product-taxonomy.ts";

/**
 * F-04：后端 `create_product` / `update_product` 的 `_get_or_create_category` 会按
 * `category_name` **新增或复用** `enterprise_product_category` 字典项，并写入
 * `product_enterprise_category`；旧文案「不会改动企业分类字典」与契约不符。
 * 平台主分类是另一条通道，不能与企业自定义分类字典混为一谈。
 */
export const CATEGORY_WRITEBACK_NOTICE =
  "平台主分类由 PUT /workbench/products/{id}/classification 写入（primary_category_id），不会写 NOMI 分类代码/版本；" +
  "本表单提交的企业自定义分类文本会按后端契约新增或复用企业分类字典项并关联到本产品。";

/** 选择器内联徽标，避免只读详情处的说明被忽略。 */
export const CATEGORY_WRITEBACK_BADGE = "保存后写入平台主分类";

/** 因后端写入通道分离而未随本请求提交的分类字段。 */
export const CATEGORY_OMITTED_FIELDS = ["category_code", "category_version"] as const;

/**
 * 纯前端本地草稿，任何情况下都不进入产品档案请求。
 *
 * 接线后只剩工艺路线：PR #19/#21/#22 三个 HEAD 都没有工序字段或端点，
 * 因此界面必须显示「暂不支持」，而不是让它看起来能保存。
 * 属性、材料、能力声明均已各自有端点，由专属保存动作提交，不走本请求。
 */
export const LOCAL_DRAFT_ONLY_FIELDS = ["process_steps"] as const;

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
  /**
   * 新建时**必须由用户明确选择**的生产关系（后端真实枚举，见
   * `product-production-relation.ts`）。不得由企业-工厂 relation_type 推导，
   * 也不得回退到后端默认值 `self_manufactured`（F-01）。
   */
  productionRelationType?: unknown;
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

/**
 * 新建产品档案：保留既有 `factory_relations` 契约。
 *
 * F-01：只要指定了工厂，就必须同时给出用户**明确选择**的真实生产关系；
 * 缺失/非法时直接抛错，绝不写死 `self_manufactured`，
 * 也不把 partner/other 合作工厂推导成自有生产。
 */
export function buildProductCreatePayload(draft: ProductSaveDraft): ProductSavePayload {
  const body = baseBody(draft);
  if (draft.factoryId && !isProductionRelationType(draft.productionRelationType)) {
    throw new Error("必须明确选择产品与工厂的生产关系后才能创建产品档案");
  }
  const relation = buildFactoryProductRelation(draft.factoryId, draft.productionRelationType);
  body.factory_relations = relation ? [relation] : [];
  return envelope(body);
}

/** 编辑产品基本资料：既有契约不接收 `factory_relations`，不擅自新增。 */
export function buildProductUpdatePayload(draft: ProductSaveDraft): ProductSavePayload {
  return envelope(baseBody(draft));
}

export interface ProductBasicsEditValidation {
  productName: string;
  /** 本次表单选中的 NOMI 平台主分类编码；未选为 null/空。 */
  categoryCode?: string | null;
  taxonomySource: CategorySourceKind;
}

/**
 * 编辑产品基本资料的前台保存门禁。
 *
 * D-8：分类不可用不得阻断企业维护产品档案 —— 新建流程允许「不填分类先建档案」
 * （见 products/page.tsx `createProduct`），编辑流程必须一致：
 * - 分类是可选信息，企业自定义分类为空、且未选平台分类时仍允许保存名称/材质/品牌/描述；
 * - 只有显式选中了平台分类但该分类数据源不可写入（契约样例/尚未发布）时才拒绝；
 * - 产品名称仍为必填。
 */
export function productBasicsEditBlockReason(input: ProductBasicsEditValidation): string | null {
  if (!input.productName.trim()) return "产品名称不能为空";
  if (input.categoryCode && !canPersistCategory(input.taxonomySource)) {
    return categoryPersistBlockReason(input.taxonomySource);
  }
  return null;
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

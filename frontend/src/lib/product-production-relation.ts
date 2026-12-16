/**
 * 产品-工厂「生产关系」与「企业-工厂关系」两套契约（F-01 / F-03）。
 *
 * 后端真实枚举（只读核对，2026-12-13）：
 * - `backend/app/api/workbench_products.py` `FactoryProductRelation.production_relation_type`
 *   （PR #21 HEAD `216b739ed0c7417c6235f7b87ba308fdbc548ca7`）：
 *   Literal["self_manufactured", "oem", "odm", "contract_manufactured",
 *           "authorized_production", "other"]，默认 self_manufactured。
 * - `backend/app/api/workbench_factories.py` `FactoryRelationCreate.relation_type`
 *   （PR #22 HEAD `d9a067efa748b0809a8ecd83d2dcaf6c4b27f53a`）：
 *   Literal["owner", "operator", "authorized_manager", "partner", "other"]。
 *   `GET /workbench/factories` 返回的 `relation_type` 就是这一套。
 *
 * 这两套枚举含义不同，不能互相套用：企业与合作工厂的关系（partner/other）
 * 不等于该产品在工厂里的生产方式（oem/odm/…）。界面不得由前者推导后者，
 * 也不得把 partner 工厂自动写成「自行生产 / 自有工厂」。
 *
 * 本模块零依赖，便于 `node --experimental-strip-types` 直接单测。
 */

export const PRODUCTION_RELATION_TYPES = [
  "self_manufactured",
  "oem",
  "odm",
  "contract_manufactured",
  "authorized_production",
  "other",
] as const;

export type ProductionRelationType = (typeof PRODUCTION_RELATION_TYPES)[number];

/** 逐项对齐后端 Literal，未列出的值不做猜测性翻译。 */
export const PRODUCTION_RELATION_LABELS: Record<ProductionRelationType, string> = {
  self_manufactured: "企业自行生产",
  oem: "OEM（委托方品牌代工）",
  odm: "ODM（设计制造代工）",
  contract_manufactured: "受托生产",
  authorized_production: "授权生产",
  other: "其他（企业申报）",
};

export const PRODUCTION_RELATION_OPTIONS = PRODUCTION_RELATION_TYPES.map((value) => ({
  value,
  label: PRODUCTION_RELATION_LABELS[value],
}));

/** 企业-工厂关系标签：仅用于展示企业与工厂的关系，不参与产品生产关系取值。 */
export const ENTERPRISE_FACTORY_RELATION_LABELS: Record<string, string> = {
  owner: "自有工厂",
  operator: "运营管理",
  authorized_manager: "授权管理",
  partner: "合作工厂",
  other: "其他关系",
};

export const RELATION_TYPE_NOTICE =
  "企业与工厂的关系（自有 / 合作等）只说明资料归属，不代表该产品的生产方式；" +
  "请按实际申报选择生产关系，系统不会据此自动推导 OEM / ODM 或自行生产。";

export function isProductionRelationType(value: unknown): value is ProductionRelationType {
  return typeof value === "string"
    && (PRODUCTION_RELATION_TYPES as readonly string[]).includes(value);
}

/** 未知值原样显示，不臆造中文标签。 */
export function productionRelationLabel(value: unknown): string {
  return isProductionRelationType(value) ? PRODUCTION_RELATION_LABELS[value] : String(value ?? "未申报");
}

export function enterpriseFactoryRelationLabel(value: unknown): string {
  if (typeof value !== "string" || !value) return "关系未披露";
  return ENTERPRISE_FACTORY_RELATION_LABELS[value] || value;
}

/**
 * PR #35 `create_product` / `workbench_product_configuration.py` 的语义校验：
 * `partner` / `other` 关系下申报 `self_manufactured` 会被 422 拒绝。
 * 前端据此过滤可选项，避免用户选到必然失败的值，而不是把 422 藏起来。
 */
export const NON_SELF_RELATION_TYPES = ["partner", "other"] as const;

export function productionRelationOptionsFor(enterpriseFactoryRelationType: unknown) {
  if (typeof enterpriseFactoryRelationType === "string"
    && (NON_SELF_RELATION_TYPES as readonly string[]).includes(enterpriseFactoryRelationType)) {
    return PRODUCTION_RELATION_OPTIONS.filter((option) => option.value !== "self_manufactured");
  }
  return PRODUCTION_RELATION_OPTIONS;
}

export const PARTNER_RELATION_NOTICE =
  "合作工厂 / 其他关系不能申报为「企业自行生产」：请选择真实生产关系，后端会拒绝 partner/other + self_manufactured 的组合。";

/**
 * 构造 `factory_relations` 中的一行。
 *
 * 必须显式传入用户选定的生产关系；缺失或非法时返回 null，
 * **绝不回退到后端默认值 `self_manufactured`**，也不按 relation_type 推导。
 */
export function buildFactoryProductRelation(
  factoryId: string | null | undefined,
  productionRelationType: unknown,
): { factory_id: string; production_relation_type: ProductionRelationType } | null {
  if (!factoryId || !isProductionRelationType(productionRelationType)) return null;
  return { factory_id: factoryId, production_relation_type: productionRelationType };
}

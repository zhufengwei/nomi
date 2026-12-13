/**
 * 采购端「最小 MOQ 展示」契约（F-06）。
 *
 * 后端真实响应（PR #35 HEAD `3105762ba4f22d5ebb73f50e0779b9dccdb3c8cd`）：
 * - `GET /directory/products/{product_id}`（`backend/app/api/supplier_directory.py:654-678`）
 *   在 `searchable_fields` 含 `products` 时返回 `moqs` 数组，元素为
 *   `{ model_id, variant_id, minimum_quantity, unit_code }`，**不含任何价格字段**；
 * - `GET /directory/products` **列表不返回 moqs**（见澄清 `#7666332256`）；
 * - `GET /workbench/partners/{id}`（`workbench.py:617-631`）的 `products` 仍只有
 *   `product_id / product_name`，没有 MOQ。
 *
 * 因此前端 MOQ 展示必须走目录产品详情调用链 `GET /directory/products/{id}`，
 * 见 `components/directory-product-detail-drawer.tsx`；本模块只做安全读取与渲染，
 * 显式忽略 `price_tiers` / `price_amount` / `currency_code` 等价格字段，不扩大披露。
 */

export interface DirectoryMoq {
  minimum_quantity: string | number;
  unit_code: string;
}

export const MOQ_DISCLOSURE_NOTICE =
  "产品对外档案只展示最小起订量（MOQ），不展示阶梯价格或企业内部商业条款。";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function toMoq(value: unknown): DirectoryMoq | null {
  if (!isRecord(value)) return null;
  const quantity = value.minimum_quantity;
  const unit = value.unit_code;
  if (typeof unit !== "string" || !unit.trim()) return null;
  if (typeof quantity !== "string" && typeof quantity !== "number") return null;
  const parsed = typeof quantity === "number" ? quantity : Number(quantity);
  if (!Number.isFinite(parsed) || parsed <= 0) return null;
  return { minimum_quantity: quantity, unit_code: unit.trim() };
}

/** 从目录产品详情响应安全取出全部 MOQ（只读取 moqs 数组，不碰价格字段）。 */
export function directoryMoqsOf(product: unknown): DirectoryMoq[] {
  if (!isRecord(product) || !Array.isArray(product.moqs)) return [];
  return product.moqs
    .map((item) => toMoq(item))
    .filter((item): item is DirectoryMoq => item !== null);
}

/** 兼容单值 `moq` 或列表首项，供「是否有 MOQ」判断使用。 */
export function directoryMoqOf(product: unknown): DirectoryMoq | null {
  if (!isRecord(product)) return null;
  const single = toMoq(product.moq);
  if (single) return single;
  return directoryMoqsOf(product)[0] || null;
}

/** 渲染文本；无 MOQ 时返回 null（由 UI 显示「未披露 MOQ」）。 */
export function moqDisplayText(moq: DirectoryMoq | null): string | null {
  if (!moq) return null;
  return `最小起订量 ${moq.minimum_quantity} ${moq.unit_code}`;
}

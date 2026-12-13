/**
 * 采购端「最小 MOQ 展示」契约（F-06）。
 *
 * 只读核对后端真实响应（2026-12-13）：
 * - `GET /workbench/partners/{id}`（`backend/app/api/workbench.py`，PR #28 HEAD
 *   `0848c0ebe9858fc486d9c967592ba354e663954d`）的 `products` 只 SELECT
 *   `id, product_name`，**没有 MOQ 字段**；
 * - `GET /supplier-directory/products` 与 `/products/{id}`
 *   （`backend/app/api/supplier_directory.py`）同样只返回
 *   `product_name / brand_name / description / factories / models / model_count`，
 *   **没有 MOQ 字段**，也没有任何价格阶梯字段。
 *
 * 结论：后端尚未提供采购端 MOQ 字段，前端不能凭空造数或把 mock 字段当真。
 * 本模块只定义**安全读取与渲染**的最小契约：仅当响应确实带 MOQ 字段时展示，
 * 且显式忽略价格相关字段（不展示、不推断价格阶梯）。后端补齐字段后无需改 UI。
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

/**
 * 从目录产品响应安全取出 MOQ：支持单值 `moq` 或列表 `moqs` 的首项。
 * 不读取 `price_tiers` / `price_amount` / `currency_code` 等价格字段。
 */
export function directoryMoqOf(product: unknown): DirectoryMoq | null {
  if (!isRecord(product)) return null;
  const single = toMoq(product.moq);
  if (single) return single;
  const list = product.moqs;
  if (Array.isArray(list)) {
    for (const item of list) {
      const found = toMoq(item);
      if (found) return found;
    }
  }
  return null;
}

/** 渲染文本；无 MOQ 时返回 null（由 UI 显示「未披露 MOQ」）。 */
export function moqDisplayText(moq: DirectoryMoq | null): string | null {
  if (!moq) return null;
  return `最小起订量 ${moq.minimum_quantity} ${moq.unit_code}`;
}

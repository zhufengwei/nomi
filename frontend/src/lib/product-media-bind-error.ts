/**
 * 产品图片上传 / 绑定失败的安全提示（F-02 / F-07）。
 *
 * 后端契约（PR #35 HEAD `3105762ba4f22d5ebb73f50e0779b9dccdb3c8cd`，
 * `backend/app/api/workbench_product_media.py::_get_clean_image_asset` 164-198 行）
 * 现在对四类资产状态给出**不同**的 409 detail：
 *   - "Image asset is awaiting the security scan"        → pending
 *   - "Image asset was quarantined by the security scan"  → quarantined
 *   - "Image asset was rejected by security validation"   → rejected
 *   - "Image asset scan status could not be confirmed"    → 状态无法确认
 * 查不到资产时仍回退到旧的通用 detail
 *   "Only an image asset from this enterprise with a clean scan can be attached"。
 *
 * 前端必须按真实 detail 区分：只有 pending 才说「等待安全扫描」；
 * rejected / quarantined 显示服务端原因并**不提供重试绑定**；
 * 无法确认时显示「状态无法确认」，绝不假报待扫描。
 * 同时优先展示安全的服务端原因（F-07），不泄漏内部堆栈。
 *
 * 说明：PR #35 仍为 Draft、未合并；旧后端（PR #21 HEAD `216b739e`）只有通用 409，
 * 本模块对通用 detail 也按「状态无法确认」保守处理，不假设状态。
 */

export type MediaBindFailure =
  | "awaiting_scan"
  | "quarantined"
  | "rejected"
  | "scan_unknown"
  | "clean_scan_generic"
  | "other";

/** 只依据可观测的服务端 detail 分类，不猜测资产状态、不读取扫描回调内部字段。 */
const DETAIL_PATTERNS: readonly [RegExp, MediaBindFailure][] = [
  [/awaiting the security scan/i, "awaiting_scan"],
  [/quarantined by the security scan/i, "quarantined"],
  [/rejected by security validation/i, "rejected"],
  [/could not be confirmed/i, "scan_unknown"],
  // 旧后端 / 查不到资产时的通用文案：状态仍不可区分。
  [/clean scan/i, "clean_scan_generic"],
];

function detailText(error: unknown): string | null {
  if (!error || typeof error !== "object") return null;
  const detail = (error as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail) {
    const message = (detail as { message?: unknown }).message;
    return typeof message === "string" ? message : null;
  }
  return null;
}

export function classifyMediaBindFailure(error: unknown): MediaBindFailure {
  if (!error || typeof error !== "object") return "other";
  if ((error as { status?: unknown }).status !== 409) return "other";
  const text = detailText(error);
  if (!text) return "other";
  for (const [pattern, kind] of DETAIL_PATTERNS) {
    if (pattern.test(text)) return kind;
  }
  return "other";
}

/** 后端状态可区分后，仍不提供自动重试：由用户到企业文件中心核实后再操作。 */
export const MEDIA_BIND_RETRY_ENABLED = false;

export function mediaBindErrorMessage(kind: MediaBindFailure, serverDetail: string | null): string {
  const reason = serverDetail ? ` 服务端原因：${serverDetail}` : "";
  switch (kind) {
    case "awaiting_scan":
      return `图片正在等待安全扫描，扫描 clean 后才可绑定。${reason}`;
    case "quarantined":
      return `图片已被安全扫描隔离，无法绑定；请到企业文件中心处理，不要重复提交。${reason}`;
    case "rejected":
      return `图片未通过安全校验，无法绑定；请到企业文件中心处理，不要重复提交。${reason}`;
    case "scan_unknown":
      return `无法确认图片的安全扫描状态，请到企业文件中心核实后再操作。${reason}`;
    case "clean_scan_generic":
      // 旧后端无法区分 pending / rejected / quarantine，按「状态无法确认」保守处理。
      return `无法确认图片的安全扫描状态（后端暂不区分待扫描 / 已拒绝 / 隔离）。${reason}`;
    default:
      return serverDetail ? `图片绑定失败：${serverDetail}` : "图片绑定失败，请稍后重试。";
  }
}

/** 只有明确的 pending 用 info，其余均可视为需要用户处理的失败态。 */
export function mediaBindMessageLevel(kind: MediaBindFailure): "info" | "warning" | "error" {
  if (kind === "awaiting_scan") return "info";
  if (kind === "other") return "error";
  return "warning";
}

/** 上传阶段（获取 intent / 上传到 intent）失败的安全提示。 */
export function mediaUploadErrorMessage(serverDetail: string | null): string {
  return serverDetail ? `图片上传失败：${serverDetail}` : "图片上传失败，请稍后重试。";
}
